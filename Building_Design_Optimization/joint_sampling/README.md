# Joint sampling: design optimisation of Res-Flat2

**Read `Final_study.ipynb`**: the whole study in one notebook (training data, surrogate accuracy, Pareto front and
final design, sensitivity, the check of the final design, the comparison, interactive explorers). It reads the saved results in `outputs/` and simulates only what is
missing. The other notebooks are how the study got there.

| Notebook | What it did | Status |
|---|---|---|
| 01_Joint_sampling | First study: 7 parameters, Sobol + rolling LHS + rolling search | replaced by the second study |
| 02_Analysis | Surrogate, sensitivity and Pareto front of the first study | replaced |
| 03_Nat_vent_min_T_and_delta_T | Joint sensitivity of the natural-ventilation minimum indoor and delta temperature | led to the second study |
| 04_Blind_slat_angle | Sensitivity of the blind slat angle | led to the second study |
| 05_Joint_sampling_2 | Second study: 9 parameters, steps 1-3 of the training data | in Final_study |
| 06_Analysis_2 | Surrogate, sensitivity, front of the second study, first choice (the knee closest to the ideal point) | analysis redone in Final_study on all the data |
| 07_PMV_check | Key designs simulated again with PMV outputs | results used in Final_study |
| 08_Range_check | Is any parameter range holding the design back? (none) | conclusion in Final_study |
| 09_Front_refinement | Rolling front search: step 5 of the training data | in Final_study |
| 10_Hot_water_check | Is the hot water in the heating meter the same for every design? (yes: 857.4 kWh) | conclusion to carry into Final_study |
| 11_Joint_sampling_3 | Third study: the lighting power as tenth parameter, starting from the designs of the second study | in Final_study |
| Final_study | The study with ten parameters, the final design and its check | **the result** (to run again with the third study) |

`rolling.py` holds the rolling steps (Sobol, rolling LHS, rolling search, rolling front search) and their limits.
The model, the weather file and the helpers (`comfort.py`, `oat_results.py`, `window_to_wall.py`) are in
`../sensitive_analysis`, with the one-parameter-at-a-time sensitivity notebooks.
