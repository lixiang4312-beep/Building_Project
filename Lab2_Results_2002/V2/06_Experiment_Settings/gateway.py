#!/usr/bin/env python3
"""
gateway.py -- your device gateway (STUDENT FILE).

The idea
--------
Imagine you were given a real building in which you installed sensors and
actuators (you chose them in "Building & devices > Sensors & actuators"). Real
IoT devices would publish their readings on an MQTT broker and receive commands
from it. There is no physical building here: EnergyPlus, packed as an FMU,
computes what those sensors would measure. This script plays the role of ALL
your field devices:

    EnergyPlus (FMU)  --values-->  gateway.py  --MQTT publish-->   broker  --> your subscriber, HMI, controller
    EnergyPlus (FMU)  <--inputs--  gateway.py  <--MQTT subscribe--  broker  <-- your controller, operator

Everything about how the devices talk is your design: topic names, payload
format, how often a sensor publishes, how a command is accepted or refused.

How it is run
-------------
You do not run it by hand. In "BMS > Control room" you press Start on the
building: the platform runs this file once (working directory Workspace/devices)
with three environment variables:

    SBEP_RUN           "baseline"   native EnergyPlus control; the baseline FMU has NO
                                    actuator inputs: you can only publish sensors.
                       "controlled" the FMU has the actuator inputs you chose: commands
                                    you receive can change the building.
    SBEP_MODE          "fast"       step as fast as EnergyPlus can.
                       "scaled"     wait SBEP_STEP_SECONDS of real time between steps.
                       "sync"       wait for your controller at every step (a handshake
                                    you design, e.g. publish a "tick", wait for an "ack").
    SBEP_STEP_SECONDS  seconds of real time per step in "scaled" mode.

The script must end with exit code 0 when the simulation is finished and a
non-zero code if something went wrong. Everything you print() appears in the
log of the Control room: print what helps you debug.

Rules
-----
* Topics starting with "platform/" are reserved for the platform: do not use them.
* Broker: host from the environment variable MQTT_BROKER_URL (default "mosquitto"),
  port MQTT_BROKER_PORT (default 1883).
* Both runs should publish the same sensors on comparable topics, and the data of
  the two runs must be distinguishable (put the run in the topic or in the payload).

The platform library: building.py
---------------------------------
`from building import Building, BuildingStopped` gives you the building. Its API:

    b = Building(run)              run = "baseline" or "controlled"
    b.outputs                      list of FMU output names  (your sensors)
    b.inputs                       list of FMU input names   (your actuators; empty in baseline)
    b.step_size, b.steps_total     seconds per step, number of steps of the run
    b.start(initial)               start EnergyPlus; initial = {input name: value} or None
    b.read()                       values at the current time (before the first step)
    b.step()                       advance one step; returns
                                   {"step": n, "time": seconds, "ts": "2026-01-01T00:10:00",
                                    "values": {output name: value}}
    b.set(name, value)             set an input; applied at the next step()
    b.set_many({name: value})      same, for several inputs
    b.done                         True when the last step has been made
    b.close()                      stop EnergyPlus (or use "with Building(run) as b:")

    BuildingStopped                raised by step() if EnergyPlus died: stop and exit non-zero.

Use "ts" (the SIMULATED time) as the timestamp of your measurements, not the clock
of the computer: a week of simulation can run in one minute.

MQTT with paho-mqtt (already installed)
---------------------------------------
    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="...")
    client.on_connect = ...        called when connected: subscribe there
    client.on_message = ...        called for every message received: (client, userdata, msg)
                                   msg.topic is a str, msg.payload is bytes
    client.connect(host, port)
    client.loop_start()            network loop in a background thread
    client.subscribe(topic, qos)
    client.publish(topic, payload, qos=0, retain=False)
Documentation: https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html
Careful: on_message runs in another thread. Do not call b.set() from there
directly: store the command, and apply it in your main loop before b.step().
"""
import os
import sys

from building import Building

RUN = os.getenv("SBEP_RUN", "baseline")
MODE = os.getenv("SBEP_MODE", "fast")
STEP_SECONDS = float(os.getenv("SBEP_STEP_SECONDS", "1.0"))
MQTT_BROKER_URL = os.getenv("MQTT_BROKER_URL", "mosquitto")
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))


