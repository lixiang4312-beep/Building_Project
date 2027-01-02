# Building_Operation_RL

Operation phase: Res-Flat2 controlled by two RL agents (one per season), compared with the model's own rules
(run C3: legal heating/cooling seasons 15 Oct - 15 Apr, CO2 ventilation in tiers 800-1100 / 1100-1200 / >= 1200 ppm).
Every notebook is saved with its outputs and the data it reads are in the `outputs/` folders.

| File | Content |
|---|---|
| `model/Res-Flat2_IDF_9.6_EMSv2_C3_RL.idf` | The model to upload: the rules of C3 on the final design plus 5 FMU inputs (`RL_HeatSP`, `RL_CoolSP`, `RL_BlindE`, `RL_BlindS`, `RL_NatVent`) and 38 outputs. An input < 0 (or the EnergyPlus warm-up) leaves the quantity to the rule. |
| `model/Res-Flat2_IDF_9.6_EMSv1_final_co2v3_RL.idf` | The same on the previous design (lighting 3 W/m²): the model of the Control room results below, until those are run again. |
| `model/Res-Flat2_IDF_9.6_EMSv2_{B,C,C2,C3}.idf` | The four rule sets to compare, on the final design of the third joint study (lighting 1 W/m²): B original seasons, C legal seasons, C2 and C3 legal seasons with other CO2 tiers. Meter outputs already fixed. |
| `model/make_rl_idf.py` | How the RL inputs were added to the C3 model (`python make_rl_idf.py in.idf out.idf`). |
| `model/fix_meter_outputs.py` | Applied last (see below): the meter outputs report once per zone time step. |
| `field_reference/` | What "Export FMU" produced from `model/Res-Flat2_IDF_9.6_EMSv2_C3_RL.idf` (final design, 1 Jan 2027): `parameters.py`, `export_info.json`, `points.yaml` and the two FMUs (meter outputs already fixed in the idf). The FMUs of the previous design (EMSv1) are in the history, commit 7096957. |
| `ai/rl_env.py` | Season environments: segments, observation, action -> FMU inputs (-1 for what the season does not control), reward. `controller.py` imports it too. |
| `ai/RL_training.ipynb` | Training (SAC, parallel FMU copies, w = 1, 2, 4) and evaluation RL vs rules over the whole year, from the platform's `AgentTraining.ipynb`. Data: `ai/outputs/`, agents: `ai/models/`. |
| `ai/RL_training_ppo.ipynb` | The same training with PPO (w = 2), to compare the two algorithms. Run it after `RL_training.ipynb`, whose saved runs it reads. |
| `ai/controller.py` | The controller service: hourly decisions of the chosen agents (real weather years, w = 2, without forecast: `models/*_agent_years_w2.zip`), season from `rl_env.season_of`. |
| `ai/forecasting.ipynb` | Platform template: ZONA1 air temperature one hour ahead (baseline run), persistence vs Ridge vs gradient boosting; section 7 trains the weather forecast of the agents (`models/forecast_weather.joblib`). |
| `ai/RL_training_forecast.ipynb` | The SAC training again (w = 2) with the forecast mean outdoor temperature and sun of the next 3 h in the observation, compared with the rules and the agents without forecast. |
| `ai/RL_training_years.ipynb` | The SAC training again (w = 2) on real weather years (2018-2023), tested on years not used in the training (2024, 2025) against the rules and the agents trained on the typical year. |
| `ai/RL_training_years_forecast.ipynb` | The same with the weather forecast in the observation; the forecast model is trained on the same years. Needs the results of `RL_training_years.ipynb`. |
| `ai/RL_training_seeds.ipynb` | The real-year training repeated with two more random seeds: learning curves with their mean and the rules as baseline, spread of the results. Needs the results of `RL_training_years.ipynb`. |
| `ai/RL_training_years_forecast_seeds.ipynb` | The same two seeds for the agents with the weather forecast: three seeds with the forecast against three without. Needs the results of the three notebooks above. |
| `devices/gateway.py` | The building's devices on MQTT: 38 sensors, 5 RL inputs, sync handshake. |
| `iot/subscriber.py` | Stores sensors and commands in InfluxDB (`base_building`, `controlled_building`). |
| `iot/RL_comparison.ipynb` | Comparison of the two Control room runs: year and season indicators, months, CO2 bands, one winter and one summer week. Data: `iot/outputs/run_{base,ctrl,cmd}.csv.gz` (the two InfluxDB databases). |
| `iot/rules_comparison.ipynb` | Choice of the baseline rules: whole-year runs of B, C, C2 and C3 (seasons, CO2 rule). Data: `iot/outputs/rules/*.csv.gz`. The Annual run starts the year on a Sunday, the FMU on a Tuesday (the calendar of the idf): the rules run on the FMU (`ai/outputs/eval_rules.csv.gz`), the baseline of the RL study, give slightly different numbers. |
| `iot/load_runs.py` | Writes the saved runs (`iot/outputs/run_*.csv.gz`) back into InfluxDB, for Grafana on a platform without the runs. |
| `iot/energy_signature.ipynb` | Platform template: daily space heating against outdoor temperature, linear and change-point fits; weekly heating power against the indoor-outdoor difference and the sun; rules vs RL. |
| `openhab/conf/` | openHAB panel of the building (things, items, sitemap `simbuilding`): temperature, PPD, CO2 and people of the 4 zones, energy, blinds and RL commands, rules and RL side by side, live from MQTT. |
| `grafana/Res-Flat2_rules_vs_RL.json` | The Grafana dashboard of the two runs (6 panels: ZONA1 and outdoor temperature, daily heating and cooling, PPD, CO2, RL setpoints, RL blinds and ventilation), exported for import on another platform. |

