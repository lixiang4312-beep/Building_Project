"""Season environments for the RL control of Res-Flat2, shared by RL_training.ipynb and controller.py.

winter (15 Oct - 15 Apr): heating setpoint, east and south blinds
summer (16 Apr - 14 Oct): cooling setpoint, east and south blinds, natural ventilation
Inputs a season does not control are sent -1: the rule of the idf decides.
"""
import os
import shutil
import tempfile
import time
import zipfile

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

# Weather forecast (optional): mean outdoor temperature and sun of the next FORECAST_HOURS hours,
# predicted from the hourly weather of the last day (model trained in forecasting.ipynb)
FORECAST_HOURS = 3
FORECAST_FILE = "forecast_weather.joblib"
WEATHER = {"T_out": ("Site_Outdoor_Air_Drybulb_Temperature", 10.0, 10.0),
           "solar": ("Site_Direct_Solar_Radiation_Rate_per_Area", 0.0, 500.0)}   # (FMU output, offset, scale)
WEATHER_LAGS = [0, 1, 2, 3, 6, 12, 21, 22, 23, 24]       # hours back; 21-24: the same hours yesterday
FORECAST_NAMES = [f"{k}_next{FORECAST_HOURS}h" for k in WEATHER]
OBSERVATION_NAMES_FORECAST = OBSERVATION_NAMES + FORECAST_NAMES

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


def observation(values, t, forecast=None):
    """The agent's observation from the FMU outputs `values` ({name: value}) at simulation time t,
    plus the weather forecast ({"T_out", "solar"}) if given."""
    obs = [(values[name] - offset) / scale for name, offset, scale in OBSERVED] + time_features(t)
    if forecast is not None:
        obs += [(forecast[k] - offset) / scale for k, (_, offset, scale) in WEATHER.items()]
    return np.asarray(obs, dtype=np.float32)


def weather_features(history, t):
    """Features of the weather forecast at time t (s): history = hourly means [{"T_out", "solar"}, ...],
    the last one ending at t. Missing hours (start of a run) take the oldest one."""
    row = [history[max(len(history) - 1 - lag, 0)][k] for k in WEATHER for lag in WEATHER_LAGS]
    return row + time_features(t)[:4]


WEATHER_FEATURE_NAMES = [f"{k}_lag{lag}" for k in WEATHER for lag in WEATHER_LAGS] + TIME_FEATURES[:4]


class WeatherForecast:
    """Keeps the hourly weather of the last day and predicts the next FORECAST_HOURS hours."""

    def __init__(self, path):
        import joblib
        self.models = joblib.load(path)              # {"T_out": model, "solar": model}
        self.history = []

    def reset(self):
        self.history = []

    def push(self, hour_values):
        """One hour of FMU outputs (list of {name: value}): stores its mean weather."""
        self.history.append({k: float(np.mean([v[name] for v in hour_values])) for k, (name, _, _) in WEATHER.items()})
        del self.history[:-(max(WEATHER_LAGS) + 1)]

    def predict(self, t):
        x = np.asarray([weather_features(self.history, t)])
        return {k: float(m.predict(x)[0]) for k, m in self.models.items()}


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


def fmu_with_weather(fmu_source, epw, dest):
    """Copy of the FMU `fmu_source` with the weather file `epw` inside (the platform's weather swap)."""
    with zipfile.ZipFile(fmu_source) as src, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
        for item in src.infolist():
            if item.filename != "resources/weather.epw":
                out.writestr(item, src.read(item.filename))
        out.write(epw, "resources/weather.epw")
    return dest


class SeasonEnv(gymnasium.Env):
    """One season on its own copy of the FMU. episode_days=None: the whole segments (evaluation);
    episode_days=N: random N-day windows (training). fmu_source: one FMU, or a list of FMUs
    (e.g. one per weather year), of which every episode takes one at random."""

    def __init__(self, params, fmi_gym, fmu_source, season, first_segment=0, w_comfort=W_COMFORT,
                 episode_days=None, seed=None, forecast_path=None):
        self.season = season
        self.forecast = WeatherForecast(forecast_path) if forecast_path else None
        self.w_comfort = w_comfort
        self.segments = SEASONS[season]["segments"]
        self.episode = first_segment
        self.episode_days = episode_days
        self.rng = np.random.default_rng(seed)
        self.home = os.getcwd()             # the FMU changes the working folder
        self.workdir = tempfile.mkdtemp(prefix=f"rl_{season}_")
        sources = [fmu_source] if isinstance(fmu_source, str) else list(fmu_source)
        self.fmu_paths = [shutil.copy(f, self.workdir) for f in sources]
        p = dict(params)
        p["fmu_path"] = self.fmu_paths[0]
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
        n_obs = len(OBSERVATION_NAMES_FORECAST if self.forecast else OBSERVATION_NAMES)
        self.observation_space = gymnasium.spaces.Box(-np.inf, np.inf, shape=(n_obs,), dtype=np.float32)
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
        if len(self.fmu_paths) > 1:
            self.env.parameter["fmu_path"] = self.fmu_paths[self.rng.integers(len(self.fmu_paths))]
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
        if self.forecast:
            self.forecast.reset()
        return self.observe([self.last_values]), {"segment": (start, end)}

    def observe(self, hour_values):
        """The observation after one decision (hour_values: its FMU outputs, one dict per step)."""
        if self.forecast is None:
            return observation(hour_values[-1], self.env.fmu_time)
        self.forecast.push(hour_values)
        return observation(hour_values[-1], self.env.fmu_time, self.forecast.predict(self.env.fmu_time))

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
        hour = []
        for _ in range(DECISION_STEPS):
            values, done = self.advance(inputs)
            hour.append(values)
            r += reward(values, self.w_comfort) / DECISION_STEPS
            e += energy_kwh(values)
            d += discomfort_ph(values)
            if done:
                break
        info = {"energy_kwh": e, "discomfort_ph": d, "time": self.env.fmu_time, "inputs": inputs}
        return self.observe(hour), float(r), bool(done), False, info

    def close(self):
        try:
            self.env.close()
        finally:
            os.chdir(self.home)
            time.sleep(1)
            shutil.rmtree(self.workdir, ignore_errors=True)
