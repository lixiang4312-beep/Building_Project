#!/usr/bin/env python3
"""
subscriber.py -- stores the sensors and the RL commands of Res-Flat2 in InfluxDB.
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


# ===========================================================================
# 1. What you listen to
# ===========================================================================
#   resflat2/<run>/sensor/<FMU output>   {"value", "ts"}
#   resflat2/<run>/tick                  {"step", "time", "ts"}   its "ts" dates the commands
#   resflat2/controlled/command/<input>  {"value"}
TOPICS = "resflat2/+/#"


# ===========================================================================
# 2. Clean and check
# ===========================================================================
# Values are kept in FMU units (meters in J per 10-min step), as rl_env.py uses them.
def seconds(ts):
    """Unix seconds of a simulated ISO time stamp (UTC)."""
    return int(datetime.fromisoformat(ts).replace(tzinfo=timezone.utc).timestamp())


# ===========================================================================
# 3. Store
# ===========================================================================
#   sensor,point=<FMU output> value=<float> <s>
#   command,point=<RL input> value=<float> <s>
DATABASE = {"baseline": "base_building", "controlled": "controlled_building"}
FLUSH_EVERY = 2.0       # s
pending = {run: [] for run in DATABASE}
last_tick = {run: None for run in DATABASE}
lock = threading.Lock()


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


# ===========================================================================
# 4. Republish
# ===========================================================================
# Nothing: the controller and Grafana read the gateway's topics and the databases.


# ===========================================================================
# 5. The service
# ===========================================================================
def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe(TOPICS, qos=1)
    print("Connected, storing", TOPICS, "in", DATABASE, flush=True)


def on_message(client, userdata, msg):
    _, run, kind, *name = msg.topic.split("/")
    if run not in DATABASE:
        return
    data = json.loads(msg.payload)
    if kind == "tick":
        last_tick[run] = seconds(data["ts"])
        if data["step"] % 1008 == 0:        # once a week
            print(f"{run}: {data['ts']}", flush=True)
        return
    if kind == "sensor":
        line = f"sensor,point={name[0]} value={float(data['value'])} {seconds(data['ts'])}"
    elif kind == "command" and last_tick[run] is not None:
        line = f"command,point={name[0]} value={float(data['value'])} {last_tick[run]}"
    else:
        return
    with lock:
        pending[run].append(line)


def main():
    threading.Thread(target=flusher, daemon=True).start()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="resflat2_subscriber")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    client.loop_forever()


if __name__ == "__main__":
    main()
