"""Baixa malha municipal (IBGE), PRODES (INPE) e NDVI (Sentinel-2) para os locais auditados.

Roda na máquina com internet. Cada item fica em cache; rodar de novo completa o que falhou.
Coordenadas dos locais são enviadas como recorte aos serviços públicos consultados.
"""

import csv
import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

from . import car, farms
from . import territory_sources as src
from .integrity import require

MESH = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson"
    "&qualidade=intermediaria&intrarregiao=municipio"
)
WFS = "https://terrabrasilis.dpi.inpe.br/geoserver/ows"
STAC = "https://earth-search.aws.element84.com/v1/search"
BIOMES = ("amazon", "cerrado", "mata-atlantica", "caatinga", "pampa", "pantanal")
NDVI_YEARS = range(2019, 2026)
SEASONS = {"safra (jan-fev)": ("01-01", "02-28"), "seca (ago)": ("08-01", "08-31")}
PAGE_LIMIT = 40  # subdivisões máximas de um recorte
TRIES = 3
BUSY_TRIES = 8
NDVI_WORKERS = 24
OFFLINE_LIMIT = 12
# Sem isto o GDAL lista o diretório e pede o arquivo em vários pedaços a cada abertura.
GDAL_ENV = dict(
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
    GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES",
    GDAL_HTTP_MULTIPLEX="YES",
    VSI_CACHE="TRUE",
    GDAL_HTTP_TIMEOUT="120",
    GDAL_HTTP_MAX_RETRY="3",
    GDAL_HTTP_RETRY_DELAY="2",
)


