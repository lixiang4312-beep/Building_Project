# Flat 2 · Lab 2 results for 2002

**V2 reduced estimated electricity use by 4.70% and cut temperature discomfort by 2,045.5 hours per zone relative to its baseline.** The share of person-hours at or above 1,200 ppm CO₂ rose by 0.49 percentage points.

| Run | Electricity (kWh) | Outside 20–26 °C (h/zone) | PMV outside band | Mean PPD | CO₂ ≥ 1,200 ppm |
|---|---:|---:|---:|---:|---:|
| Original baseline | 275.30 | 2,475.00 | 38.55% | 10.28% | 28.97% |
| V1 | 243.48 | 3,928.00 | 47.55% | 11.14% | 29.02% |
| Fixed baseline | 275.30 | 2,480.25 | 38.55% | 10.28% | 28.97% |
| V2 | 262.37 | 434.75 | 15.44% | 8.74% | 29.46% |

V1 saved 11.56% against the original baseline but increased discomfort. V2 uses fixed cooling capacity and airflow limits in both models. Compare each controller with its own baseline. A direct V1–V2 comparison includes the equipment sizing change.

## Dashboard · 2002

These static views use the same simulation data as Grafana. Open any chart for a larger view. The interactive Grafana dashboards require the platform databases.

![Monthly electricity and discomfort, zone PMV and carbon dioxide](Lab2_Results_2002/Dashboard.png)

## Results by end use and season

| Metric | Original baseline | V1 | Fixed baseline | V2 |
|---|---:|---:|---:|---:|
| Heating electricity (kWh) | 107.65 | 92.44 | 107.65 | 103.03 |
| Cooling electricity (kWh) | 70.50 | 53.68 | 70.50 | 62.99 |
| Lighting (kWh) | 97.14 | 97.36 | 97.14 | 96.35 |
| Heating season PMV outside (%) | 49.45 | 65.04 | 49.45 | 13.51 |
| Cooling season PMV outside (%) | 27.71 | 30.14 | 27.71 | 17.36 |
| Winter nights PMV outside (%) | 62.38 | 67.56 | 62.38 | 13.12 |
| High occupancy PMV outside (%) | 38.76 | 47.37 | 38.76 | 15.37 |

## Annual and weekly views

| Period | V1 and original baseline | V2 and fixed baseline |
|---|---|---|
| Annual | ![V1 Annual](Lab2_Results_2002/V1/03_Grafana/Annual_Overview.png) | ![V2 Annual](Lab2_Results_2002/V2/03_Grafana/Annual_Overview.png) |
| 14–20 January | ![V1 14–20 January](Lab2_Results_2002/V1/03_Grafana/Winter_Week.png) | ![V2 14–20 January](Lab2_Results_2002/V2/03_Grafana/Winter_Week.png) |
| 15–21 July | ![V1 15–21 July](Lab2_Results_2002/V1/03_Grafana/Summer_Week.png) | ![V2 15–21 July](Lab2_Results_2002/V2/03_Grafana/Summer_Week.png) |

## Browse the experiments

| Contents | V1 · simple rules | V2 · multivariable rules |
|---|---|---|
| Model pair and Turin weather | [Model](Lab2_Results_2002/V1/01_Model) | [Model](Lab2_Results_2002/V2/01_Model) |
| Daily data and differences | [CSV](Lab2_Results_2002/V1/02_Data) | [CSV](Lab2_Results_2002/V2/02_Data) |
| Dashboard and seasonal plots | [Charts](Lab2_Results_2002/V1/03_Grafana) | [Charts](Lab2_Results_2002/V2/03_Grafana) |
| Energy and comfort | [Data Access](Lab2_Results_2002/V1/04_Data_Access/data_access.ipynb) | [Data Access](Lab2_Results_2002/V2/04_Data_Access/data_access.ipynb) |
| Temperature regressions | [Energy Signature](Lab2_Results_2002/V1/05_Energy_Signature/energy_signature.ipynb) | [Energy Signature](Lab2_Results_2002/V2/05_Energy_Signature/energy_signature.ipynb) |
| Gateway, Subscriber, Controller and parameters | [Code](Lab2_Results_2002/V1/06_Experiment_Settings) | [Code](Lab2_Results_2002/V2/06_Experiment_Settings) |

[Annual, seasonal, monthly and per-zone results](Lab2_Results_2002/Annual_and_seasonal_metrics.csv)

## Reading the data

Each run covers 365 days and 52,560 ten-minute intervals. Daily CSV rows use the simulation date at the start of the interval. Midnight end labels close the preceding day. Comparison deltas equal controlled minus baseline.

- Lab 1 electricity equals sensible heating divided by 4.6 plus total cooling divided by 5.4 plus lighting. The qh and qc columns are thermal kWh.
- Outside hours use hourly air temperature means averaged over four zones. Diagnostics with tol1e-6 exclude numerical noise at the boundaries. PMV outside means absolute PMV at least 0.5. PMV, PPD and CO₂ metrics use person-hour weights. High occupancy means at least 80%.
- PNGs are drawn from the archived time series. The annual overview uses seven-day trailing means. Winter and summer show the weeks starting 14 January and 15 July.
- View saved notebook outputs on GitHub or download the matching HTML. Live queries require the platform databases and Grafana data source mapping. No database credentials or raw database snapshots are included.
- The V1 notebooks retain the original outputs and read the restored points_v1 measurement for controlled data. The V1 subscriber is historical and writes unversioned points. Use an isolated session for replay. V2 isolates each gateway run.
- The IDFs come from the FMU exports. They include external interfaces. Both versions use Torino_IT-hour.epw, packaged here as Torino.epw. The simulation calendar is 2002.
