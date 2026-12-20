#!/usr/bin/env python3
"""
subscriber.py -- stores what the devices of Res-Flat2 publish in InfluxDB.

Listens to the topics of devices/gateway.py and controller.py:

    resflat2/<run>/sensor/<FMU output>   {"value", "ts"}
    resflat2/<run>/tick                  {"step", "time", "ts"}   (only its "ts" is kept, for the commands)
    resflat2/controlled/command/<input>  {"value"}                stored at the time of the last tick

Schema (database base_building for the baseline run, controlled_building for the controlled one):

    sensor,point=<FMU output> value=<float> <simulated time, s>
    command,point=<RL input> value=<float> <simulated time, s>

Values are kept in the units of the FMU (meters in J per 10-min step), so that the
functions of ai/rl_env.py (energy_kwh, discomfort_ph) apply to them as they are.
Lines are written in batches every FLUSH_EVERY seconds; a batch InfluxDB refuses is kept
and sent again with the next one.
"""
import json
import os
import threading
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
import requests

MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
INFLUX_URL = os.getenv("INFLUX_URL", "http://influxdb:8086")
INFLUX_USERNAME = os.getenv("INFLUX_USERNAME", "")
INFLUX_PASSWORD = os.getenv("INFLUX_PASSWORD", "")

DATABASE = {"baseline": "base_building", "controlled": "controlled_building"}
FLUSH_EVERY = 2.0       # s

pending = {run: [] for run in DATABASE}     # line-protocol lines waiting to be written
last_tick = {run: None for run in DATABASE}  # simulated time (s) of the last tick
lock = threading.Lock()


def seconds(ts):
    """Unix seconds of a simulated ISO timestamp (taken as UTC)."""
    return int(datetime.fromisoformat(ts).replace(tzinfo=timezone.utc).timestamp())


def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe("resflat2/+/#", qos=1)
    print("Connected, storing resflat2/<run>/... in", DATABASE, flush=True)


def on_message(client, userdata, msg):
    _, run, kind, *name = msg.topic.split("/")
    if run not in DATABASE:
        return
    data = json.loads(msg.payload)
    if kind == "tick":
        last_tick[run] = seconds(data["ts"])
        if data["step"] % 1008 == 0:                # once a week of simulated time
            print(f"{run}: {data['ts']}", flush=True)
        return
    if kind == "sensor":
        line = f"sensor,point={name[0]} value={float(data['value'])} {seconds(data['ts'])}"
    elif kind == "command" and last_tick[run] is not None:
        line = f"command,point={name[0]} value={float(data['value'])} {last_tick[run]}"
    else:
        return                                      # ack, or a command before the first tick
    with lock:
        pending[run].append(line)


def flusher():
    while True:
        time.sleep(FLUSH_EVERY)
        for run, database in DATABASE.items():
            with lock:
                lines, pending[run] = pending[run], []
            if not lines:
                continue
            try:
                r = requests.post(f"{INFLUX_URL}/write", data="\n".join(lines), timeout=30,
                                  params={"db": database, "precision": "s"},
                                  auth=(INFLUX_USERNAME, INFLUX_PASSWORD))
                r.raise_for_status()
            except requests.RequestException as e:
                print(f"InfluxDB did not take {len(lines)} lines of {run}, kept for the next try: {e}", flush=True)
                with lock:
                    pending[run] = lines + pending[run]


def main():
    threading.Thread(target=flusher, daemon=True).start()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="resflat2_subscriber")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    client.loop_forever()


if __name__ == "__main__":
    main()
