"""Comfort constraints for the four flat zones, weighted by the number of people at home.

    objectives = [..., *COMFORT]     # adds the columns "PPD>20% [%]" and "CO2>1000ppm [%]"

PPD counts only the hours when the thermostat is on (heating not set back to 12 °C, cooling not off):
the night and daytime setbacks come from the schedules, and no design parameter can change them.
"""
from bdopt import FunctionReader

ZONES = ["Flat2:Zona1", "Flat2:Zona2", "Flat2:Zona3", "Flat2:Zona4"]
OCCUPANTS = "Zone People Occupant Count"
HEATING_SP = "Zone Thermostat Heating Setpoint Temperature"    # 20 on, 12 set back, -50 off
COOLING_SP = "Zone Thermostat Cooling Setpoint Temperature"    # 26 or 28 on, 100 off
PPD = "Zone Thermal Comfort Fanger Model PPD"                  # reported per People object
CO2 = "Zone Air CO2 Concentration"


def _share(run, exceeded, thermostat_on):
    """Percentage of the person-hours in the flat zones where exceeded(zone) is true."""
    total = hit = 0.0
    for zone in ZONES:
        people = run.variable(zone, OCCUPANTS, "Hourly")
        if thermostat_on:
            people = people * ((run.variable(zone, HEATING_SP, "Hourly") > 15)
                               | (run.variable(zone, COOLING_SP, "Hourly") < 50))
        total += people.sum()
        hit += (people * exceeded(zone)).sum()
    return 100 * hit / total


def ppd_share(run):
    return _share(run, lambda zone: run.variable("People " + zone, PPD, "Hourly") > 20, thermostat_on=True)


def co2_share(run):
    return _share(run, lambda zone: run.variable(zone, CO2, "Hourly") > 1000, thermostat_on=False)


hourly = lambda name: ("Output:Variable", "*", name, "Hourly")
COMFORT = [
    FunctionReader(ppd_share, "PPD>20% [%]", outputs=[hourly(v) for v in (OCCUPANTS, HEATING_SP, COOLING_SP, PPD)]),
    FunctionReader(co2_share, "CO2>1000ppm [%]", outputs=[hourly(v) for v in (OCCUPANTS, CO2)]),
]