| | Winter agent | Summer agent |
|---|---|---|
| Period | 15 Oct - 15 Apr (1 Jan - 15 Apr and 15 Oct - 31 Dec) | 16 Apr - 14 Oct |
| Actions | heating setpoint 16-22 °C, east blinds, south blinds | cooling setpoint 24-28 °C, east blinds, south blinds, natural ventilation 0-1 |

## Results

Training (`RL_training.ipynb`, SAC, whole-year evaluation, same weather as the training), final design:

| | Rules C3 | RL w=1 | RL w=2 (chosen) | RL w=4 |
|---|---|---|---|---|
| Space heating kWh | 569 | 240 | 247 | 290 |
| Cooling kWh | 313 | 378 | 470 | 674 |
| Lighting kWh | 35 | 34 | 35 | 35 |
| Equivalent electricity kWh (heating / 4.6 + cooling / 5.4 + lighting) | 217 | 156 | 176 (-19 %) | 223 |
| PPD excess, person-h | 286 | 80 | 50 (-82 %) | 41 |
| PPD > 20 %, % of person-h | 4.4 | 0.3 | 0.1 | 0.3 |

The agents decide once per hour (inputs held for 6 FMU steps of 10 min). Training episodes are random 28-day
windows of the season; the evaluation runs the whole year. Reward per 10-min step (the agent gets the mean over its
hour): -(heating HVAC / 4.6 + cooling / 5.4 + lighting, kWh) - `W_COMFORT` x (person-hours of PPD above 10 %).
The objective below is the same sum over the year, electricity + 2 x PPD excess (lower is better).

Training on real weather years (2018-2023, w = 2), tested on two years the agents have not seen. Agents of
`RL_training_years.ipynb` and `RL_training_seeds.ipynb`, mean ± standard deviation of three random seeds:

| | 2024: rules | RL | 2025: rules | RL |
|---|---|---|---|---|
| Space heating kWh | 899 | 478 ± 13 | 901 | 499 ± 15 |
| Cooling kWh | 188 | 227 ± 31 | 242 | 345 ± 39 |
| Equivalent electricity kWh | 265 | 179 ± 2 (-33 %) | 276 | 206 ± 7 (-25 %) |
| PPD excess, person-h | 451 | 84 ± 5 (-81 %) | 354 | 92 ± 15 (-74 %) |
| PPD > 20 %, % of person-h | 12.2 | 1.2 | 8.4 | 1.9 |
| Objective | 1167 | 346 ± 9 | 984 | 389 ± 29 |

