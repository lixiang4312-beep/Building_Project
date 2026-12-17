#!/usr/bin/env python3
"""
controller.py -- your building controller (STUDENT FILE, optional).

The idea
--------
In the baseline run the building is controlled by EnergyPlus itself (its own
thermostats and schedules). In the controlled run the actuators you installed
obey the commands that arrive on their MQTT command topics. This script is the
controller: it listens to the sensors, decides, and sends commands.

    devices --MQTT--> broker --MQTT--> controller.py
                         ^                  |
                         +-------MQTT-------+   commands on the command topics of your actuators

The decision can be anything, from a rule ("if the kitchen is below 20 degC,
set the heating setpoint to 21") to a reinforcement-learning agent trained in
"AI > Agent training". What counts is that it does better than the baseline:
less energy for the same comfort, or more comfort for the same energy. Compare
the two runs with your data.

How it is run
-------------
It is a service: in "BMS > Control room" you press Start on ai/controller.py and
it keeps running until you press Stop. Start it before the controlled run of
the building. If it crashes the platform restarts it; if you save the file
while it runs, it restarts with the new code. Everything you print() appears in
its log in the Control room.

Things to decide
----------------
* What you listen to: the topics of your devices, or the clean topics your
  subscriber republishes.
* When you decide: at every new value, at a fixed interval of SIMULATED time
  (the timestamps in the payloads), or at every step of the building if you use
  the synchronous mode.
* Synchronous mode ("sync" in the Control room): your gateway waits for the
  controller at every step, with the handshake you designed in gateway.py
  (e.g. it publishes a "tick" and waits for an "ack"). The controller must take
  part in it: decide, publish the commands, then answer.
* What you send: the command topic and payload format that your gateway.py
  accepts, within the range of each actuator.
* What happens when information is missing: no value yet, a sensor that went
  silent, a message you cannot read.

Using a trained agent
---------------------
"AI > Agent training" saves the model in ai/models/ (next to this file):
    from stable_baselines3 import PPO
    model = PPO.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "<name>.zip"))
    action, _ = model.predict(observation, deterministic=True)
The observation must have the same variables, in the same order and units, as
in training; the action must be mapped back to your actuators and their range.

MQTT with paho-mqtt (already installed)
---------------------------------------
    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="...")
    client.on_connect = ...        subscribe here
    client.on_message = ...        (client, userdata, msg): msg.topic str, msg.payload bytes
    client.connect(host, port)     host MQTT_BROKER_URL ("mosquitto"), port MQTT_BROKER_PORT (1883)
    client.loop_forever()          keeps listening (blocks)
    client.publish(topic, payload, qos=0, retain=False)
Documentation: https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html

Topics starting with "platform/" are reserved for the platform: do not publish there.
"""
import os
import sys

MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))


# ===========================================================================
# 1. Inputs
# ===========================================================================
# The topics you listen to, and how you keep the latest known value of each
# quantity you need (with its simulated time).
#
import json
import math
import re
from datetime import datetime, timezone
import paho.mqtt.client as mqtt

ROOT = "group11/controlled/"
START = int(datetime(2002, 1, 1, tzinfo=timezone.utc).timestamp())


def read_tick(data):
    d = json.loads(data)
    if not isinstance(d, dict) or not re.fullmatch("[0-9a-f]{32}", d["id"]):
        raise ValueError("Invalid run id")
    n = d["step"]
    if type(n) is not int or not 1 <= n <= 52560 or d["ts"] != START + (n-1)*600:
        raise ValueError("Invalid simulated time")
    if not isinstance(d["previous"], dict):
        raise ValueError("Invalid observations")
    return d


# ===========================================================================
# 2. The control law
# ===========================================================================
# From the latest values to the commands: {actuator: value}. Start simple (a
# rule), measure, then improve. Keep the commands inside the range of each
# actuator.
#
# V2: comfort first. Timestamps denote the START of a 600-second interval.
# All decisions are pure functions of the tick, including retried MQTT ticks.
def occupancy(now):
    """_EN16798-1_RES_OCC, IDF schedule clock verified against 2002 telemetry."""
    dst = (3, 31) <= (now.month, now.day) <= (10, 27)
    h = (now.hour + int(dst)) % 24
    if h < 7 or h >= 23:
        return 1.0
    if now.weekday() >= 5:
        return 0.8
    return (0.5 if h < 10 else 0.1 if h < 14 else 0.2 if h < 17
            else 0.5 if h < 20 else 0.8)


def reading(data, key, lo, hi, default=None):
    x = data.get(key)
    return x if type(x) in (float, int) and math.isfinite(x) and lo <= x <= hi else default


def horizontal_solar(data):
    """Site direct normal and diffuse horizontal flux, not window gains."""
    beam = reading(data, 'solar', 0, 1600)
    sky = reading(data, 'diffuse', 0, 1600)
    angle = reading(data, 'solar_altitude', -90, 90)
    if None in (beam, sky, angle):
        return None
    return sky + beam * max(0.0, math.sin(math.radians(angle)))


