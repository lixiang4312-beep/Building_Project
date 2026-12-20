"""Make the EMS output variables of meters report once per zone time step.

The platform reads each meter through an EMS sensor and an EnergyManagementSystem:OutputVariable
'Summed, SystemTimestep'. When EnergyPlus splits a zone time step into shorter HVAC (system) steps,
the sensor still holds the meter's value for the whole zone step, and summing it at every system step
counts it several times (lights +35 %, cooling +18 %, hot water +50 % over a year for this model).
'ZoneTimestep' gives exactly the meter values. Usage: python fix_meter_outputs.py in.idf out.idf
"""
import re, sys

def fix(text):
    pattern = re.compile(r"(EnergyManagementSystem:OutputVariable,\s*\n(?:[^\n]*\n){2}\s*Summed,[^\n]*\n\s*)SystemTimestep;",
                         re.I)
    return pattern.subn(r"\1ZoneTimestep;", text)

if __name__ == "__main__":
    text = open(sys.argv[1], encoding="latin-1").read()
    new, n = fix(text)
    open(sys.argv[2], "w", encoding="latin-1").write(new)
    print(f"{n} summed EMS output variables now report per zone time step")
