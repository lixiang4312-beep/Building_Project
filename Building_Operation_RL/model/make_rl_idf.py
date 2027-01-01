"""Make the RL version of the Res-Flat2 model: the EMS rules stay, and 5 FMU inputs can override them.

Convention for every input: a value in its valid range -> the RL value is applied;
a negative value (initial value -1), or a warm-up step -> the model's own rule decides.
So the baseline FMU (inputs held at their initial value) runs the rules, and the
controller sends -1 for the quantities a season's agent does not control.

    Input        Valid        Drives
    RL_HeatSP    >= 10        heating setpoint of the 3 heating actuators (clamped to 12-22 degC)
    RL_CoolSP    >= 20        cooling setpoint of the 3 cooling actuators (clamped to 24-30 degC)
    RL_BlindE    >= 0         east blinds Zona1_Wall_2, Zona2_Wall_2, Zona4_Wall_2 (>= 0.5 = down)
    RL_BlindS    >= 0         south blinds Zona1_Wall_8, Zona1_Wall_9 (>= 0.5 = down)
    RL_NatVent   >= 0         natural ventilation of Zona1-4, fraction of the design ACH (0-1)

The north blind (Zona2_Wall_3) and the CO2 mechanical ventilation keep their rules.
The thresholds 10 and 20 also catch the 0 that a To:Variable reads in the first warm-up step.

Usage: python make_rl_idf.py <input.idf> <output.idf>
"""
import re
import sys

NAT_VENT_ACH = 5.99909773400383          # design value of the ZoneVentilation objects
INPUTS = ["RL_HeatSP", "RL_CoolSP", "RL_BlindE", "RL_BlindS", "RL_NatVent"]
EAST = {"Set_Shade_Control_State": "Flat2:Zona1_Wall_2",
        "Set_Shade_Control_State4": "Flat2:Zona2_Wall_2",
        "Set_Shade_Control_State6": "Flat2:Zona4_Wall_2"}
SOUTH = {"Set_Shade_Control_State2": "Flat2:Zona1_Wall_8",
         "Set_Shade_Control_State3": "Flat2:Zona1_Wall_9"}
ZONES = ["Zona1", "Zona2", "Zona3", "Zona4"]


def find_program(text, name):
    """Return (start, end, lines) of the EnergyManagementSystem:Program called `name`."""
    pattern = re.compile(r"^[ \t]*EnergyManagementSystem:Program,[ \t]*\n[ \t]*" + re.escape(name)
                         + r"[ \t]*,[^\n]*\n(.*?);[^\n]*\n", re.S | re.M | re.I)
    match = pattern.search(text)
    if not match:
        raise SystemExit(f"program {name} not found")
    lines = [re.sub(r"!.*", "", l).strip().rstrip(",;").strip() for l in (match.group(1) + ";").splitlines()]
    return match.start(), match.end(), [l for l in lines if l]


def program(name, lines):
    body = ",\n".join("    " + l for l in lines)
    return f"EnergyManagementSystem:Program,\n    {name},\n{body};\n"


def wrap(name, lines, condition, rl_lines):
    """IF condition -> RL lines, ELSE -> the rule. Lines before the rule's first IF stay in front."""
    first_if = next(i for i, l in enumerate(lines) if l.upper().startswith("IF "))
    return program(name, lines[:first_if]
                   + [f"IF ({condition}) && (WarmupFlag == 0)"] + rl_lines + ["ELSE"]
                   + lines[first_if:] + ["ENDIF"])


def replace_program(text, name, build):
    start, end, lines = find_program(text, name)
    return text[:start] + build(lines) + text[end:]


