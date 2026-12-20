#!/usr/bin/env python3
"""
gateway.py -- the field devices of Res-Flat2 on MQTT.

Topics (<run> = baseline | controlled, so the two runs never mix):

    resflat2/<run>/sensor/<FMU output>    {"value": float, "ts": simulated ISO time}   every step
    resflat2/<run>/tick                   {"step": n, "time": s, "ts": ...}            after the sensors of every step
    resflat2/<run>/ack                    {"step": n}       the controller has decided (sync mode only)
    resflat2/controlled/command/<input>   {"value": float}  the 5 RL inputs; -1 = the rule in the idf decides

Actuators (the 5 RL inputs of the EMS): every input is sent at every step. An input
that is never set reads 0 in EnergyPlus (not -1), so the baseline run sends -1 to all
five, and the controlled run starts at -1 until the controller sends something.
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
MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))

PREFIX = f"resflat2/{RUN}"
RL_INPUTS = ["RL_HeatSP_FMU", "RL_CoolSP_FMU", "RL_BlindE_FMU", "RL_BlindS_FMU", "RL_NatVent_FMU"]
RULE = -1.0            # an RL input below 0 hands that actuator back to the rule
ACK_TIMEOUT = 10.0     # s; sync mode goes on without the controller after this

commands = {name: RULE for name in RL_INPUTS}   # last value received per input
lock = threading.Lock()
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
    tick.wait_for_publish()     # the broker has the whole step: nothing piles up in "fast" mode


def wait(step):
    if MODE == "scaled":
        threading.Event().wait(STEP_SECONDS)
    elif MODE == "sync" and RUN == "controlled":
        with acked:
            if not acked.wait_for(lambda: last_ack >= step, ACK_TIMEOUT):
                print(f"step {step}: no ack after {ACK_TIMEOUT:g} s, going on", flush=True)


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"resflat2_gateway_{RUN}")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    client.loop_start()

    try:
        with Building(RUN) as b:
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
                if out["step"] % 1008 == 0:              # once a week of simulated time
                    print(f"{out['ts']}  step {out['step']}/{b.steps_total}  inputs {commands}", flush=True)
    except BuildingStopped as e:
        print(f"EnergyPlus stopped: {e}", flush=True)
        sys.exit(1)
    finally:
        client.disconnect()      # sends what is still queued, then the loop can stop
        client.loop_stop()
    print("Run finished.", flush=True)


if __name__ == "__main__":
    main()
