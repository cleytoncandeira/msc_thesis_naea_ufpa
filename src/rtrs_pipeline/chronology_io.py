"""Public tile downloads. All parcel geometry stays local."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio as rio
import requests

from .synthesis import digest, require

CAT = Path(__file__).with_name("series.json")


def obtain(folder, key, url):
    file = folder / key
    if not file.exists():
        for attempt in range(3):
            try:
                with TemporaryDirectory(dir=folder) as d:
                    tmp = Path(d) / key
                    with (
                        requests.get(url, stream=True, timeout=(30, 180)) as r,
                        tmp.open("wb") as out,
                    ):
                        r.raise_for_status()
                        for chunk in r.iter_content(524288):
                            out.write(chunk)
                    with rio.open(tmp) as ds:
                        require(ds.count == 1, "imagem inválida")
                    tmp.replace(file)
                break
            except (OSError, requests.RequestException):
                if attempt == 2:
                    raise
    return digest(file)


def chip(folder, item):
    key, r = item
    out = folder / (key + ".npz")
    if out.exists():
        return
    print(key, flush=True)
    with TemporaryDirectory(dir=folder) as d:
        arrays = {}
        for band, url in r["bands"].items():
            name = band + ".tif"
            arrays[band + "_sha"] = obtain(Path(d), name, url)
            with rio.open(Path(d) / name) as ds:
                require(
                    ds.crs.to_epsg() == 32721
                    and ds.transform == rio.Affine(10, 0, 600000, 0, -10, 8600020),
                    "grade divergente",
                )
                arrays[band] = ds.read(
                    1, window=rio.windows.Window(3000, 2400, 3800, 1300)
                )
        tmp = Path(d) / out.name
        np.savez(tmp, **arrays)
        tmp.replace(out)


def fetch(cache):
    folder = cache / "time"
    folder.mkdir(exist_ok=True, parents=True)
    catalog = json.loads(CAT.read_bytes())
    urls = {k + ".tif": r["scl"] for k, r in catalog.items()}
    for i in range(12 * 2016 + 11, 12 * 2026):
        name = f"chirps-v3.0.{i // 12}.{i % 12 + 1:02d}.tif"
        urls[name] = (
            "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/global/tifs/" + name
        )
    with ThreadPoolExecutor(5) as ex:
        hashes = dict(
            zip(
                urls,
                ex.map(lambda key: obtain(folder, key, urls[key]), urls),
                strict=True,
            )
        )
    with ThreadPoolExecutor(3) as ex:
        list(
            ex.map(
                lambda item: chip(folder, item),
                [(k, r) for k, r in catalog.items() if "bands" in r],
            )
        )
    for k, r in catalog.items():
        if "bands" in r:
            with np.load(folder / (k + ".npz")) as f:
                for b in r["bands"]:
                    hashes[k + "/" + b] = str(f[b + "_sha"])
    return hashes
