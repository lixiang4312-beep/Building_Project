# Building_Operation_RL

Operation phase: Res-Flat2 controlled by two RL agents (one per season), compared with the model's own rules
(run C3: legal heating/cooling seasons 15 Oct - 15 Apr, CO2 ventilation in tiers 800-1100 / 1100-1200 / >= 1200 ppm).

| Folder | Content |
|---|---|
| `model/Res-Flat2_IDF_9.6_EMSv1_final_co2v3_RL.idf` | The model to upload: the rules of C3 plus 5 FMU inputs (`RL_HeatSP`, `RL_CoolSP`, `RL_BlindE`, `RL_BlindS`, `RL_NatVent`) and 38 outputs. An input < 0 (or the EnergyPlus warm-up) leaves the quantity to the rule. |
| `model/make_rl_idf.py` | How the RL inputs were added to the C3 model (`python make_rl_idf.py in.idf out.idf`); afterwards the 4 `Zone Air System Sensible Cooling Energy` outputs were deleted by hand. |
| `ai/rl_env.py` | Season environments: segments, observation, action -> FMU inputs (-1 for what the season does not control), reward. `controller.py` must import it too. |
| `ai/RL_training.ipynb` | Training (PPO, parallel FMU copies) and evaluation RL vs rules, from the platform's `AgentTraining.ipynb`. |
| `field_reference/` | What "Export FMU" produced on the first computer: `parameters.py`, `export_info.json`, `points.yaml` and the two FMUs. |

| | Winter agent | Summer agent |
|---|---|---|
| Period | 15 Oct - 15 Apr (1 Jan - 15 Apr and 15 Oct - 31 Dec) | 16 Apr - 14 Oct |
| Actions | heating setpoint 12-22 °C, east blinds, south blinds | cooling setpoint 24-30 °C, east blinds, south blinds, natural ventilation 0-1 |

Reward per 10-min step: -(heating HVAC / 4.6 + cooling / 5.4 + lighting, kWh) - `W_COMFORT` x (person-hours of PPD above 10 %).

## Running it on another computer

1. **New session** on the platform, upload `model/Res-Flat2_IDF_9.6_EMSv1_final_co2v3_RL.idf` and the weather file
   `Torino_IT-hour.epw`. Do **not** apply an instrument kit (e.g. "Comfort control"): the model already has its sensors
   and inputs.
2. **Export FMU** with the roles of `field_reference/parameters.py`:
   * the 38 outputs: role *observation*;
   * the 5 inputs: role *action*, ranges `RL_HeatSP` 12-22, `RL_CoolSP` 24-30, `RL_BlindE` / `RL_BlindS` / `RL_NatVent` 0-1.

   Then compare the new `Field/parameters.py` with `field_reference/parameters.py` (`action_names`, `action_min`,
   `action_max`, the 38 `observation_names`).
   *Shortcut*: copy the 5 files of `field_reference/` into the platform's `Field/` folder instead of exporting.
3. Copy `ai/rl_env.py` and `ai/RL_training.ipynb` into the session's `Workspace/ai/`.
4. Open `ai/RL_training.ipynb` in the platform's Jupyter, run the cells in order. Settings in the second cell:
   `N_ENVS` (parallel FMU copies: about half the CPUs given to Docker, ~0.7 GB of memory each) and `EPISODES`.
   The winter training cell prints its speed (steps/s) at the end; the models go to `Workspace/ai/models/`.

Speed on the first computer (Apple M4, x86 containers emulated): 5 ms per FMU step when stepping the FMU directly
(`SeasonEnv.advance`), 44 ms through `fmi_gym.step()`.
