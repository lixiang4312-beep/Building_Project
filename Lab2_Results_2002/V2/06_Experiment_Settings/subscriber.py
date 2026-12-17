#!/usr/bin/env python3
"""
subscriber.py -- your subscriber (STUDENT FILE).

The idea
--------
Your devices (devices/gateway.py) publish the readings of the building on the
MQTT broker. A broker does not keep history: a message that nobody receives is
lost. This script is the piece of a BMS that listens to the devices and keeps
what they say, so that it can be plotted, queried and analysed later:

    devices --MQTT--> broker --MQTT--> subscriber.py --> InfluxDB (time series database)
                                            |
                                            +--MQTT--> your own clean topics (HMI, other services)

Real measurements are messy: a value can be missing, out of range, stuck, or
come with a strange unit. Before storing a value you decide whether it is
plausible, how to name it and in which unit to keep it.

How it is run
-------------
It is a service: in "BMS > Control room" you press Start on iot/subscriber.py and
it must keep running (listening) until you press Stop. If it crashes, the
platform restarts it; if you save the file while it runs, it restarts with the
new code. Everything you print() appears in its log in the Control room.
Start it BEFORE the building, otherwise the first values are lost.

Where the data go: InfluxDB 1.x
-------------------------------
* Address: environment variable INFLUX_URL (http://influxdb:8086); user and password
  in INFLUX_USERNAME and INFLUX_PASSWORD (HTTP basic authentication).
* Two databases already exist, one per run, and Grafana has a data source for each:
      base_building        the baseline run
      controlled_building  the controlled run
* Writing: HTTP POST to  {INFLUX_URL}/write?db=<database>&precision=s  (or ms, ns)
  with a body of one or more lines in the "line protocol":
      <measurement>,<tag>=<value>,<tag>=<value> <field>=<value>,<field>=<value> <timestamp>
  e.g.  zone_temperature,zone=kitchen,run=baseline value=20.4 1767225600
  Tags are indexed text (what you filter and group by), fields are the values.
  Guide: https://docs.influxdata.com/influxdb/v1/write_protocols/line_protocol_tutorial/
  HTTP API: https://docs.influxdata.com/influxdb/v1/tools/api/
* `requests` is installed (requests.post(url, params=..., data=..., auth=(user, password))).
  The InfluxDB 1.x Python package `influxdb` is not.
* The timestamp is the SIMULATED time carried by your payload, not the clock of the
  computer. One HTTP request per value is slow: collect lines and write them in batches.
* The schema (measurement names, tags, fields) is your design. Write it down: your
  data notebooks and your Grafana dashboards will query it.

MQTT with paho-mqtt (already installed)
---------------------------------------
    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="...")
    client.on_connect = ...        subscribe here, so that a reconnection subscribes again
    client.on_message = ...        (client, userdata, msg): msg.topic str, msg.payload bytes
    client.connect(host, port)     host MQTT_BROKER_URL ("mosquitto"), port MQTT_BROKER_PORT (1883)
    client.loop_forever()          keeps listening (blocks)
    client.subscribe(topic, qos)   wildcards: + one level, # everything below
    client.publish(topic, payload, qos=0, retain=False)
Documentation: https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html

Topics starting with "platform/" are reserved for the platform: do not publish there.
"""
import os
import sys

MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
INFLUX_URL = os.getenv("INFLUX_URL", "http://influxdb:8086")
INFLUX_USERNAME = os.getenv("INFLUX_USERNAME", "")
INFLUX_PASSWORD = os.getenv("INFLUX_PASSWORD", "")


# ===========================================================================
# 1. What you listen to
# ===========================================================================
# Which topics carry the readings of your devices (the ones your gateway.py
# publishes), and how you tell from a message which device, which quantity and
# which run (baseline or controlled) it belongs to.
#
import json
import math
import re
import time
from datetime import datetime, timezone
import requests
import paho.mqtt.client as mqtt