With the weather forecast in the observation (`RL_training_years_forecast.ipynb`, `RL_training_years_forecast_seeds.ipynb`,
three seeds) the objective is 339 ± 36 in 2024 and 367 ± 22 in 2025: better with two seeds, worse with one, so there is
no proven gain. The Control room uses the agents without the forecast.

Other agents, objective with one training each:

| | Typical year | 2024 | 2025 |
|---|---|---|---|
| Rules C3 | 789 | 1167 | 984 |
| SAC trained on the typical year | 276 | 369 | 383 |
| PPO trained on the typical year (`RL_training_ppo.ipynb`) | 460 | | |
| SAC typical year + weather forecast (`RL_training_forecast.ipynb`) | 311 | | |

### Control room, previous design

These results are still on the previous design (lighting 3 W/m²) and its agents; they are to be run again.
Whole year in the Control room (`RL_comparison.ipynb`), same weather, rules vs the chosen agents (w = 2):

| | Rules C3 | RL |
|---|---|---|
| Space heating kWh | 530.2 | 235.8 |
| Cooling kWh | 344.0 | 579.7 |
| Lighting kWh | 99.5 | 96.8 |
| Equivalent electricity kWh (heating / 4.6 + cooling / 5.4 + lighting) | 278.5 | 255.4 (-8.3 %) |
| PPD excess, person-h | 274.6 | 44.4 (-84 %) |
| PPD > 20 %, % of person-h | 3.99 | 0.19 |
| CO2 > 1200 ppm | 0 | 0 |

Energy signature (`energy_signature.ipynb`, heating season): RL needs heating below 11.1 °C outdoors instead of
12.8 °C and 0.51 instead of 0.79 kWh/day per degree below it. Forecasting (`forecasting.ipynb`): gradient boosting
predicts ZONA1 one hour ahead with MAE 0.111 °C against 0.158 °C for persistence on 73 test days.

## Meter outputs: fixed on 20 Dec 2026

The platform reads every meter through an EMS sensor and an `EnergyManagementSystem:OutputVariable` with
`Summed, SystemTimestep`. When EnergyPlus splits a 10-min zone step into shorter HVAC steps, the meter value of
the whole zone step is added at every HVAC step, i.e. counted several times. Same rules, one year:

| kWh | EnergyPlus meters | FMU before the fix | FMU after the fix |
|---|---|---|---|
| Heating HVAC | 530.2 | 556.2 | 530.2 |
| Cooling | 344.0 | 409.0 | 344.0 |
| Lights | 99.5 | 131.6 | 99.5 |
| Hot water | 857.4 | 1246.6 | 857.4 |

(previous design, lighting 3 W/m²)

`fix_meter_outputs.py` sets those output variables to `ZoneTimestep`. The idf in `model/` and the FMUs in
`field_reference/` are fixed (the FMUs by replacing the idf inside them), and all the results use them.
The design phase is not affected: bdopt reads the EnergyPlus meters directly.

**The FMU inputs must always be sent.** An input the master never sets is 0 for EnergyPlus, not its start value
-1: blinds forced open and natural ventilation off. This holds for the baseline FMU too (it keeps the 5 inputs):
the gateway must send -1 to all 5 inputs in the baseline run.

## Training with the weather forecast

1. Copy into the session's `Workspace/`: `ai/rl_env.py`, `ai/forecasting.ipynb`, `ai/RL_training_forecast.ipynb`,
   `iot/outputs/run_base.csv.gz` and `ai/outputs/eval_rules.csv.gz`, `ai/outputs/eval_rl_w2.csv.gz` (same folders).
   `Field/` as for the first training.
2. Run `ai/forecasting.ipynb` (reads the saved baseline run): it writes `ai/models/forecast_weather.joblib`.
3. Run `ai/RL_training_forecast.ipynb` in order: 2 agents of ~18 min, then the whole-year evaluation. It writes
   `ai/models/{winter,summer}_agent_fc_w2.zip`, `ai/models/logs/*_fc_w2_monitor.monitor.csv` and
   `ai/outputs/eval_rl_fc_w2.csv.gz`.

