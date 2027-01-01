#!/usr/bin/env python3
"""
load_runs.py -- writes the saved runs (outputs/run_*.csv.gz) back into InfluxDB, for Grafana.
"""
import os

import pandas as pd
import requests

INFLUX_URL = os.getenv("INFLUX_URL", "http://influxdb:8086")
AUTH = (os.getenv("INFLUX_USERNAME", ""), os.getenv("INFLUX_PASSWORD", ""))
OUTPUTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs")

# file -> database, measurement (as subscriber.py stores them)
RUNS = {"run_base": ("base_building", "sensor"),
        "run_ctrl": ("controlled_building", "sensor"),
        "run_cmd": ("controlled_building", "command")}


def influx(path, **kwargs):
    r = requests.post(f"{INFLUX_URL}/{path}", auth=AUTH, timeout=60, **kwargs)
    r.raise_for_status()
    return r


def main():
    for name, (database, measurement) in RUNS.items():
        influx("query", params={"q": f'CREATE DATABASE "{database}"'})
        found = influx("query", params={"db": database, "q": f"SELECT * FROM {measurement} LIMIT 1"}).json()
        if "series" in found["results"][0]:
            print(f"{database} already has {measurement} data: {name} not loaded", flush=True)
            continue
        df = pd.read_csv(f"{OUTPUTS}/{name}.csv.gz", index_col=0, parse_dates=True)
        seconds = [int(t.timestamp()) for t in df.index]
        for point in df.columns:                    # one request per point
            lines = [f"{measurement},point={point} value={float(v)} {s}"
                     for s, v in zip(seconds, df[point]) if pd.notna(v)]
            influx("write", params={"db": database, "precision": "s"}, data="\n".join(lines))
        print(f"{name}: {len(df)} rows x {len(df.columns)} points in {database}", flush=True)


if __name__ == "__main__":
    main()