ROOT = "group11/"
DB = {"baseline": "base_building", "controlled": "controlled_building"}
START = int(datetime(2002, 1, 1, tzinfo=timezone.utc).timestamp())
# Exact allowlist for InfluxDB tags; the eight command points are logged too.
UNITS = {
    'qh_z1_j': 'J',
    'qh_z2_j': 'J',
    'qh_z3_j': 'J',
    'qh_z4_j': 'J',
    'qc_z1_j': 'J',
    'qc_z2_j': 'J',
    'qc_z3_j': 'J',
    'qc_z4_j': 'J',
    'lights_z1_j': 'J',
    'lights_z2_j': 'J',
    'lights_z3_j': 'J',
    'lights_z4_j': 'J',
    'interiorlights_j': 'J',
    'electricity_j': 'J',
    'heating_j': 'J',
    'cooling_j': 'J',
    'temp_z1': 'degC',
    'temp_z2': 'degC',
    'temp_z3': 'degC',
    'temp_z4': 'degC',
    'operative_z1': 'degC',
    'operative_z2': 'degC',
    'operative_z3': 'degC',
    'operative_z4': 'degC',
    'people_z1': 'persons',
    'people_z2': 'persons',
    'people_z3': 'persons',
    'people_z4': 'persons',
    'sp_z1': 'degC',
    'sp_z2': 'degC',
    'sp_z3': 'degC',
    'sp_z4': 'degC',
    'cool_sp_z1': 'degC',
    'cool_sp_z2': 'degC',
    'cool_sp_z3': 'degC',
    'cool_sp_z4': 'degC',
    'rh_z1': '%',
    'rh_z2': '%',
    'rh_z3': '%',
    'rh_z4': '%',
    'co2_z1': 'ppm',
    'co2_z2': 'ppm',
    'co2_z3': 'ppm',
    'co2_z4': 'ppm',
    'pmv_z1': 'dimensionless',
    'pmv_z2': 'dimensionless',
    'pmv_z3': 'dimensionless',
    'pmv_z4': 'dimensionless',
    'ppd_z1': '%',
    'ppd_z2': '%',
    'ppd_z3': '%',
    'ppd_z4': '%',
    'ach_z1': 'ach',
    'ach_z2': 'ach',
    'ach_z3': 'ach',
    'ach_z4': 'ach',
    'oa_mass_z1': 'kg/s',
    'oa_mass_z2': 'kg/s',
    'oa_mass_z3': 'kg/s',
    'oa_mass_z4': 'kg/s',
    'oa_volume_z1': 'm3/s',
    'oa_volume_z2': 'm3/s',
    'oa_volume_z3': 'm3/s',
    'oa_volume_z4': 'm3/s',
    'lux_z1': 'lux',
    'lux_z2': 'lux',
    'lux_z3': 'lux',
    'lux_z4': 'lux',
    'dimming_z1': 'fraction',
    'dimming_z2': 'fraction',
    'dimming_z3': 'fraction',
    'dimming_z4': 'fraction',
    'shade_z1_w2': 'fraction',
    'shade_z1_w8': 'fraction',
    'shade_z1_w9': 'fraction',
    'shade_z2_w2': 'fraction',
    'shade_z2_w3': 'fraction',
    'shade_z4_w2': 'fraction',
    'outdoor': 'degC',
    'solar': 'W/m2',
    'diffuse': 'W/m2',
    'solar_altitude': 'deg',
    'wind': 'm/s',
    'occupancy_fraction': 'fraction',
    'light_schedule': 'fraction',
    'appliances_schedule': 'fraction',
    'summer': 'fraction',
    'heat_available_z1': 'fraction',
    'heat_available_z2': 'fraction',
    'heat_available_z3': 'fraction',
    'heat_available_z4': 'fraction',
    'cool_available_z1': 'fraction',
    'cool_available_z2': 'fraction',
    'cool_available_z3': 'fraction',
    'cool_available_z4': 'fraction',
    'cmd_z1': 'degC',
    'cmd_z2': 'degC',
    'cmd_z3': 'degC',
    'cmd_z4': 'degC',
    'cool_cmd_z1': 'degC',
    'cool_cmd_z2': 'degC',
    'cool_cmd_z3': 'degC',
    'cool_cmd_z4': 'degC',
    'status_z3': 'degC',
    'status_z4': 'degC',
    'status_z2': 'degC',
    'status_z1': 'degC',
    'cool_status_z3': 'degC',
    'cool_status_z4': 'degC',
    'cool_status_z2': 'degC',
    'cool_status_z1': 'degC',
}
EXPECTED = {"controlled": set(UNITS),
            "baseline": {k for k in UNITS if "cmd_" not in k and "status_" not in k}}
session = requests.Session()
history = {}


# ===========================================================================
# 2. Clean and check
# ===========================================================================
# For every message:
#   - read the payload; a malformed message must not stop the service;
#   - names: map device names to the naming convention of your site;
#   - units: convert if you want to store something else (J -> kWh, W -> kW, ...);
#   - plausibility: physical range of each quantity, values that stop changing
#     for too long (a stuck sensor), jumps that are too fast;
#   - decide what to do with what fails: drop it, store it with a quality flag,
#     raise an alarm on a topic of yours.
#
def decode(run, payload):
    d = json.loads(payload)
    if not isinstance(d, dict) or not re.fullmatch("[0-9a-f]{32}", d["id"]):
        raise ValueError("Invalid run id")
    n = d["step"]
    if (type(n) is not int or not 1 <= n <= 52560 or d["seconds"] != 600
            or type(d["ts"]) is not int or d["ts"] != START + n*600):
        raise ValueError("Invalid step end")
    values = d["values"]
    if not isinstance(values, dict) or set(values) != EXPECTED[run]:
        raise ValueError("Missing or unexpected points")
    if any(type(x) not in (int, float) or not math.isfinite(x) or abs(x)>1e18
           for x in values.values()):
        raise ValueError("Invalid number")
    return d