## Training on real weather years

The design phase uses the typical year (`Torino_IT-hour.epw`), the operation phase should use actual weather.

1. Platform, **Weather > Create & edit weather**: place Torino, source Open-Meteo, years 2018 to 2025. Download the 8
   files from the weather library into the session's `Workspace/ai/weather/` (file names with the year, as the platform
   gives them). Do not make them the session weather: `Field/` keeps the FMU with the typical year.
2. Copy `ai/rl_env.py` and `ai/RL_training_years.ipynb` into `Workspace/ai/`, `ai/models/{winter,summer}_agent_w2.zip`
   into `Workspace/ai/models/`. `Field/` as for the first training.
3. Run the notebook in order. It puts each year into a copy of the FMU, trains 2 agents (every episode takes a random
   training year) and runs the rules, the old and the new agents over each test year. It writes
   `ai/models/{winter,summer}_agent_years_w2.zip`, `ai/models/logs/*_years_w2_monitor.monitor.csv` and
   `ai/outputs/eval_{2024,2025}_*.csv.gz`.
4. With the forecast: run `ai/RL_training_years_forecast.ipynb` afterwards, in the same folder. It trains the forecast
   model (`ai/models/forecast_weather_years.joblib`) and 2 agents (`*_agent_years_fc_w2.zip`), and compares them with
   the saved runs of step 3 (`ai/outputs/eval_{2024,2025}_rl_years_fc_w2.csv.gz`).
5. Several seeds: run `ai/RL_training_seeds.ipynb` in the same folder. It trains 4 more agents (seeds 101 and 201) and
   writes `ai/models/*_agent_years_w2_s{101,201}.zip`, their logs in `ai/models/logs/` and
   `ai/outputs/eval_{2024,2025}_rl_years_w2_s{101,201}.csv.gz`.
6. Several seeds with the forecast: run `ai/RL_training_years_forecast_seeds.ipynb` last, in the same folder. It trains
   4 agents (`*_agent_years_fc_w2_s{101,201}.zip`) and writes
   `ai/outputs/eval_{2024,2025}_rl_years_fc_w2_s{101,201}.csv.gz`.

## Running it on another computer

1. **New session** on the platform, upload `model/Res-Flat2_IDF_9.6_EMSv2_C3_RL.idf` and the weather file
   `Torino_IT-hour.epw`. Do **not** apply an instrument kit (e.g. "Comfort control"): the model already has its sensors
   and inputs.
2. Copy the 5 files of `field_reference/` into the platform's `Field/` folder: they are the fixed FMUs and their
   `parameters.py`. ("Export FMU" on this idf gives the same files: it keeps the `ZoneTimestep` of the meter
   outputs. Period: day 0 to 365, no warm-up, 6 steps per hour.) The roles of that export were:
   * the 38 outputs: role *observation*;
   * the 5 inputs: role *action*, ranges `RL_HeatSP` 12-22, `RL_CoolSP` 24-30, `RL_BlindE` / `RL_BlindS` / `RL_NatVent` 0-1.

   Then compare the new `Field/parameters.py` with `field_reference/parameters.py` (`action_names`, `action_min`,
   `action_max`, the 38 `observation_names`).
3. Copy `ai/rl_env.py` and `ai/RL_training.ipynb` into the session's `Workspace/ai/`.
4. Open `ai/RL_training.ipynb` in the platform's Jupyter, run the cells in order. Settings in the second cell:
   `N_ENVS` (parallel FMU copies, ~0.7 GB of memory each), `TRAIN_DECISIONS` (300 000 hourly decisions per season),
   `WEIGHTS` and `ALGO`. The training loop trains 2 seasons x 3 weights (SAC: ~18 min per agent on the second
   computer). Each agent prints its time; the models go to `Workspace/ai/models/`.
   Then run the evaluation and look at the table and the plot to choose the weight.

### All the trainings in one go

