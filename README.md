# Building_Project

Code of the building design optimisation project (Res-Flat2 model, Turin weather), written for the
*Intelligent Building Optimization* platform and its bdopt Jupyter.

## Building_Design_Optimization/sensitive_analysis

One-at-a-time sensitivity analysis, one notebook per design parameter:

| Notebook | Parameter |
|---|---|
| 01 | External wall insulation thickness |
| 02 | Roof insulation thickness |
| 03 | Glazing type (stair windows vs flat windows) |
| 04 | Window-to-wall ratio of the flat walls |
| 05 / 06 | Exterior shading: outdoor temperature / horizontal solar setpoint |
| 07 / 08 / 09 | Natural ventilation: air changes / minimum indoor temperature / delta temperature |
| 10 | Infiltration air changes |

Helpers: `oat_results.py` (save / read results, energy in kWh), `window_to_wall.py` (window-to-wall ratio as a
design variable, with walls that can be left out), `explore.py` (surrogate exploration tools from the platform's
tutorials).

Not in the repository: the model (`Res-Flat2_IDF_9.6.idf`), the weather file (`Torino_IT-hour.epw`) and the
`outputs/` folder. Put the model and the weather file next to the notebooks to run them.
