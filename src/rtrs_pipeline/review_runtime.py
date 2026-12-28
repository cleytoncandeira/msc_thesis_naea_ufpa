"""Private, replaceable ingest and bounded operational telemetry."""

import csv
import gc
import gzip
import hashlib
import json
import logging
import os
import time
import zlib
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import NamedTemporaryFile

import psutil

MB = 1024**2
FORMAT = "RTRS/1"


def stream(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def memory():
    return {
        "rss_mb": psutil.Process().memory_info().rss // MB,
        "available_mb": psutil.virtual_memory().available // MB,
    }


def guard():
    minimum = int(os.getenv("RTRS_MIN_FREE_MB", "512"))
    maximum = int(os.getenv("RTRS_MAX_RSS_MB", "0"))
    if min(minimum, maximum) < 0:
        raise ValueError("Limites de memória devem ser não negativos")
    for attempt in range(2):
        m = memory()
        if m["available_mb"] >= minimum and (not maximum or m["rss_mb"] <= maximum):
            return
        if not attempt:
            gc.collect()
    raise RuntimeError(
        f"Limite de memória atingido ({m}). Libere memória antes de retomar"
    )


class Journal:
    def __init__(self, out):
        self.started = time.monotonic()
        self.run = time.time_ns()
        self.handler = RotatingFileHandler(
            out / "review.jsonl",
            maxBytes=2 * MB,
            backupCount=3,
            encoding="utf8",
            delay=True,
        )

    def __call__(self, event, **fields):
        data = dict(
            utc=datetime.now(UTC).isoformat(),
            run=str(self.run),
            event=event,
            elapsed_ms=round((time.monotonic() - self.started) * 1000),
            **memory(),
            **fields,
        )
        self.handler.emit(logging.makeLogRecord({"msg": json.dumps(data)}))

    def __enter__(self):
        self("start")
        return self

    def __exit__(self, kind, *_):
        self("stop" if kind else "finish", error=kind.__name__ if kind else None)
        self.handler.close()


def fingerprint(out, originals):
    history = out.parent / "nc_history"
    files = [
        out / (s + ".csv")
        for s in (
            "event_links",
            "action_history",
            "semantic",
            "unit_criteria",
            "component_review",
            "documentary",
        )
    ]
    files.extend([history / "event_sources.csv", history / "sources.csv"])
    files.extend(
        Path(__file__).with_name(name + ".py")
        for name in (
            "second_read",
            "review_runtime",
            "domain",
            "page_verify",
            "semantic_review",
        )
    )
    h = hashlib.sha256()
    for path in files:
        with path.open("rb") as f:
            h.update(hashlib.file_digest(f, "sha256").digest())
    if originals:
        h.update(str(originals.resolve()).encode())
        for p in sorted(originals.rglob("*")):
            if p.suffix.lower() == ".pdf" and p.is_file():
                st = p.stat()
                h.update(
                    json.dumps(
                        [str(p.relative_to(originals)), st.st_size, st.st_mtime_ns]
                    ).encode()
                )
    return h.hexdigest()


def unpack(path, key):
    with gzip.open(path, "rt", encoding="utf8") as f:
        version, source, n, bank = json.loads(f.readline())
        if version != FORMAT or source != key or not isinstance(bank, dict):
            raise ValueError("ingest desatualizado")
        rows = [json.loads(line) for line in f]
    if (
        not rows
        or len(rows) != n
        or len({(r["unit"], r["criterion"]) for r in rows}) != n
    ):
        raise ValueError("contagem ou chave inconsistente")
    return rows, bank


def ingest(out, originals, prepare, log, refresh=False):
    guard()
    path = out / "review.rtrs"
    key = fingerprint(out, originals)
    if not refresh and path.exists():
        try:
            rows, bank = unpack(path, key)
        except (
            ValueError,
            KeyError,
            TypeError,
            EOFError,
            gzip.BadGzipFile,
            zlib.error,
        ):
            log("invalid_ingest")
        else:
            log("hit", rows=len(rows), bytes=path.stat().st_size)
            print(f"Ingest reutilizado | {len(rows)} posições", flush=True)
            return rows, bank
    rows, bank = prepare(out, originals)
    if key != fingerprint(out, originals):
        raise RuntimeError("Fontes alteradas durante a preparação. Execute novamente.")
    with NamedTemporaryFile(dir=out, delete=False) as f:
        tmp = Path(f.name)
    try:
        with gzip.open(tmp, "wt", compresslevel=1, encoding="utf8") as f:
            for obj in ([FORMAT, key, len(rows), bank], *rows):
                f.write(
                    json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
                )
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    log("rebuild", rows=len(rows), bytes=path.stat().st_size)
    print(
        f"Ingest criado | {len(rows)} posições | {path.stat().st_size / MB:.2f} MiB",
        flush=True,
    )
    return rows, bank


def resources():
    """Best-effort local sampling. Unsupported GPU metrics remain null."""
    rss = 0
    for proc in psutil.process_iter(["name", "memory_info"]):
        if "ollama" in (proc.info["name"] or "").lower() and proc.info["memory_info"]:
            rss += proc.info["memory_info"].rss
    return {"ollama_rss_mb": rss // MB, "cpu_pct": psutil.cpu_percent()}


def cadence(seconds):
    """Target two minutes between tabular checkpoints, with a bounded queue."""
    return max(1, min(50, int(120 / max(0.1, seconds))))