Order: `RL_training`, `RL_training_ppo`, `RL_training_forecast`, `RL_training_years`, `RL_training_years_forecast`,
`RL_training_seeds`, `RL_training_years_forecast_seeds` (each reads results of the ones before). 22 agents, about
6.5 hours plus the evaluations.

1. Copy the whole `ai/` folder into the session's `Workspace/ai/`, and the 8 weather files of 2018-2025 into
   `Workspace/ai/weather/` (see "Training on real weather years").
2. Close these notebooks in Jupyter, then run in a terminal:

   ```bash
   docker exec -d -w /home/jovyan/notebooks/ai controller bash -c 'for n in RL_training RL_training_ppo RL_training_forecast RL_training_years RL_training_years_forecast RL_training_seeds RL_training_years_forecast_seeds; do jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 $n.ipynb || break; done > training.log 2>&1'
   ```

   The notebooks are saved with their outputs. An error stops the sequence: see `Workspace/ai/training.log`.
3. Copy the notebooks, `models/` and `outputs/` back into `ai/` (not `weather/` and `training.log`).

All the notebooks after `RL_training` use w = 2: if another weight is chosen there, change `W` in them and run them again.

Speed on the first computer (Apple M4, x86 containers emulated): 5 ms per FMU step when stepping the FMU directly
(`SeasonEnv.advance`), 44 ms through `fmi_gym.step()`.

## Running the building in the Control room

MQTT topics (`<run>` = `baseline` | `controlled`):

| Topic | Payload | From |
|---|---|---|
| `resflat2/<run>/sensor/<FMU output>` | `{"value", "ts"}` every step | gateway |
| `resflat2/<run>/tick` | `{"step", "time", "ts"}` after the sensors of each step | gateway |
| `resflat2/controlled/command/<RL input>` | `{"value"}`, -1 = the rule | controller (on the hour) |
| `resflat2/controlled/ack` | `{"step"}` | controller (every tick) |

InfluxDB (databases `base_building` and `controlled_building`): `sensor,point=<FMU output> value=...` and
`command,point=<RL input> value=...` at the simulated time, values in FMU units (meters in J per 10-min step).
Example query: `SELECT mean(value) FROM sensor WHERE point='Zone_Mean_Air_Temperature_ZONA1' GROUP BY time(1h)`.

The runs use the real weather of 2025, a test year of the agents.

1. `Field/` must hold the fixed FMUs (`field_reference/`), `Field/parameters.py` the whole year (start 0, final 365 days).
   **BMS > Control room > Weather**: press *Use* on the 2025 file of the library (the one of the trainings); the platform
   puts it into the FMUs of `Field/`. Before training again, put `Torino_IT-hour.epw` back in the same way. For another
   year change `YEAR` in `devices/gateway.py` (time stamps) and in `iot/RL_comparison.ipynb`.
2. Copy into the session's `Workspace/`: `devices/gateway.py`, `iot/subscriber.py`, `ai/controller.py`, `ai/rl_env.py`,
   and the chosen agents `ai/models/winter_agent_years_w2.zip`, `ai/models/summer_agent_years_w2.zip`.
3. **BMS > Control room > Services**: Start `iot/subscriber.py` (state running, log "Connected, storing ...").
4. **Baseline run**: Building > Run *baseline*, Mode *fast*, Start. The gateway sends -1 to the 5 inputs (the rules).
   Wait for "finished". The subscriber's log prints the simulated date once a week.
5. Services: Start `ai/controller.py` (log "Connected, waiting for the controlled run.").
6. **Controlled run**: Building > Run *controlled*, Mode *sync*, Start. The controller's log prints the season and
   the 5 inputs once a week. Wait for "finished", then Stop the controller and the subscriber.
7. The data of the two runs are in `base_building` and `controlled_building` (Grafana data sources of the same name).
   Copy `iot/RL_comparison.ipynb` into the session's `Workspace/iot/` and run it: energy, comfort (PPD) and CO2 of
   both runs. Its results should agree with the training's evaluation of 2025 (equivalent electricity about 276 / 214 kWh,
   PPD excess 354 / 87 person-h).

