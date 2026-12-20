"""Season environments for the RL control of Res-Flat2, shared by RL_training.ipynb and controller.py.

winter (15 Oct - 15 Apr): heating setpoint, east and south blinds
summer (16 Apr - 14 Oct): cooling setpoint, east and south blinds, natural ventilation
Inputs a season does not control are sent -1: the rule of the idf decides.
"""
import os
import shutil
import tempfile
import time

import gymnasium
import numpy as np

DAY = 86400
STEP = 600                      # s
DECISION_STEPS = 6              # one decision per hour
EPISODE_DAYS = 28               # training episode
YEAR_START_WEEKDAY = 1          # 1 Jan 2002 (RunPeriod) was a Tuesday

FMU_INPUTS = ["RL_HeatSP_FMU", "RL_CoolSP_FMU", "RL_BlindE_FMU", "RL_BlindS_FMU", "RL_NatVent_FMU"]
RULE = -1.0

SEASONS = {
    "winter": {
        "segments": [(0, 105), (287, 365)],        # (start day, end day) counted from 1 Jan 00:00
        "actions": ["RL_HeatSP_FMU", "RL_BlindE_FMU", "RL_BlindS_FMU"],
    },
    "summer": {
        "segments": [(105, 287)],
        "actions": ["RL_CoolSP_FMU", "RL_BlindE_FMU", "RL_BlindS_FMU", "RL_NatVent_FMU"],
    },
}
ACTION_RANGE = {
    "RL_HeatSP_FMU": (16.0, 22.0),
    "RL_CoolSP_FMU": (24.0, 28.0),
    "RL_BlindE_FMU": (0.0, 1.0),
    "RL_BlindS_FMU": (0.0, 1.0),
    "RL_NatVent_FMU": (0.0, 1.0),
}

ZONES = ["ZONA1", "ZONA2", "ZONA3", "ZONA4"]
SHADE = "Surface_Shading_Device_Is_On_Time_Fraction_{}_0_0_0_0_0_WIN"
# (FMU output, offset, scale): the agent sees (value - offset) / scale
OBSERVED = (
    [("Site_Outdoor_Air_Drybulb_Temperature", 10.0, 10.0),
     ("Site_Direct_Solar_Radiation_Rate_per_Area", 0.0, 500.0)]
    + [(f"Zone_Mean_Air_Temperature_{z}", 22.0, 4.0) for z in ZONES]
    + [(f"Zone_Thermal_Comfort_Fanger_Model_PPD_{z}", 0.0, 50.0) for z in ZONES]
    + [(f"Zone_People_Occupant_Count_{z}", 0.0, 1.0) for z in ZONES]
    + [(SHADE.format(w), 0.0, 1.0) for w in ("ZONA1_WALL_2", "ZONA1_WALL_8")]   # east, south blind
    + [("Zone_Ventilation_Air_Change_Rate_ZONA1", 0.0, 6.0)]
)
TIME_FEATURES = ["hour_sin", "hour_cos", "day_sin", "day_cos", "weekend"]
OBSERVATION_NAMES = [name for name, _, _ in OBSERVED] + TIME_FEATURES

# reward: -(electricity, kWh) - W_COMFORT x (person-hours of PPD above 10 %)
HEATING_COP = 4.6
COOLING_EER = 5.4
PPD_FREE = 10.0                 # %
W_COMFORT = 1.0
REWARD_SCALE = 100.0


def season_of(t):
    """'winter' or 'summer' for a simulation time t (s from 1 Jan 00:00)."""
    day = (t % (365 * DAY)) / DAY
    return "summer" if 105 <= day < 287 else "winter"


def time_features(t):
    """Hour of the day and day of the year as sin/cos, and a weekend flag, for a simulation time t (s)."""
    hour = (t % DAY) / 3600.0
    day = (t % (365 * DAY)) / DAY
    weekday = (YEAR_START_WEEKDAY + int(day)) % 7
    return [np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24),
            np.sin(2 * np.pi * day / 365), np.cos(2 * np.pi * day / 365),
            1.0 if weekday >= 5 else 0.0]


def observation(values, t):
    """The agent's observation from the FMU outputs `values` ({name: value}) at simulation time t."""
    obs = [(values[name] - offset) / scale for name, offset, scale in OBSERVED]
    return np.asarray(obs + time_features(t), dtype=np.float32)


def fmu_inputs(season, agent_action):
    """The 5 FMU inputs from the agent's action (each in [-1, 1]); the other season's quantities get RULE."""
    inputs = {name: RULE for name in FMU_INPUTS}
    for name, a in zip(SEASONS[season]["actions"], np.clip(agent_action, -1.0, 1.0)):
        low, high = ACTION_RANGE[name]
        inputs[name] = float(low + (a + 1.0) / 2.0 * (high - low))
    return inputs


def energy_kwh(values):
    """Equivalent electricity of one step, kWh (meters are J per step)."""
    return (values["DistrictHeating_HVAC"] / HEATING_COP + values["DistrictCooling_Facility"] / COOLING_EER
            + values["InteriorLights_Electricity"]) / 3.6e6


