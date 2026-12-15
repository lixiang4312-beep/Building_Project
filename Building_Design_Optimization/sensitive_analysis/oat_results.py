"""Save and read the results of a one-at-a-time sensitivity analysis, one CSV file per parameter.

    res = evaluator.evaluate(samples, keep_input=True)
    save_results(res, "outputs/external_wall_insulation.csv")     # energy in kWh
    data = load_results("outputs/external_wall_insulation.csv")    # after a kernel restart: no new simulation
"""
from pathlib import Path

import pandas as pd

J_PER_KWH = 3.6e6
HEATING_COP, COOLING_EER = 4.6, 5.4


def save_results(res, path):
    """Write the table of evaluator.evaluate(..., keep_input=True) to a CSV file and return what was written.

    Energy meters (columns ending in ':Facility' or ':Electricity', in J) are converted to kWh and renamed '<meter> [kWh]'.
    """
    out = res.copy()
    for col in list(out.columns):
        if col.endswith((":Facility", ":Electricity")):
            out[col] = out[col] / J_PER_KWH
            out = out.rename(columns={col: col + " [kWh]"})
    Path(path).parent.mkdir(parents=True, exist_ok=True)      # e.g. outputs/
    out.to_csv(path, index=False)
    return out


def load_results(path):
    """Read a file written by save_results: the first column is the parameter, the others the results."""
    return pd.read_csv(path)


def electricity(data):
    """Estimated electricity [kWh]: lighting + heating / 4.6 + cooling / 5.4."""
    return (data["InteriorLights:Electricity [kWh]"] + data["DistrictHeating:Facility [kWh]"] / HEATING_COP
            + data["DistrictCooling:Facility [kWh]"] / COOLING_EER)