Tested on 2-day runs (days 105-107): every sensor value of both runs stored (289 steps x 38), 49 decisions x 5
commands; from the second hour on the commands match the offline evaluation within ~0.1 (previous design).
Other `.py` files in `Workspace/ai` (e.g. `rl_env.py`) also appear as services: do not start them.

## openHAB panel

1. Copy the three files of `openhab/conf/` into the platform's `openhab/conf/` (same subfolders: `things/`, `items/`,
   `sitemaps/`). openHAB loads them by itself. Keep the name `simbuilding`: the platform saves these files with the
   session.
2. Open <http://localhost:8080/basicui/app?sitemap=simbuilding> and start a run in the Control room, mode *scaled* to
   follow it by eye. The panel shows the last value received, so it stays empty until the building publishes.

The panel reads the topics of the gateway (`resflat2/<run>/sensor/...`, `resflat2/<run>/tick`) and the commands of the
controller; it sends nothing. Meters arrive in J per 10-minute step and are shown in kWh.

## Grafana dashboard

Grafana (<http://localhost:3000>, or BMS > Dashboards in the platform) already has the data sources `InfluxDB Base`
(`base_building`) and `InfluxDB Controlled` (`controlled_building`). Sign in with the Grafana user and password of
`.env`.

1. Dashboards > New > New dashboard > Add visualization, data source `InfluxDB Base`.
2. Time range (top right): from `2025-01-01 00:00:00` to `2026-01-01 00:00:00`, the simulated year of the runs
   (time stamps carry the year the runs were made).
3. In the query, switch to the raw editor (pencil icon) and paste one query of the table below.
4. Add a second query (B) with the data source `InfluxDB Controlled` and the same text, so both runs are on one
   panel; set the legend of A and B to `Rules` and `RL` (Query options > Alias, or Overrides).
5. Save the panel, add the next one, save the dashboard (e.g. "Res-Flat2: rules vs RL").

| Panel | Query (InfluxQL) | Unit |
|---|---|---|
| ZONA1 air temperature | `SELECT mean("value") FROM "sensor" WHERE "point" = 'Zone_Mean_Air_Temperature_ZONA1' AND $timeFilter GROUP BY time($__interval) fill(none)` | °C |
| Daily space heating | `SELECT sum("value") / 3600000 FROM "sensor" WHERE "point" = 'DistrictHeating_HVAC' AND $timeFilter GROUP BY time(1d) fill(0)` | kWh (bars) |
| Daily cooling | as above with `'DistrictCooling_Facility'` | kWh (bars) |
| PPD of ZONA1 | `SELECT mean("value") FROM "sensor" WHERE "point" = 'Zone_Thermal_Comfort_Fanger_Model_PPD_ZONA1' AND $timeFilter GROUP BY time($__interval) fill(none)` | % |
| CO2 of ZONA1 | as above with `'Zone_Air_CO2_Concentration_ZONA1'` | ppm |
| RL commands (Controlled only) | `SELECT mean("value") FROM "command" WHERE $timeFilter GROUP BY time($__interval), "point" fill(none)` | (setpoints °C, blinds and vent 0-1, -1 = rule) |
| Outdoor temperature | `SELECT mean("value") FROM "sensor" WHERE "point" = 'Site_Outdoor_Air_Drybulb_Temperature' AND $timeFilter GROUP BY time($__interval) fill(none)` | °C |

The dashboard built this way is in `grafana/Res-Flat2_rules_vs_RL.json`: Dashboards > New > Import, upload the file and
choose `InfluxDB Base` and `InfluxDB Controlled` for the two data sources it asks for (time zone UTC, the year 2025).

On a platform without the two runs, load them first: copy `iot/load_runs.py` and `iot/outputs/` into the session's
`Workspace/iot/`, then BMS > Control room > Services: Start `iot/load_runs.py` (about half a minute, state finished). A
database that already has data is left as it is.

Meters are stored in J per 10-minute step, hence `/ 3600000` for kWh. Dashboard > Export > Save to file gives a JSON
that can be kept in the repository.

