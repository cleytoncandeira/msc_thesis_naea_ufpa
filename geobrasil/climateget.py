from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests


def go(y):
    p = Path("weather") / f"chirps-v3.0.{y}.tif"
    if p.exists():
        return
    for i in range(3):
        try:
            r = requests.get(
                "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/annual/global/tifs/"
                + p.name,
                timeout=85,
            )
            if r.ok and r.content[:2] == b"II":
                p.write_bytes(r.content)
                print(y, flush=True)
                return
        except requests.RequestException:
            pass


def main():
    with ThreadPoolExecutor(6) as t:
        list(t.map(go, range(1991, 2021)))
