import concurrent.futures as cf
import json
import time
from pathlib import Path

import requests


def main(inner=True):
    token = requests.get(
        "https://planetarycomputer.microsoft.com/api/sas/v1/token/modiseuwest/modis-061-cogs",
        timeout=30,
    ).json()["token"]

    def get(z):
        name, url = z
        p = Path("mod") / name
        if p.exists() and p.stat().st_size > 0:
            return
        for k in range(3):
            try:
                r = requests.get(url + "?" + token, timeout=70)
                if r.ok and r.content[:2] in (b"II", b"MM"):
                    tmp = p.with_suffix(".part")
                    tmp.write_bytes(r.content)
                    tmp.replace(p)
                    print(name, len(r.content), flush=True)
                    return
                print(name, r.status_code, flush=True)
                if r.status_code in (403, 401):
                    return
            except requests.RequestException as e:
                print(type(e).__name__, flush=True)
            time.sleep(3)

    for start in (
        ["08-04"]
        if inner == "third"
        else ["07-11", "08-28"]
        if inner
        else ["06-09", "09-13"]
    ):
        f = Path("mod") / (start + ".json")
        if not f.exists():
            url = f"https://planetarycomputer.microsoft.com/api/stac/v1/search?collections=modis-09A1-061&datetime=2024-{start}T00:00:00Z/2024-{start}T23:59:59Z&bbox=-74,-34,-34,6&limit=100"
            items = requests.get(url, timeout=45).json()["features"]
            f.write_text(
                json.dumps(
                    {
                        a["id"] + "_" + k + ".tif": v["href"]
                        for a in items
                        if a["id"].startswith("MOD09A1.")
                        for k, v in a["assets"].items()
                        if k
                        in [
                            "sur_refl_" + x
                            for x in (
                                "b01",
                                "b02",
                                "b03",
                                "b04",
                                "b06",
                                "b07",
                                "state_500m",
                                "qc_500m",
                            )
                        ]
                    }
                )
            )
        m = json.loads(f.read_text())
        print(start, len(m), flush=True)
        if len(m) != 176 or any(
            Path(k).name != k
            or not v.startswith(
                "https://modiseuwest.blob.core.windows.net/modis-061-cogs/MOD09A1/"
            )
            for k, v in m.items()
        ):
            raise ValueError("Catálogo de imagens divergente")
        if m:
            get(next(iter(m.items())))
            if not (Path("mod") / next(iter(m))).exists():
                break
            with cf.ThreadPoolExecutor(14) as t:
                list(t.map(get, m.items()))
