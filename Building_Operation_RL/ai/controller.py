#!/usr/bin/env python3
"""
controller.py -- RL control of Res-Flat2 (controlled run).

Listens to the sensors that devices/gateway.py publishes, and at every tick of a full
hour asks the agent of the season for a decision (as in training: rl_env.DECISION_STEPS):

    resflat2/controlled/sensor/<FMU output>  {"value", "ts"}    -> latest value of each output
    resflat2/controlled/tick                 {"step", "time"}   -> decide (on the hour), then answer:
    resflat2/controlled/command/<input>      {"value"}          the 5 RL inputs (-1 = the rule decides)
    resflat2/controlled/ack                  {"step"}           the gateway may go on (sync mode)

The agents are the frozen policies trained in RL_training.ipynb (models/winter_agent.zip and
models/summer_agent.zip, the chosen comfort weight): no learning happens here. The observation,
the season and the mapping of the action to the inputs come from rl_env.py, the same code as
in training. Between two decisions the gateway keeps the last commands.
"""
import json
import os

import paho.mqtt.client as mqtt
from stable_baselines3 import SAC

import rl_env

MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
PREFIX = "resflat2/controlled"
HERE = os.path.dirname(os.path.abspath(__file__))

agents = {season: SAC.load(os.path.join(HERE, "models", f"{season}_agent.zip"), device="cpu")
          for season in rl_env.SEASONS}
values = {}                     # latest value of every FMU output


def decide(t):
    """The 5 FMU inputs chosen by the agent of the season at simulation time t (s)."""
    season = rl_env.season_of(t)
    action, _ = agents[season].predict(rl_env.observation(values, t), deterministic=True)
    return rl_env.fmu_inputs(season, action)


def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe(f"{PREFIX}/sensor/+", qos=1)
    client.subscribe(f"{PREFIX}/tick", qos=1)
    print("Connected, waiting for the controlled run.", flush=True)


def on_message(client, userdata, msg):
    data = json.loads(msg.payload)
    if msg.topic.endswith("/tick"):
        step, t = int(data["step"]), float(data["time"])
        if step % rl_env.DECISION_STEPS == 0:
            inputs = decide(t)
            for name, value in inputs.items():
                client.publish(f"{PREFIX}/command/{name}", json.dumps({"value": value}), qos=1)
            if step % (rl_env.DECISION_STEPS * 24 * 7) == 0:      # once a week of simulated time
                print(f"{data['ts']}  {rl_env.season_of(t)}  "
                      + "  ".join(f"{n[3:-4]} {v:.2f}" for n, v in inputs.items()), flush=True)
        client.publish(f"{PREFIX}/ack", json.dumps({"step": step}), qos=1)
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