def clean(run, d):
    # Keep finite readings with a flag rather than hiding possible anomalies.
    values = {k: float(v) for k,v in d["values"].items()}
    suspect = set()
    for k, x in list(values.items()):
        unit = UNITS[k]
        if unit == "J":
            if x < 0:
                suspect.add(k)
            values[k[:-2]+"_kwh"] = x / 3600000
            values[k[:-2]+"_kw"] = x / (1000*d["seconds"])
        if unit in ("fraction", "%") and not -1e-6 <= x <= (1 if unit=="fraction" else 100)+1e-6:
            suspect.add(k)
        if unit in ("ppm","persons","ach","kg/s","m3/s","lux","m/s","W/m2") and x < -1e-6:
            suspect.add(k)
        if unit == "degC" and not -90 <= x <= 100:
            suspect.add(k)
        if k.startswith("temp_z") or k == "outdoor":
            key = (run, k)
            token, t, prev, count = history.get(key, (None, 0, None, 0))
            if token == d["id"] and t >= d["ts"]:
                continue
            adjacent = token == d["id"] and t + 600 == d["ts"]
            count = count+1 if adjacent and x == prev else 1
            if count >= 144 or (adjacent and abs(x-prev)>5):
                suspect.add(k)
            history[key] = (d["id"], d["ts"], x, count)

    # Lab 1 V3 teaching assumptions. Facility meters are separate cross-checks.
    for stem in ("qh", "qc", "lights"):
        values[stem+"_kwh"] = sum(values[f"{stem}_z{i}_kwh"] for i in range(1,5))
    values["lab1_kwh"] = values["qh_kwh"]/4.6 + values["qc_kwh"]/5.4 + values["lights_kwh"]
    return values, suspect


# ===========================================================================
# 3. Store
# ===========================================================================
# Your schema in InfluxDB: measurement(s), tags, fields, timestamp; the database
# of the right run; writing in batches (e.g. every N lines or every few
# seconds) and what happens if InfluxDB does not answer (do not lose the batch).
#
# Choose before starting the service. No changes during a run.
EXPERIMENT = {"baseline": "BaselineFixed", "controlled": "V2"}

def dataset(run, token):
    version = EXPERIMENT[run]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,30}",version) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("Invalid experiment or gateway ID")
    return f"run_{version}_{token}"

def store(run, ts, values, suspect, token):
    measurement = dataset(run, token)
    # One atomic step payload, one HTTP batch. Rewrites at the same timestamp are idempotent.
    lines = []
    for k, v in values.items():
        bad = int(k in suspect)
        lines.append(f"{measurement},experiment={EXPERIMENT[run]},run_id={token},point={k} value={v},suspect={bad}i {ts}")
    batch = "\n".join(lines)
    while True:
        try:
            r = session.post(INFLUX_URL.rstrip("/")+"/write",
                             params={"db": DB[run], "precision": "s"},
                             auth=(INFLUX_USERNAME, INFLUX_PASSWORD), data=batch, timeout=5)
            r.raise_for_status()
            return
        except requests.RequestException as e:
            print("Pending batch", run, ts, e, flush=True)
            time.sleep(2)


# ===========================================================================
# 4. Republish
# ===========================================================================
# The clean values on topics of your own (for your HMI in openHAB and for other
# services): structure of the topics and of the payload.
#
def republish(c, run, d, values, suspect):
    root = ROOT + run + "/"
    # All clean readings in one snapshot for services. Selected scalar topics for the HMI.
    payload = dict(ts=d["ts"], step=d["step"], values=values, suspect=sorted(suspect))
    c.publish(root+"clean", json.dumps(payload, allow_nan=False), retain=True)
    for k in ("outdoor", "heating_kw", "cooling_kw", "electricity_kw", "lab1_kwh"):
        if k not in suspect:
            c.publish(root+k, str(values[k]), retain=True)
    for i in range(1, 5):
        for stem in ("temp", "sp", "cool_sp", "co2", "cmd", "cool_cmd", "status", "cool_status"):
            k = f"{stem}_z{i}"
            if k in values and k not in suspect:
                c.publish(root+k, str(values[k]), retain=True)


# ===========================================================================
# 5. The service
# ===========================================================================
# Connect to the broker, subscribe (in on_connect), handle every message with
# the steps above, and keep running until the Control room stops you.
#
def receive(c, u, msg):
    if msg.retain:
        return
    try:
        run = msg.topic[len(ROOT):].split("/")[0]
        if run not in DB:
            return
        d = decode(run, msg.payload)
        values, suspect = clean(run, d)
        store(run, d["ts"], values, suspect, d["id"])
        if d["step"] == 1 or d["step"] % 144 == 0:
            print("Dataset", DB[run], dataset(run, d["id"]), flush=True)
        ack = dict(id=d["id"], step=d["step"])
        c.publish(ROOT+run+"/stored", json.dumps(ack), qos=1)
        republish(c, run, d, values, suspect)
        if d["step"] % 144 == 0:
            print(run, d["step"], d["ts"], len(values), "stored", sorted(suspect), flush=True)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as e:
        print("Rejected sample", e, flush=True)


def connect(c, u, flags, rc, props):
    c.subscribe(ROOT+"+/sample", qos=1)
    print("Listening", ROOT+"+/sample", flush=True)


def serve():
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.on_connect, c.on_message = connect, receive
    c.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    c.loop_forever()


def main():
    serve()


if __name__ == "__main__":
    main()
