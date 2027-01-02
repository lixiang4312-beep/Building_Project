#!/usr/bin/env python3
"""
gateway.py -- the devices of Res-Flat2: 38 sensors and the 5 RL inputs, on MQTT.
"""
import json
import os
import sys
import threading

import paho.mqtt.client as mqtt
from building import Building, BuildingStopped

RUN = os.getenv("SBEP_RUN", "baseline")
MODE = os.getenv("SBEP_MODE", "fast")
STEP_SECONDS = float(os.getenv("SBEP_STEP_SECONDS", "1.0"))
YEAR = 2025      # year of the weather file in use, for the time stamps
MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))


# ===========================================================================
# 1. Your devices
# ===========================================================================
# Sensors: every FMU output. Actuators: the 5 RL inputs, -1 = the rule of the idf.
# Every input is sent at every step: an input never set is 0 in EnergyPlus, not -1.
RL_INPUTS = ["RL_HeatSP_FMU", "RL_CoolSP_FMU", "RL_BlindE_FMU", "RL_BlindS_FMU", "RL_NatVent_FMU"]
RULE = -1.0
commands = {name: RULE for name in RL_INPUTS}
lock = threading.Lock()


# ===========================================================================
# 2. Topics and payloads
# ===========================================================================
#   resflat2/<run>/sensor/<FMU output>    {"value", "ts"}            every step
#   resflat2/<run>/tick                   {"step", "time", "ts"}     after the sensors of a step
#   resflat2/<run>/ack                    {"step"}                   from the controller (sync)
#   resflat2/controlled/command/<input>   {"value"}                  from the controller
PREFIX = f"resflat2/{RUN}"
ACK_TIMEOUT = 10.0      # s
acked = threading.Condition()
last_ack = -1


def on_connect(client, userdata, flags, reason_code, properties):
    if RUN == "controlled":
        client.subscribe(f"{PREFIX}/command/+", qos=1)
    client.subscribe(f"{PREFIX}/ack", qos=1)


def on_message(client, userdata, msg):
    global last_ack
    data = json.loads(msg.payload)
    if msg.topic.endswith("/ack"):
        with acked:
            last_ack = max(last_ack, int(data["step"]))
            acked.notify_all()
    else:
        name = msg.topic.rsplit("/", 1)[-1]
        if name in commands:
            with lock:
                commands[name] = float(data["value"])


def publish_step(client, out):
    for name, value in out["values"].items():
        client.publish(f"{PREFIX}/sensor/{name}", json.dumps({"value": value, "ts": out["ts"]}), qos=1)
    tick = client.publish(f"{PREFIX}/tick", json.dumps({"step": out["step"], "time": out["time"], "ts": out["ts"]}), qos=1)
    tick.wait_for_publish()     # otherwise "fast" mode queues messages faster than they are sent


# ===========================================================================
# 3. The gateway
# ===========================================================================
def wait(step):
    if MODE == "scaled":
        threading.Event().wait(STEP_SECONDS)
    elif MODE == "sync" and RUN == "controlled":
        with acked:
            if not acked.wait_for(lambda: last_ack >= step, ACK_TIMEOUT):
                print(f"step {step}: no ack after {ACK_TIMEOUT:g} s, going on", flush=True)


def run_gateway():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"resflat2_gateway_{RUN}")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    client.loop_start()
    try:
        with Building(RUN, year=YEAR) as b:
            print(f"Run {RUN}, mode {MODE}: {b.steps_total} steps of {b.step_size:g} s", flush=True)
            b.start(dict(commands))
            out = b.read()
            while True:
                publish_step(client, out)
                wait(out["step"])
                if b.done:
                    break
                with lock:
                    b.set_many(commands)
                out = b.step()
                if out["step"] % 1008 == 0:      # once a week
                    print(f"{out['ts']}  step {out['step']}/{b.steps_total}  inputs {commands}", flush=True)
    except BuildingStopped as e:
        print(f"EnergyPlus stopped: {e}", flush=True)
        sys.exit(1)
    finally:
        client.disconnect()
        client.loop_stop()
    print("Run finished.", flush=True)


# ===========================================================================
# Given: list what your building exposes
# ===========================================================================
def show_building():
    """Print the FMU outputs (sensors) and inputs (actuators) of this run."""
    with Building(RUN, publish_status=False) as b:
        print(f"Run {RUN}: {b.steps_total} steps of {b.step_size:g} s", flush=True)
        print("FMU outputs (sensors):  ", b.outputs, flush=True)
        print("FMU inputs (actuators): ", b.inputs, flush=True)


def main():
    run_gateway()


if __name__ == "__main__":
    main()
