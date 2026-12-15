"""Comfort constraints for the four flat zones, weighted by the number of people at home.

    objectives = [..., *COMFORT]     # adds the columns "PPD>20% [%]" and "CO2>1000ppm [%]"
    objectives = [..., *PMV_COMFORT] # PMV: cold and hot shares, and the EN 16798-1 / ISO 7730 categories

PPD counts only the hours when the thermostat is on (heating not set back to 12 °C, cooling not off):
the night and daytime setbacks come from the schedules, and no design parameter can change them. The PMV shares
count the same hours. PPD > 20 % is |PMV| > 0.85 (PPD = 100 - 95 exp(-0.03353 PMV^4 - 0.2179 PMV^2)).
"""
from functools import partial

import numpy as np
from bdopt import FunctionReader

ZONES = ["Flat2:Zona1", "Flat2:Zona2", "Flat2:Zona3", "Flat2:Zona4"]
OCCUPANTS = "Zone People Occupant Count"
HEATING_SP = "Zone Thermostat Heating Setpoint Temperature"    # 20 on, 12 set back, -50 off
COOLING_SP = "Zone Thermostat Cooling Setpoint Temperature"    # 26 or 28 on, 100 off
PPD = "Zone Thermal Comfort Fanger Model PPD"                  # reported per People object
PMV = "Zone Thermal Comfort Fanger Model PMV"                  # reported per People object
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


def pmv_share(run, low, high, absolute=False):
    """Share of the person-hours (thermostat on) with low < PMV <= high (|PMV| if absolute)."""
    def inside(zone):
        pmv = run.variable("People " + zone, PMV, "Hourly")
        pmv = np.abs(pmv) if absolute else pmv           # run.variable gives a numpy array
        return (pmv > low) & (pmv <= high)
    return _share(run, inside, thermostat_on=True)


def co2_share(run):
    return _share(run, lambda zone: run.variable(zone, CO2, "Hourly") > 1000, thermostat_on=False)


hourly = lambda name: ("Output:Variable", "*", name, "Hourly")
COMFORT = [
    FunctionReader(ppd_share, "PPD>20% [%]", outputs=[hourly(v) for v in (OCCUPANTS, HEATING_SP, COOLING_SP, PPD)]),
    FunctionReader(co2_share, "CO2>1000ppm [%]", outputs=[hourly(v) for v in (OCCUPANTS, CO2)]),
]

# PMV: cold and hot apart, at the threshold of PPD > 20 % (0.85) and of category II (0.5), and the categories of
# EN 16798-1 / ISO 7730 by |PMV| (I <= 0.2, II <= 0.5, III <= 0.7, IV above). partial keeps the bounds in the cache key.
INF = float("inf")
pmv_outputs = [hourly(v) for v in (OCCUPANTS, HEATING_SP, COOLING_SP, PMV)]
PMV_COMFORT = [
    FunctionReader(partial(pmv_share, low=-INF, high=-0.85), "PMV<-0.85 [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=0.85, high=INF), "PMV>+0.85 [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=-INF, high=-0.5), "PMV<-0.5 [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=0.5, high=INF), "PMV>+0.5 [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=-1.0, high=0.2, absolute=True), "Category I [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=0.2, high=0.5, absolute=True), "Category II [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=0.5, high=0.7, absolute=True), "Category III [%]", outputs=pmv_outputs),
    FunctionReader(partial(pmv_share, low=0.7, high=INF, absolute=True), "Category IV [%]", outputs=pmv_outputs),
]