def main(src, dst):
    text = open(src, encoding="latin-1").read()
    for name in INPUTS:
        if re.search(r"^\s*" + name + r"\s*,", text, re.M | re.I):
            raise SystemExit(f"{name} exists already: run this on the model without RL inputs")

    # heating and cooling setpoint programs
    for zone in ["ZONE1", "ZONE2", "ZONE34"]:
        actuator = {"ZONE1": "ZONA1", "ZONE2": "ZONA2", "ZONE34": "ZONA34"}[zone]
        text = replace_program(text, f"MYCOMPUTEDHEATINGSETPOINTPROG:{zone}", lambda l, a=actuator, z=zone: wrap(
            f"MYCOMPUTEDHEATINGSETPOINTPROG:{z}", l, "RL_HeatSP >= 10",
            ["SET RL_HeatSP_cmd = @Max RL_HeatSP 12", "SET RL_HeatSP_cmd = @Min RL_HeatSP_cmd 22",
             f"SET {a}:HEATWINTER = RL_HeatSP_cmd"]))
        text = replace_program(text, f"MYCOMPUTEDCOOLINGSETPOINTPROG:{zone}", lambda l, a=actuator, z=zone: wrap(
            f"MYCOMPUTEDCOOLINGSETPOINTPROG:{z}", l, "RL_CoolSP >= 20",
            ["SET RL_CoolSP_cmd = @Max RL_CoolSP 24", "SET RL_CoolSP_cmd = @Min RL_CoolSP_cmd 30",
             f"SET {a}:COOLINGSP = RL_CoolSP_cmd"]))

    # east and south blinds
    for programs, rl in [(EAST, "RL_BlindE"), (SOUTH, "RL_BlindS")]:
        for name, window in programs.items():
            actuator = f"{window}_0_0_0_0_0_Win_Shading_Deploy_Status"
            text = replace_program(text, name, lambda l, n=name, a=actuator, r=rl: wrap(
                n, l, f"{r} >= 0",
                [f"IF {r} >= 0.5", f"SET {a} = Shade_Status_Exterior_Blind_On",
                 "ELSE", f"SET {a} = Shade_Status_Off", "ENDIF"]))

    # natural ventilation: new actuators, zone volumes and one program
    extra = ["\n!- ===== RL inputs and natural-ventilation override (make_rl_idf.py) =====\n"]
    for name in INPUTS:
        extra.append(f"ExternalInterface:FunctionalMockupUnitExport:To:Variable,\n"
                     f"    {name},\n    {name}_FMU,\n    -1;\n")
    vent_lines = []
    for z in ZONES:
        extra.append(f"EnergyManagementSystem:Actuator,\n    RL_NatVent_{z}_act,\n"
                     f"    Flat2:{z} Nat Vent,\n    Zone Ventilation,\n    Air Exchange Flow Rate;\n")
        extra.append(f"EnergyManagementSystem:InternalVariable,\n    RL_Volume_{z},\n"
                     f"    Flat2:{z},\n    Zone Air Volume;\n")
    vent_lines.append("IF (RL_NatVent >= 0) && (WarmupFlag == 0)")
    vent_lines.append("SET RL_NatVent_cmd = @Min RL_NatVent 1")
    for z in ZONES:
        vent_lines.append(f"SET RL_NatVent_{z}_act = RL_NatVent_cmd * {NAT_VENT_ACH} * RL_Volume_{z} / 3600")
    vent_lines.append("ELSE")
    for z in ZONES:
        vent_lines.append(f"SET RL_NatVent_{z}_act = Null")
    vent_lines.append("ENDIF")
    extra.append(program("RL_NatVent_Override", vent_lines))
    extra.append("EnergyManagementSystem:ProgramCallingManager,\n    RL_NatVent_Override_Manager,\n"
                 "    BeginTimestepBeforePredictor,\n    RL_NatVent_Override;\n")

    # the 4 cooling energy outputs are not used by the agents
    text = re.sub(r"ExternalInterface:FunctionalMockupUnitExport:From:Variable,[^;]*Zone Air System Sensible Cooling Energy[^;]*;[^\n]*\n",
                  "", text, flags=re.I)

    open(dst, "w", encoding="latin-1").write(text.rstrip("\n") + "\n" + "\n".join(extra))
    print("written", dst)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