# ===========================================================================
# 1. Your devices
# ===========================================================================
# Describe your sensors and actuators: which FMU variable each one reads or
# drives, its name in your installation, its unit, and the parameters it needs
# (for a sensor: when it publishes; for an actuator: the range it accepts and
# the value it holds until somebody commands it).
# Start by running the building once: show_building() below prints the exact
# names of the FMU outputs and inputs.
#
import json
import math
import queue
import threading
import time
import uuid
from datetime import datetime, timezone
import paho.mqtt.client as mqtt

ROOT = "group11/"
YEAR = 2002
# FMU name -> (site point, raw unit). Each step doubles as a heartbeat.
SENSORS = {
    'Zone_Ideal_Loads_Supply_Air_Sensible_Heating_Energy_ZONA1_IDEAL_LOADS_AIR': ('qh_z1_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Sensible_Heating_Energy_ZONA2_IDEAL_LOADS_AIR': ('qh_z2_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Sensible_Heating_Energy_ZONA3_IDEAL_LOADS_AIR': ('qh_z3_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Sensible_Heating_Energy_ZONA4_IDEAL_LOADS_AIR': ('qh_z4_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Total_Cooling_Energy_ZONA1_IDEAL_LOADS_AIR': ('qc_z1_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Total_Cooling_Energy_ZONA2_IDEAL_LOADS_AIR': ('qc_z2_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Total_Cooling_Energy_ZONA3_IDEAL_LOADS_AIR': ('qc_z3_j', 'J'),
    'Zone_Ideal_Loads_Supply_Air_Total_Cooling_Energy_ZONA4_IDEAL_LOADS_AIR': ('qc_z4_j', 'J'),
    'Zone_Lights_Electricity_Energy_ZONA1': ('lights_z1_j', 'J'),
    'Zone_Lights_Electricity_Energy_ZONA2': ('lights_z2_j', 'J'),
    'Zone_Lights_Electricity_Energy_ZONA3': ('lights_z3_j', 'J'),
    'Zone_Lights_Electricity_Energy_ZONA4': ('lights_z4_j', 'J'),
    'InteriorLights_Electricity': ('interiorlights_j', 'J'),
    'Electricity_Facility': ('electricity_j', 'J'),
    'DistrictHeating_Facility': ('heating_j', 'J'),
    'DistrictCooling_Facility': ('cooling_j', 'J'),
    'Zone_Mean_Air_Temperature_ZONA1': ('temp_z1', 'degC'),
    'Zone_Mean_Air_Temperature_ZONA2': ('temp_z2', 'degC'),
    'Zone_Mean_Air_Temperature_ZONA3': ('temp_z3', 'degC'),
    'Zone_Mean_Air_Temperature_ZONA4': ('temp_z4', 'degC'),
    'Zone_Operative_Temperature_ZONA1': ('operative_z1', 'degC'),
    'Zone_Operative_Temperature_ZONA2': ('operative_z2', 'degC'),
    'Zone_Operative_Temperature_ZONA3': ('operative_z3', 'degC'),
    'Zone_Operative_Temperature_ZONA4': ('operative_z4', 'degC'),
    'Zone_People_Occupant_Count_ZONA1': ('people_z1', 'persons'),
    'Zone_People_Occupant_Count_ZONA2': ('people_z2', 'persons'),
    'Zone_People_Occupant_Count_ZONA3': ('people_z3', 'persons'),
    'Zone_People_Occupant_Count_ZONA4': ('people_z4', 'persons'),
    'Zone_Thermostat_Heating_Setpoint_Temperature_ZONA1': ('sp_z1', 'degC'),
    'Zone_Thermostat_Heating_Setpoint_Temperature_ZONA2': ('sp_z2', 'degC'),
    'Zone_Thermostat_Heating_Setpoint_Temperature_ZONA3': ('sp_z3', 'degC'),
    'Zone_Thermostat_Heating_Setpoint_Temperature_ZONA4': ('sp_z4', 'degC'),
    'Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA1': ('cool_sp_z1', 'degC'),
    'Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA2': ('cool_sp_z2', 'degC'),
    'Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA3': ('cool_sp_z3', 'degC'),
    'Zone_Thermostat_Cooling_Setpoint_Temperature_ZONA4': ('cool_sp_z4', 'degC'),
    'Zone_Air_Relative_Humidity_ZONA1': ('rh_z1', '%'),
    'Zone_Air_Relative_Humidity_ZONA2': ('rh_z2', '%'),
    'Zone_Air_Relative_Humidity_ZONA3': ('rh_z3', '%'),
    'Zone_Air_Relative_Humidity_ZONA4': ('rh_z4', '%'),
    'Zone_Air_CO2_Concentration_ZONA1': ('co2_z1', 'ppm'),
    'Zone_Air_CO2_Concentration_ZONA2': ('co2_z2', 'ppm'),
    'Zone_Air_CO2_Concentration_ZONA3': ('co2_z3', 'ppm'),
    'Zone_Air_CO2_Concentration_ZONA4': ('co2_z4', 'ppm'),
    'Zone_Thermal_Comfort_Fanger_Model_PMV_ZONA1': ('pmv_z1', 'dimensionless'),
    'Zone_Thermal_Comfort_Fanger_Model_PMV_ZONA2': ('pmv_z2', 'dimensionless'),
    'Zone_Thermal_Comfort_Fanger_Model_PMV_ZONA3': ('pmv_z3', 'dimensionless'),
    'Zone_Thermal_Comfort_Fanger_Model_PMV_ZONA4': ('pmv_z4', 'dimensionless'),
    'Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA1': ('ppd_z1', '%'),
    'Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA2': ('ppd_z2', '%'),
    'Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA3': ('ppd_z3', '%'),
    'Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA4': ('ppd_z4', '%'),
    'Zone_Ventilation_Air_Change_Rate_ZONA1': ('ach_z1', 'ach'),
    'Zone_Ventilation_Air_Change_Rate_ZONA2': ('ach_z2', 'ach'),
    'Zone_Ventilation_Air_Change_Rate_ZONA3': ('ach_z3', 'ach'),
    'Zone_Ventilation_Air_Change_Rate_ZONA4': ('ach_z4', 'ach'),
    'Zone_Ideal_Loads_Outdoor_Air_Mass_Flow_Rate_ZONA1_IDEAL_LOADS_AIR': ('oa_mass_z1', 'kg/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Mass_Flow_Rate_ZONA2_IDEAL_LOADS_AIR': ('oa_mass_z2', 'kg/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Mass_Flow_Rate_ZONA3_IDEAL_LOADS_AIR': ('oa_mass_z3', 'kg/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Mass_Flow_Rate_ZONA4_IDEAL_LOADS_AIR': ('oa_mass_z4', 'kg/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Standard_Density_Volume_Flow_Rate_ZONA1_IDEAL_LOADS_AIR': ('oa_volume_z1', 'm3/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Standard_Density_Volume_Flow_Rate_ZONA2_IDEAL_LOADS_AIR': ('oa_volume_z2', 'm3/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Standard_Density_Volume_Flow_Rate_ZONA3_IDEAL_LOADS_AIR': ('oa_volume_z3', 'm3/s'),
    'Zone_Ideal_Loads_Outdoor_Air_Standard_Density_Volume_Flow_Rate_ZONA4_IDEAL_LOADS_AIR': ('oa_volume_z4', 'm3/s'),
    'Daylighting_Reference_Point_1_Illuminance_ZONA1': ('lux_z1', 'lux'),
    'Daylighting_Reference_Point_1_Illuminance_ZONA2': ('lux_z2', 'lux'),
    'Daylighting_Reference_Point_1_Illuminance_ZONA3': ('lux_z3', 'lux'),
    'Daylighting_Reference_Point_1_Illuminance_ZONA4': ('lux_z4', 'lux'),
    'Daylighting_Lighting_Power_Multiplier_ZONA1': ('dimming_z1', 'fraction'),
    'Daylighting_Lighting_Power_Multiplier_ZONA2': ('dimming_z2', 'fraction'),
    'Daylighting_Lighting_Power_Multiplier_ZONA3': ('dimming_z3', 'fraction'),
    'Daylighting_Lighting_Power_Multiplier_ZONA4': ('dimming_z4', 'fraction'),
    'Shading_On_Fraction_ZONA1_WALL_2': ('shade_z1_w2', 'fraction'),
    'Shading_On_Fraction_ZONA1_WALL_8': ('shade_z1_w8', 'fraction'),
    'Shading_On_Fraction_ZONA1_WALL_9': ('shade_z1_w9', 'fraction'),
    'Shading_On_Fraction_ZONA2_WALL_2': ('shade_z2_w2', 'fraction'),
    'Shading_On_Fraction_ZONA2_WALL_3': ('shade_z2_w3', 'fraction'),
    'Shading_On_Fraction_ZONA4_WALL_2': ('shade_z4_w2', 'fraction'),
    'Site_Outdoor_Air_Drybulb_Temperature': ('outdoor', 'degC'),
    'Site_Direct_Solar_Radiation_Rate_per_Area': ('solar', 'W/m2'),
    'Site_Diffuse_Solar_Radiation_Rate_per_Area': ('diffuse', 'W/m2'),
    'Site_Solar_Altitude_Angle': ('solar_altitude', 'deg'),
    'Site_Wind_Speed': ('wind', 'm/s'),
    'Schedule_Value_EN16798_1_RES_OCC': ('occupancy_fraction', 'fraction'),
    'Schedule_Value_EN16798_1_RES_LIGHT': ('light_schedule', 'fraction'),
    'Schedule_Value_EN16798_1_RES_APPLIANCES': ('appliances_schedule', 'fraction'),
    'Schedule_Value_SUMMER_NORTHERN_HEMISPHERE': ('summer', 'fraction'),
    'Schedule_Value_ZONA1_HEATING_AVAILABILITY_SCH': ('heat_available_z1', 'fraction'),
    'Schedule_Value_ZONA2_HEATING_AVAILABILITY_SCH': ('heat_available_z2', 'fraction'),
    'Schedule_Value_ZONA3_HEATING_AVAILABILITY_SCH': ('heat_available_z3', 'fraction'),
    'Schedule_Value_ZONA4_HEATING_AVAILABILITY_SCH': ('heat_available_z4', 'fraction'),
    'Schedule_Value_ZONA1_COOLING_AVAILABILITY_SCH': ('cool_available_z1', 'fraction'),
    'Schedule_Value_ZONA2_COOLING_AVAILABILITY_SCH': ('cool_available_z2', 'fraction'),
    'Schedule_Value_ZONA3_COOLING_AVAILABILITY_SCH': ('cool_available_z3', 'fraction'),
    'Schedule_Value_ZONA4_COOLING_AVAILABILITY_SCH': ('cool_available_z4', 'fraction'),
    'ZONA3_Heating_Setpoint_status': ('status_z3', 'degC'),
    'ZONA4_Heating_Setpoint_status': ('status_z4', 'degC'),
    'ZONA2_Heating_Setpoint_status': ('status_z2', 'degC'),
    'ZONA1_Heating_Setpoint_status': ('status_z1', 'degC'),
    'ZONA3_Cooling_Setpoint_status': ('cool_status_z3', 'degC'),
    'ZONA4_Cooling_Setpoint_status': ('cool_status_z4', 'degC'),
    'ZONA2_Cooling_Setpoint_status': ('cool_status_z2', 'degC'),
    'ZONA1_Cooling_Setpoint_status': ('cool_status_z1', 'degC'),
}
# Site command -> (FMU name, initial, min, max), in degC. Hold until updated.
ACTIONS = {
    'cmd_z1': ('ZONA1_Heating_Setpoint_FMU', 20, 12, 22),
    'cmd_z2': ('ZONA2_Heating_Setpoint_FMU', 20, 12, 22),
    'cmd_z3': ('ZONA3_Heating_Setpoint_FMU', 20, 12, 22),
    'cmd_z4': ('ZONA4_Heating_Setpoint_FMU', 20, 12, 22),
    'cool_cmd_z1': ('ZONA1_Cooling_Setpoint_FMU', 100, 26, 100),
    'cool_cmd_z2': ('ZONA2_Cooling_Setpoint_FMU', 100, 26, 100),
    'cool_cmd_z3': ('ZONA3_Cooling_Setpoint_FMU', 100, 26, 100),
    'cool_cmd_z4': ('ZONA4_Cooling_Setpoint_FMU', 100, 26, 100),
}
DEFAULTS = {k: spec[1] for k, spec in ACTIONS.items()}


def checked(k, value):
    _, _, lo, hi = ACTIONS[k]
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError(k)
    if k.startswith("cool_cmd_") and value not in (26, 28, 100):
        raise ValueError("Unknown cooling mode")
    return float(value)


def check_model(b, run):
    controlled = run == "controlled"
    expected = {n for n in SENSORS if controlled or not n.endswith("_status")}
    inputs = {v[0] for v in ACTIONS.values()} if controlled else set()
    if set(b.outputs) != expected or set(b.inputs) != inputs:
        raise ValueError("Wrong FMU: check names, roles and export")
    if (b.step_size, b.steps_total, b.start_time) != (600, 52560, 0) or b.parameters.get("fmu_warmup_time"):
        raise ValueError("Select 6 steps/hour, day 0 to 365, no extra warm-up")
    if controlled:
        for i, n in enumerate(b.parameters["action_names"]):
            if (n, b.parameters["action_min"][i], b.parameters["action_max"][i]) not in {
                    (v[0], v[2], v[3]) for v in ACTIONS.values()}:
                raise ValueError("Action limits changed: " + n)


# ===========================================================================
# 2. Topics and payloads
# ===========================================================================
# Design the MQTT side of each device:
#   - the topic a sensor publishes on, and the one an actuator listens on;
#   - the payload: which fields (value, unit, timestamp, run, quality, ...)
#     and in which format (JSON is the usual choice);
#   - when a sensor publishes: every step, only when the value changed by more
#     than a threshold (deadband), plus a periodic "I am alive" message
#     (heartbeat) so that a silent sensor can be told apart from a dead one;
#   - how a command is read and checked: a value outside the range or a
#     malformed message must not reach the building.
#
def send(c, topic, data):
    result = c.publish(topic, json.dumps(data, allow_nan=False, separators=(",", ":")), qos=1)
    if result.rc:
        raise ConnectionError(result.rc)


class Link:
    """Network callbacks only enqueue messages. The main thread owns the FMU."""
    def __init__(self, run, mode):
        self.root = ROOT + run + "/"
        self.token = uuid.uuid4().hex
        self.sync = mode == "sync" and run == "controlled"
        self.ready = threading.Event()
        self.commands = queue.Queue()
        self.receipts = queue.Queue()
        self.pending = {}
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.c.on_connect = self.connect
        self.c.on_message = self.receive
        self.c.on_subscribe = self.subscribed

    def connect(self, c, u, flags, rc, props):
        c.subscribe([(self.root + t, 1) for t in ("stored", "reply", "cmd/+")])

    def subscribed(self, c, u, mid, codes, props):
        if not any(code.is_failure for code in codes):
            self.ready.set()

    def receive(self, c, u, msg):
        if msg.retain:
            return
        try:
            key = msg.topic[len(self.root):]
            d = json.loads(msg.payload)
            if key.startswith("cmd/") and not self.sync:
                k = key[4:]
                self.commands.put((k, checked(k, d["value"] if isinstance(d, dict) else d)))
            elif isinstance(d, dict) and d.get("id") == self.token and type(d.get("step")) is int:
                if key == "stored":
                    self.receipts.put(d["step"])
                elif key == "reply" and self.sync and set(d["actions"]) == set(ACTIONS):
                    self.commands.put((d["step"], {k: checked(k, d["actions"][k]) for k in ACTIONS}))
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            print("Rejected MQTT command", msg.topic, flush=True)

    def targets(self, step, ts, previous, held):
        if not self.sync:
            while not self.commands.empty():
                k, value = self.commands.get_nowait()
                held[k] = value
            return held
        tick = dict(id=self.token, step=step, ts=ts, previous=previous)
        for attempt in range(3):
            send(self.c, self.root + "tick", tick)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    n, values = self.commands.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if n == step:
                    return values
        raise TimeoutError("No matching reply. Check ai/controller.py")

    def sample(self, step, ts, values, last):
        # First sample verifies the subscriber. Then allow up to 12 in flight.
        frame = dict(id=self.token, step=step, ts=ts, seconds=600, values=values)
        self.pending[step] = frame
        send(self.c, self.root + "sample", frame)
        if step != 1 and len(self.pending) < 12 and not last:
            return
        for attempt in range(3):
            while self.pending:
                try:
                    self.pending.pop(self.receipts.get(timeout=10), None)
                except queue.Empty:
                    break
            if not self.pending:
                return
            if attempt < 2:
                for frame in self.pending.values():
                    send(self.c, self.root + "sample", frame)
        raise TimeoutError(f"Check subscriber/InfluxDB. Unconfirmed: {list(self.pending)}")


# ===========================================================================
# 3. The gateway
# ===========================================================================
# The loop of a field gateway, in order:
#   a. connect to the broker; in the controlled run, subscribe to the command
#      topics of your actuators;
#   b. open the building for RUN and start it (actuators at their default values);
#   c. until the building is done:
#        - apply the commands received since the last step,
#        - advance one step,
#        - publish the sensors that must be published,
#        - wait according to MODE ("scaled": STEP_SECONDS; "sync": your handshake);
#   d. close the building and the MQTT connection, exit with code 0;
#      if EnergyPlus stops (BuildingStopped) exit with a non-zero code.
#
def epoch(stamp):
    return int(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp())


def controller_feedback(values, history):
    """Called once per completed frame. Retries reuse this snapshot."""
    data = {k: v for k, v in values.items()
            if k in ('occupancy_fraction', 'outdoor', 'solar', 'diffuse', 'solar_altitude')
            or k.startswith(('temp_z','ach_z','pmv_z','people_z','cmd_z','cool_cmd_z'))}
    temps = tuple(values[f'temp_z{i}'] for i in range(1,5))
    if len(history) == 3:
        old = history.pop(0)
        for i,(current,past) in enumerate(zip(temps,old),1):
            data[f'delta30_z{i}'] = current - past
    history.append(temps)
    return data



def gateway():
    if RUN not in ("baseline", "controlled") or MODE not in ("sync", "scaled", "fast"):
        raise ValueError("Unknown run or mode")
    link = Link(RUN, MODE)
    link.c.connect(MQTT_BROKER_URL, MQTT_BROKER_PORT)
    link.c.loop_start()
    try:
        if not link.ready.wait(10):
            raise TimeoutError("No MQTT subscription")
        with Building(RUN, year=YEAR) as b:
            check_model(b, RUN)
            held = DEFAULTS.copy() if b.inputs else {}
            b.start({ACTIONS[k][0]: v for k, v in held.items()})
            previous = {}
            trend_history = []
            while not b.done:
                if b.inputs:
                    held = link.targets(b.step_no + 1, epoch(b.timestamp), previous, held)
                    b.set_many({ACTIONS[k][0]: v for k, v in held.items()})
                frame = b.step()
                values = {SENSORS[k][0]: float(v) for k, v in frame["values"].items()}
                if not all(math.isfinite(v) for v in values.values()):
                    raise ValueError(f"Nonfinite FMU output at step {frame['step']}")
                values.update(held)
                previous = controller_feedback(values, trend_history) if b.inputs else {}
                link.sample(frame["step"], epoch(frame["ts"]), values, b.done)
                if frame["step"] % 144 == 0:
                    print(RUN, "stored through", frame["ts"], frame["step"], flush=True)
                if MODE == "scaled" and not b.done:
                    time.sleep(STEP_SECONDS)
    finally:
        link.c.disconnect()
        link.c.loop_stop()
    # BuildingStopped and other failures propagate to the Control room as non-zero exits.


# ===========================================================================
# Given: list what your building exposes
# ===========================================================================
def show_building():
    """Print the FMU outputs (sensors) and inputs (actuators) of this run."""
    with Building(RUN, year=YEAR, publish_status=False) as b:
        print(f"Run {RUN}: {b.steps_total} steps of {b.step_size:g} s", flush=True)
        print("FMU outputs (sensors):  ", b.outputs, flush=True)
        print("FMU inputs (actuators): ", b.inputs, flush=True)


def main():
    show_building()
    gateway()


if __name__ == "__main__":
    main()