def discomfort_ph(values):
    """Person-hours of PPD above PPD_FREE in one step, weighted by how far above."""
    return sum(values[f"Zone_People_Occupant_Count_{z}"]
               * max(0.0, values[f"Zone_Thermal_Comfort_Fanger_Model_PPD_{z}"] - PPD_FREE) / 100.0
               for z in ZONES) * STEP / 3600.0


def reward(values, w_comfort=W_COMFORT):
    return -(energy_kwh(values) + w_comfort * discomfort_ph(values)) * REWARD_SCALE


class SeasonEnv(gymnasium.Env):
    """One season on its own copy of the FMU. episode_days=None: the whole segments (evaluation);
    episode_days=N: random N-day windows (training)."""

    def __init__(self, params, fmi_gym, fmu_source, season, first_segment=0, w_comfort=W_COMFORT,
                 episode_days=None, seed=None):
        self.season = season
        self.w_comfort = w_comfort
        self.segments = SEASONS[season]["segments"]
        self.episode = first_segment
        self.episode_days = episode_days
        self.rng = np.random.default_rng(seed)
        self.home = os.getcwd()             # the FMU changes the working folder
        self.workdir = tempfile.mkdtemp(prefix=f"rl_{season}_")
        shutil.copy(fmu_source, self.workdir)
        p = dict(params)
        p["fmu_path"] = os.path.join(self.workdir, os.path.basename(fmu_source))
        p["action_names"] = list(FMU_INPUTS)
        p["action_min"] = np.full(len(FMU_INPUTS), RULE)
        p["action_max"] = np.array([ACTION_RANGE[n][1] for n in FMU_INPUTS])
        p["observation_min"] = np.full(len(p["observation_names"]), -1e12)
        p["observation_max"] = np.full(len(p["observation_names"]), 1e12)
        p["reward_names"] = []
        p["fmu_warmup_time"] = None       # fmi_gym's warm-up would force every input to 0
        p["store_data"] = False
        p["reset_on_init"] = False
        self.names = list(p["observation_names"])
        os.chdir(self.workdir)
        try:
            self.env = fmi_gym(p)
        finally:
            os.chdir(self.home)
        n = len(SEASONS[season]["actions"])
        self.action_space = gymnasium.spaces.Box(-1.0, 1.0, shape=(n,), dtype=np.float32)
        self.observation_space = gymnasium.spaces.Box(-np.inf, np.inf, shape=(len(OBSERVATION_NAMES),),
                                                      dtype=np.float32)
        self.last_values = None

    def _values(self, state):
        return dict(zip(self.names, np.asarray(state, dtype=float)))

    def _next_window(self):
        if self.episode_days is None:
            start, end = self.segments[self.episode % len(self.segments)]
        else:
            lengths = np.array([e - s - self.episode_days + 1 for s, e in self.segments], dtype=float)
            k = self.rng.choice(len(self.segments), p=lengths / lengths.sum())
            start = int(self.segments[k][0] + self.rng.integers(0, lengths[k]))
            end = start + self.episode_days
        self.episode += 1
        return start, end

    def reset(self, *, seed=None, options=None):
        start, end = self._next_window()
        self.env.parameter["fmu_start_time"] = start * DAY
        self.env.parameter["fmu_final_time"] = end * DAY
        self.env.episode_duration = (end - start) * DAY     # fmi_gym computes it once in __init__
        os.chdir(self.workdir)
        try:
            state = self.env.reset()
        finally:
            os.chdir(self.home)
        self.last_values = self._values(state)
        fmu = self.env.fmu
        self._input_refs = [fmu.get_variable_valueref(n) for n in FMU_INPUTS]
        self._output_refs = [fmu.get_variable_valueref(n) for n in self.names]
        return observation(self.last_values, self.env.fmu_time), {"segment": (start, end)}

    def advance(self, inputs):
        """One FMU step, straight on pyfmi (fmi_gym.step() is ~8x slower): returns (outputs, done)."""
        env, fmu = self.env, self.env.fmu
        fmu.set_real(self._input_refs, [inputs[n] for n in FMU_INPUTS])
        fmu.do_step(current_t=env.fmu_time, step_size=STEP)
        env.fmu_time = fmu.time
        values = dict(zip(self.names, fmu.get_real(self._output_refs)))
        done = env.fmu_time >= env.action_start_time + env.episode_duration
        self.last_values = values
        return values, done

    def step(self, action):
        """One decision: DECISION_STEPS FMU steps, reward = their mean."""
        inputs = fmu_inputs(self.season, action)
        r = e = d = 0.0
        for _ in range(DECISION_STEPS):
            values, done = self.advance(inputs)
            r += reward(values, self.w_comfort) / DECISION_STEPS
            e += energy_kwh(values)
            d += discomfort_ph(values)
            if done:
                break
        info = {"energy_kwh": e, "discomfort_ph": d, "time": self.env.fmu_time, "inputs": inputs}
        return observation(values, self.env.fmu_time), float(r), bool(done), False, info

    def close(self):
        try:
            self.env.close()
        finally:
            os.chdir(self.home)
            time.sleep(1)
            shutil.rmtree(self.workdir, ignore_errors=True)
