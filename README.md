# Building_Project

Design optimisation of the Res-Flat2 model (Turin weather), written for the *Intelligent Building Optimization*
platform and its bdopt Jupyter. Ten design parameters of the flats, two objectives: the electricity use
(lighting + heating / 4.6 + cooling / 5.4, kWh) and thermal discomfort (share of occupied hours with PPD > 20 %,
at most 20 %).

**The result is `Building_Design_Optimization/joint_sampling/Final_study.ipynb`**: training data, accuracy of the
surrogate, Pareto front and final design, sensitivity, the check of the final design and the comparison with the
original model.

## Building_Operation_RL

Operation phase: two RL agents (winter, summer) control the heating / cooling setpoints, the east and south blinds
and the natural ventilation, compared with the model's own rules. They were trained on the FMU of the model
(`ai/RL_training.ipynb`), then run in the platform's Control room through MQTT (`devices/gateway.py`,
`ai/controller.py`, `iot/subscriber.py` into InfluxDB) for a whole year against the rules
(`iot/RL_comparison.ipynb`, still on the previous design). On two real weather years not used in the training, 2024
and 2025, the agents use 33 % and 25 % less equivalent electricity than the rules and cut the PPD excess by 81 % and
74 % (mean of three seeds). `iot/energy_signature.ipynb` and `ai/forecasting.ipynb` are the platform's analysis
templates applied to the two runs. See `Building_Operation_RL/README.md` for the files, the results and how to run
everything again.

## Building_Design_Optimization/sensitive_analysis

One-at-a-time sensitivity analysis, one notebook per design parameter; each ends with its conclusion and the range
used in the joint study:

| Notebook | Parameter |
|---|---|
| 01 | External wall insulation thickness |
| 02 | Roof insulation thickness |
| 03 | Glazing type (stair windows vs flat windows) |
| 04 | Window-to-wall ratio of the flat walls |
| 05 / 06 | Exterior shading: outdoor temperature / horizontal solar setpoint |
| 07 / 08 / 09 | Natural ventilation: air changes / minimum indoor temperature / delta temperature |
| 10 | Infiltration air changes |
| 11 | Lighting power per floor area |

Helpers: `comfort.py` (PPD and PMV shares of the occupied hours), `oat_results.py` (save / read results, energy in
kWh), `window_to_wall.py` (window-to-wall ratio as a design variable), `explore.py` (surrogate exploration tools
from the platform's tutorials).

## Building_Design_Optimization/joint_sampling

The joint study with a surrogate model: `Final_study.ipynb` is the result, the numbered notebooks are how the study got
there (what each did is in the folder's `README.md`). `rolling.py` holds the rolling steps (Sobol, rolling LHS,
rolling search, rolling front search) and their stopping limits.

## Results and inputs

Every notebook is saved with its outputs, and the `outputs/` folders hold the results they read and write (CSV and
PNG): the study can be read without running anything.

Not in the repository: the model (`Res-Flat2_IDF_9.6.idf`) and the weather file (`Torino_IT-hour.epw`). Every
notebook loads them, so put them in `sensitive_analysis/` to run a notebook again: it then reads the saved results and
simulates only what is missing.
