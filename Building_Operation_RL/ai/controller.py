#!/usr/bin/env python3
"""
controller.py -- RL control of Res-Flat2: the trained agents decide once per hour (no learning here).
"""
import json
import os

import paho.mqtt.client as mqtt
from stable_baselines3 import SAC

import rl_env

MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
PREFIX = "resflat2/controlled"


# ===========================================================================
# 1. Inputs
# ===========================================================================
# resflat2/controlled/sensor/<FMU output>: latest value of every output
# resflat2/controlled/tick: the step is complete, decide
values = {}


# ===========================================================================
# 2. The control law
# ===========================================================================
HERE = os.path.dirname(os.path.abspath(__file__))
agents = {season: SAC.load(os.path.join(HERE, "models", f"{season}_agent_years_w2.zip"), device="cpu")
          for season in rl_env.SEASONS}


def decide(t):
    """The 5 FMU inputs at simulation time t (s); the same functions as in training."""
    season = rl_env.season_of(t)
    action, _ = agents[season].predict(rl_env.observation(values, t), deterministic=True)
    return rl_env.fmu_inputs(season, action)


# ===========================================================================
# 3. Outputs
# ===========================================================================
# resflat2/controlled/command/<input> {"value"} on the hour, then resflat2/controlled/ack {"step"} at every tick
def answer(client, step, t, ts):
    if step % rl_env.DECISION_STEPS == 0:
        inputs = decide(t)
        for name, value in inputs.items():
            client.publish(f"{PREFIX}/command/{name}", json.dumps({"value": value}), qos=1)
        if step % (rl_env.DECISION_STEPS * 24 * 7) == 0:      # once a week
            print(f"{ts}  {rl_env.season_of(t)}  " + "  ".join(f"{n[3:-4]} {v:.2f}" for n, v in inputs.items()), flush=True)
    client.publish(f"{PREFIX}/ack", json.dumps({"step": step}), qos=1)


# ===========================================================================
# 4. The service
# ===========================================================================
def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe(f"{PREFIX}/sensor/+", qos=1)
    client.subscribe(f"{PREFIX}/tick", qos=1)
    print("Connected, waiting for the controlled run.", flush=True)


def on_message(client, userdata, msg):
    data = json.loads(msg.payload)
    if msg.topic.endswith("/tick"):
        answer(client, int(data["step"]), float(data["time"]), data["ts"])
    else:
        values[msg.topic.rsplit("/", 1)[-1]] = float(data["value"])


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="resflat2_controller")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    client.loop_forever()


if __name__ == "__main__":
    main()
