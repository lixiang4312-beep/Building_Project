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
def decide(ts, previous):
    """Use 2002 simulation time, never the PC clock. HVAC availability stays in the IDF."""
    now = datetime.fromtimestamp(ts, timezone.utc)
    h = now.hour
    home = (7 <= h < 22) if now.weekday() >= 5 else (6 <= h < 9 or 16 <= h < 22)
    winter = now.month <= 3 or now.month >= 10
    # Match the three native cooling schedules. 100 means cooling setback/off.
    cool = 100 if h < 9 else 28 if h < 14 or h >= 22 else 26
    actions = {}
    for i in range(1, 5):
        t = previous.get(f"temp_z{i}")
        heat = 20 if home else 12
        # Original winter rule. Missing/unreliable readings use the nominal schedule.
        if (home and winter and type(t) in (float, int) and -50 <= t <= 80 and t >= 19.5):
            heat = 19.5
        actions[f"cmd_z{i}"] = heat
        actions[f"cool_cmd_z{i}"] = cool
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