def save(path, text):
    """Grava por troca de arquivo. No Windows, antivírus ou sincronização podem segurar o destino
    por instantes: tenta de novo e, se não der, segue sem derrubar o download."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    for attempt in range(1, 9):
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return True
        except PermissionError:
            time.sleep(0.2 * attempt)
    print(f"{path.name} bloqueado por outro programa; rode de novo para completar", flush=True)
    return False


def log(folder, message):
    print(message, flush=True)
    with (folder / "download.log").open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


def request(call, *args, wait=2.0, **kwargs):
    """Repete em caso de falha de rede ou erro do servidor."""
    for attempt in range(1, BUSY_TRIES + 1):
        try:
            r = call(*args, **kwargs)
            r.raise_for_status()
            return r
        except Exception as error:
            response = getattr(error, "response", None)
            busy = getattr(response, "status_code", None) == 429
            if attempt == (BUSY_TRIES if busy else TRIES):
                raise
            if busy:  # limite de requisições: espera o que o servidor pedir
                after = str(response.headers.get("Retry-After", ""))
                time.sleep(max(int(after) if after.isdigit() else 0, 15 * attempt))
            else:
                time.sleep(wait * attempt**2)


def fetch_mesh(http, folder):
    path = folder / "br_municipios.geojson"
    if path.is_file():
        return
    r = request(http.get, MESH, timeout=(20, 300))
    doc = r.json()
    require(len(doc["features"]) >= 5500, "malha municipal incompleta")
    save(path, json.dumps(doc))


def biome_layers(xml):
    """Uma camada anual de incremento por bioma; falha se faltar algum."""
    names = re.findall(r"<(?:\w+:)?Name>\s*(prodes-[a-z-]+-nb:yearly_deforestation\w*)\s*<", xml)
    out = {}
    for biome in BIOMES:
        options = [n for n in names if n.startswith(f"prodes-{biome}-nb:")]
        options = [n for n in options if n.endswith(("yearly_deforestation", "yearly_deforestation_biome"))]
        if options:
            out[biome] = max(options, key=len)
    require(
        len(out) == len(BIOMES),
        "camadas PRODES não encontradas para: " + ", ".join(sorted(set(BIOMES) - set(out))),
    )
    return out


def wfs_features(http, layer, box, budget=PAGE_LIMIT):
    """Feições do recorte; divide o recorte quando o servidor trunca a resposta."""
    # 1.0.0 mantém a ordem longitude, latitude; na 2.0.0 o BBOX voltava vazio.
    r = request(
        http.get,
        WFS,
        params=dict(
            service="WFS",
            version=farms.WFS_VERSION,
            request="GetFeature",
            typeName=layer,
            outputFormat="application/json",
            CQL_FILTER=(
                f"BBOX(geom,{box[0]:.5f},{box[1]:.5f},{box[2]:.5f},{box[3]:.5f})"
                f" AND year BETWEEN {farms.YEARS[0]} AND {farms.YEARS[-1]}"
            ),
        ),
        timeout=(20, 300),
    )
    try:
        doc = r.json()
    except ValueError:
        raise ValueError("servidor respondeu sem JSON: " + " ".join(r.text.split())[:200]) from None
    matched = doc.get("numberMatched")
    require(isinstance(matched, int), "resposta WFS sem contagem")
    if matched == len(doc["features"]):
        return {f["id"]: f for f in doc["features"]}
    require(budget > 0, "recorte grande demais para o servidor")
    mx, my = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    out = {}
    for part in (
        (box[0], box[1], mx, my),
        (mx, box[1], box[2], my),
        (box[0], my, mx, box[3]),
        (mx, my, box[2], box[3]),
    ):
        out.update(wfs_features(http, layer, part, budget // 4))
    return out


def fetch_prodes(http, folder, site, layers):
    path = folder / f"prodes_{farms.site_key(site['lon'], site['lat'])}.geojson"
    if path.is_file() and farms.current(json.loads(path.read_bytes())):
        return
    box = [float(v) for v in farms.bbox(site["lon"], site["lat"], max(farms.RADII) + 1)]
    found = []
    for layer in layers.values():
        # Uma camada que falha interrompe o local: cobertura parcial viraria zero falso.
        found += wfs_features(http, layer, box).values()
    doc = {"type": "FeatureCollection", "wfs": farms.WFS_VERSION, "bbox_requested": box, "features": found}
    save(path, json.dumps(doc))


def probe(http, layers):
    """O recorte do piloto tem desmatamento conhecido: resposta vazia indica consulta errada."""
    found = sum(len(wfs_features(http, layers[b], list(src.BOX))) for b in ("amazon", "cerrado"))
    require(found > 0, "consulta ao PRODES voltou vazia onde há dados; nada foi gravado")


def ndvi_value(red, nir, scl, offset):
    """NDVI mediano dos pixels de solo, vegetação e água, e a fração válida."""
    red, nir = red.astype(float) + offset, nir.astype(float) + offset
    good = np.isin(scl, (4, 5, 6)) & (red > 0) & (nir > 0)
    if not good.size or not good.any():
        return None, 0.0
    return float(np.median((nir[good] - red[good]) / (nir[good] + red[good]))), float(100 * good.mean())


def boa_offset(props):
    """Desloca -1000 só quando a cena é da linha de base 04.00+ e ainda não foi corrigida."""
    if props.get("earthsearch:boa_offset_applied"):
        return 0
    return -1000 if str(props.get("s2:processing_baseline", "0")) >= "04.00" else 0


def read_scene(item, site, min_valid=60):
    """Lê a máscara primeiro; só baixa as bandas se a cena for aproveitável no local."""
    import rasterio
    from pyproj import Transformer
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds

    arrays = []
    for name in ("scl", "red", "nir"):
        with rasterio.open(item["assets"][name]["href"]) as ds:
            x, y = Transformer.from_crs(4674, ds.crs, always_xy=True).transform(site["lon"], site["lat"])
            window = from_bounds(x - 1000, y - 1000, x + 1000, y + 1000, ds.transform)
            arrays.append(
                ds.read(
                    1,
                    window=window,
                    out_shape=(200, 200),
                    boundless=True,
                    fill_value=0,
                    resampling=Resampling.nearest,
                )
            )
        if name == "scl" and 100 * np.isin(arrays[0], (4, 5, 6)).mean() < min_valid:
            return None
    scl, red, nir = arrays
    return red, nir, scl


def season_ndvi(http, site, year, season):
    """NDVI da cena menos nublada de um local, ano e estação; None se nenhuma servir."""
    a, b = SEASONS[season]
    r = request(
        http.post,
        STAC,
        json={
            "collections": ["sentinel-2-l2a"],
            "intersects": {"type": "Point", "coordinates": [site["lon"], site["lat"]]},
            "datetime": f"{year}-{a}T00:00:00Z/{year}-{b}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 60}},
            "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
            "limit": 4,
        },
        timeout=(20, 120),
    )
    for item in r.json()["features"]:
        # algumas cenas só existem em bucket s3 pago (sem endereço https): passa para a próxima
        if any(not item["assets"][n]["href"].startswith("https") for n in ("scl", "red", "nir")):
            continue
        arrays = read_scene(item, site)
        if arrays is None:
            continue
        value, valid = ndvi_value(*arrays, boa_offset(item["properties"]))
        if value is not None and valid >= 60:
            return dict(
                site=farms.site_key(site["lon"], site["lat"]),
                year=year,
                season=season,
                date=item["properties"]["datetime"][:10],
                ndvi=round(value, 3),
                valid_pct=round(valid, 1),
            )
    return None


def ndvi_jobs(sites, rows):
    """Só o que falta: cada local, ano e estação é uma tarefa independente."""
    done = {(r["site"], int(r["year"]), r["season"]) for r in rows}
    return [
        (site, year, season)
        for site in sites
        for year in NDVI_YEARS
        for season in SEASONS
        if (farms.site_key(site["lon"], site["lat"]), year, season) not in done
    ]


def write_rows(path, rows):
    """Grava num arquivo provisório e troca: fechar a janela não corrompe o CSV."""
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["site"], int(r["year"]), r["season"])))
    for attempt in range(1, 6):
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:  # Windows: Excel, antivírus ou sincronização segurando o CSV
            time.sleep(0.2 * attempt)
    return False


def read_rows(path):
    """Junta o CSV e o provisório que sobrou de uma troca bloqueada."""
    found = {}
    for source in (path, path.with_suffix(".tmp")):
        if source.is_file():
            with source.open(encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    if r.get("valid_pct"):  # descarta linha cortada
                        found[r["site"], int(r["year"]), r["season"]] = r
    return list(found.values())


def car_session(requests):
    """O servidor do CAR só negocia cifras antigas; a verificação do certificado continua ligada."""
    import ssl

    class Legacy(requests.adapters.HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            context = ssl.create_default_context()
            context.set_ciphers("DEFAULT@SECLEVEL=1")
            kwargs["ssl_context"] = context
            return super().init_poolmanager(*args, **kwargs)

    http = requests.Session()
    http.mount("https://geoserver.car.gov.br", Legacy())
    return http


def car_query(http, query):
    """Tenta pelo Python; se o certificado falhar, usa o curl do sistema (no Windows, o Schannel)."""
    import requests

    try:
        return request(http.get, car.WFS, params=query, timeout=(15, 90)).json()
    except requests.exceptions.SSLError:
        curl = shutil.which("curl")
        if not curl:
            raise
        command = [curl, "-sS", "--fail", "--max-time", "90", "-G", car.WFS]
        for key, value in query.items():
            command += ["--data-urlencode", f"{key}={value}"]
        done = subprocess.run(command, capture_output=True)
        require(done.returncode == 0, "curl: " + done.stderr.decode("utf-8", "replace")[:200])
        return json.loads(done.stdout)


def fetch_car(folder, sites, requests):
    """Um pedido por local, em fila: o servidor é instável e não é para download em massa."""
    http = car_session(requests)
    missing = [s for s in sites if not car.path_for(folder, farms.site_key(s["lon"], s["lat"])).is_file()]
    ok = found = streak = 0
    for i, site in enumerate(missing, 1):
        try:
            doc = car_query(http, car.params(site["uf"], site["lon"], site["lat"]))
            require(isinstance(doc.get("features"), list), "resposta do CAR sem feições")
            save(car.path_for(folder, farms.site_key(site["lon"], site["lat"])), json.dumps(doc))
            ok, found, streak = ok + 1, found + bool(doc["features"]), 0
            print(f"CAR {i}/{len(missing)} · {site['id']} · {len(doc['features'])} imóvel(is)", flush=True)
        except Exception as error:
            streak += 1
            log(folder, f"CAR {i}/{len(missing)} · {site['id']} FALHOU: {type(error).__name__}: {error}")
            if streak == 5:
                log(folder, "CAR interrompido após 5 falhas seguidas; rode de novo mais tarde")
                break
    log(folder, f"CAR: {ok} consultados, {found} com imóvel, de {len(missing)} pendentes")


def offline(error):
    return type(error).__name__ in ("ConnectTimeout", "ConnectionError")


def parallel(folder, label, jobs, workers):
    failures, streak = [], 0
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(fn): name for name, fn in jobs.items()}
        for i, future in enumerate(as_completed(futures), 1):
            try:
                yield future.result()
                streak = 0
                print(f"{label} {i}/{len(jobs)} · {futures[future]}", flush=True)
            except Exception as error:  # um local com falha não derruba os demais
                failures.append(futures[future])
                log(folder, f"{label} {i}/{len(jobs)} · {futures[future]} FALHOU: {type(error).__name__}: {error}")
                streak = streak + 1 if offline(error) else 0
                if streak >= OFFLINE_LIMIT:
                    pool.shutdown(wait=False, cancel_futures=True)
                    log(folder, f"{label} interrompido: servidor sem resposta; rode de novo mais tarde")
                    return
    log(folder, f"{label}: {len(jobs) - len(failures)} ok, {len(failures)} falha(s)")


def run(dest, edition, source):
    import requests

    for key, value in GDAL_ENV.items():
        os.environ.setdefault(key, value)
    folder = dest / "territory_sources/national"
    folder.mkdir(parents=True, exist_ok=True)
    http = requests.Session()
    sites = farms.locations(dest, edition, source)[0]
    print(f"{len(sites)} locais citados em auditorias", flush=True)

    try:
        fetch_mesh(http, folder)
        log(folder, "Malha municipal pronta")
    except Exception as error:
        log(folder, f"Malha municipal FALHOU: {error}")

    try:
        params = dict(service="WFS", version=farms.WFS_VERSION, request="GetCapabilities")
        layers = biome_layers(request(http.get, WFS, params=params, timeout=(20, 180)).text)
        probe(http, layers)
        jobs = {s["id"]: (lambda s=s: fetch_prodes(http, folder, s, layers)) for s in sites}
        list(parallel(folder, "PRODES", jobs, 2))
    except Exception as error:
        log(folder, f"PRODES FALHOU: {type(error).__name__}: {error}")

    try:
        fetch_car(folder, sites, requests)
    except Exception as error:
        log(folder, f"CAR FALHOU: {type(error).__name__}: {error}")

    path = folder / "ndvi.csv"
    rows = read_rows(path)
    try:
        import rasterio  # noqa: F401
    except ImportError as error:
        log(folder, f"NDVI não executado, falta o pacote rasterio: {error}")
        return folder
    http.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=NDVI_WORKERS))
    # Combinações já consultadas e sem cena aproveitável não são pedidas de novo.
    empty_path = folder / "ndvi_sem_imagem.json"
    empty = json.loads(empty_path.read_bytes()) if empty_path.is_file() else []

    def one(site, year, season):
        return (farms.site_key(site["lon"], site["lat"]), year, season), season_ndvi(http, site, year, season)

    skip = {tuple(k) for k in empty}
    jobs = {
        f"{site['id']} {year} {season}": (lambda j=(site, year, season): one(*j))
        for site, year, season in ndvi_jobs(sites, rows)
        if (farms.site_key(site["lon"], site["lat"]), year, season) not in skip
    }
    for key, row in parallel(folder, "NDVI", jobs, NDVI_WORKERS):
        if row:
            rows.append(row)
            write_rows(path, rows)
        else:
            empty.append(list(key))
            save(empty_path, json.dumps(empty))
    if rows and not write_rows(path, rows):
        log(folder, "ndvi.csv bloqueado por outro programa: feche-o e rode de novo (nada se perdeu)")
    return folder