def zone_targets(winter, cooling, level, soon, flux, outside, t, pmv, people,
                 ach, delta, last_heat, last_cool):
    """One identical rule for all four zones. delta is T(now)-T(30 min ago)."""
    if t is None or pmv is None:
        return 20.0, 26 if cooling else 100
    # IDF has no scheduled vacancy. Look ahead to a rise in demand.
    priority = (level >= 0.5 and (people is None or people > 0)) or (soon > level and soon >= 0.5)
    if winter:
        # Keep the 20 C floor. Only add the small PMV correction near the floor.
        recovering = delta is not None and delta >= 0.10
        passive = recovering and flux is not None and flux >= 350 and t >= 20
        # Permit recovery at the floor without boosting while the room warms.
        cold = pmv <= -0.5 or (priority and last_heat > 20 and pmv < -0.45)
        falling = delta is not None and delta <= -0.20
        # Avoid extra heat at low occupancy unless cold or falling below the floor.
        need = cold and (priority or t < 20 or pmv <= -0.55)
        need = need or (priority and falling and pmv <= -0.45 and t <= 20.2)
        if recovering and pmv > -0.55 and t >= 19.9:
            need = False
        if need and t < 20.3 and not passive:
            return 20.2, 100
        return 20.0, 100

    if not cooling:
        return 20.0, 100
    # Missing trend/radiation: no speculative cooling setback.
    if flux is None or delta is None:
        return 20.0, 26
    # One-step trend estimate with no credit for hoped-for cooling.
    risk_t = t + max(0.0, delta / 3)
    if risk_t >= 25.9 or pmv >= 0.45:
        return 20.0, 26
    # Only use ventilation that is already observed; no window command.
    free = (ach >= 3 and outside is not None and outside <= t - 1
            and delta <= 0 and flux < 580 and pmv < 0.35)
    if free and (not priority or t < 25.8):
        return 20.0, 28
    # Start protection earlier if occupied, gaining sun or warming quickly.
    limit = 25.8 if priority else 25.9
    if flux >= 580 or delta >= 0.25:
        limit -= 0.1
    hold = last_cool == 26 and (risk_t >= limit - 0.2 or pmv >= 0.35)
    return 20.0, 26 if risk_t >= limit or hold else 28


def decide(ts, previous):
    """Use only the last gateway frame, its trailing trend and the IDF calendar."""
    now = datetime.fromtimestamp(ts, timezone.utc)
    winter = now.month <= 3 or now.month >= 10
    cooling = not winter and 8 <= now.hour < 23  # IDF daylight saving in summer
    scheduled = occupancy(now)
    level = max(scheduled, reading(previous, 'occupancy_fraction', 0, 1, scheduled))
    soon = occupancy(datetime.fromtimestamp(ts + 1800, timezone.utc))
    flux = horizontal_solar(previous)
    outside = reading(previous, 'outdoor', -60, 65)
    actions = {}
    for i in range(1, 5):
        heat, cool = zone_targets(
            winter, cooling, level, soon, flux, outside,
            reading(previous, f'temp_z{i}', -50, 80),
            reading(previous, f'pmv_z{i}', -5, 5),
            reading(previous, f'people_z{i}', 0, 100),
            reading(previous, f'ach_z{i}', 0, 100, 0),
            reading(previous, f'delta30_z{i}', -10, 10),
            reading(previous, f'cmd_z{i}', 12, 22, 20),
            reading(previous, f'cool_cmd_z{i}', 26, 100, 26))
        actions[f'cmd_z{i}'] = heat
        actions[f'cool_cmd_z{i}'] = cool
    return actions



# ===========================================================================
# 3. Outputs
# ===========================================================================
# Publish the commands on the command topics of your actuators, in the format
# your gateway.py accepts; in synchronous mode, answer the handshake after the
# commands.
#
def receive(c, u, msg):
    if msg.retain:
        return
    try:
        d = read_tick(msg.payload)
        actions = decide(d["ts"], d["previous"])
        # One atomic command vector also acknowledges the tick.
        reply = dict(id=d["id"], step=d["step"], actions=actions)
        c.publish(ROOT + "reply", json.dumps(reply, allow_nan=False), qos=1)
        if d["step"] % 144 == 0:
            print("Replied", d["step"], actions, flush=True)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as e:
        print("Rejected tick", e, flush=True)


# ===========================================================================
# 4. The service
# ===========================================================================
# Connect, subscribe, decide when a new value (or a tick) arrives, publish, and
# keep running until the Control room stops you. A message you cannot read must
# not stop the service.
#
def connect(c, u, flags, rc, props):
    c.subscribe(ROOT + "tick", qos=1)
    print("Waiting for sync ticks", ROOT, flush=True)


def serve():
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.on_connect, c.on_message = connect, receive
    c.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    c.loop_forever()


def main():
    serve()


if __name__ == "__main__":
    main()
