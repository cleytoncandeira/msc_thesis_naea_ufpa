"""Figuras para a dissertação (PNG 300 dpi e PDF), a partir dos dados do painel."""

import json
from pathlib import Path

import numpy as np

from .integrity import digest, latest, require

BLUE, RED, GRAY, PALE, AQUA = "#2a78d6", "#e34948", "#c6c4bb", "#e9e8e2", "#1baf7a"
VIOLET, LAND, INK = "#4a3aa7", "#eeede7", "#15211e"
RAMP = "#f2bc62 #eda447 #e68c2f #dc741d #cd5d18 #b84b14 #9f3c12 #852f10 #6a250d".split()
HEAT = "#fbe3b0 #f4b34f #e2771f #b04714 #6a250d".split()
CUTS = [50, 200, 600, 1500]
YEARS = range(2017, 2026)
CAPTIONS = {
    "fig9_acervo": "Resultado por critério no acervo inteiro, recorte comparável (normas 3.1 e 4.0). Identidade das auditorias definida por regra, sem conferência humana.",
    "fig7_municipios": "Soja mapeada e vegetação nativa (MapBiomas, coleção 11) em 2025 e variação da vegetação nativa desde 2003, nos 5.570 municípios. Cada ponto está na posição mediana dos focos INPE do município (sem malha municipal). Contorno preto: municípios com coordenada citada em relatórios de auditoria.",
    "fig8_ndvi": "NDVI Sentinel-2 em 29/07/2024 e 17/09/2024 nas parcelas do piloto. A diferença reflete sobretudo o calendário agrícola e a estação seca.",
    "fig1_mapa_piloto": "Incremento de desmatamento PRODES (2017–2025), focos do satélite de referência em 2024 e coordenadas citadas nos relatórios de auditoria, em Sorriso e Nova Mutum (MT). Coordenadas citadas não delimitam fazendas. Polígonos menores que ~300 m omitidos no desenho. Fontes: INPE; IBGE, malha 2022. Coordenadas geográficas SIRGAS 2000.",
    "fig2_focos_brasil": "Detecções do satélite de referência do INPE em células de 0,5°, 2017–2024. Detecção não mede área queimada.",
    "fig3_criterios": "Classificação documental por critério RTRS nas auditorias sem repetição. SE indica que o relatório não traz evidência, não que houve infração. Classificação automática sem acurácia medida.",
    "fig4_anos": "Saldo observado (C − NC)/(C + NC) por ano, com IC 95% por reamostragem de auditorias (4.000 réplicas, semente 42), e cobertura (C + NC)/(C + NC + SE). A linha tracejada separa as versões 3.1 e 4.0 da norma; os valores não formam uma tendência comparável.",
    "fig5_sensibilidade": "Saldo das auditorias sem repetição sob três convenções para posições sem evidência (SE).",
    "fig6_territorio": "Soja (IBGE/PAM), cobertura da terra (MapBiomas, coleção 11), focos (INPE) e incremento PRODES em Sorriso e Nova Mutum.",
}


def br(value, digits=0):
    text = f"{value:,.{digits}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def pilot_map(plt, data):
    from matplotlib.collections import LineCollection, PolyCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    g = data["geo"]
    x0, y0, x1, y1 = g["extent"]
    lat = (y0 + y1) / 2
    fig, ax = plt.subplots(figsize=(7.2, 7.6))
    for rings in g["boundaries"].values():
        ax.add_collection(PolyCollection(rings, facecolors=LAND, edgecolors="none"))
    fires = np.array(g["fires"]["2024"])
    ax.scatter(*fires.T, s=1.2, c=VIOLET, alpha=0.4, linewidths=0, rasterized=True)
    for i, y in enumerate(YEARS):
        ax.add_collection(
            PolyCollection(g["prodes"][str(y)], facecolors=RAMP[i], edgecolors=RAMP[i], linewidths=0.4)
        )
    for rings in g["boundaries"].values():
        ax.add_collection(LineCollection(rings, colors=INK, linewidths=0.8))
    ax.scatter(
        [p["lon"] for p in g["points"]],
        [p["lat"] for p in g["points"]],
        s=26, c=BLUE, edgecolors="white", linewidths=0.8, zorder=5,
    )
    for code, name in g["places"].items():
        c = np.array(g["boundaries"][code][0]).mean(0)
        ax.annotate(name, c, ha="center", fontsize=10, fontweight="bold", zorder=6,
                    bbox=dict(boxstyle="round,pad=.2", fc="white", ec="none", alpha=0.85))
    ax.set(xlim=(x0, x1), ylim=(y0, y1), aspect=1 / np.cos(np.radians(lat)))
    ax.set_xlabel("Longitude (°)")
    ax.set_ylabel("Latitude (°)")
    km = 1 / (111.32 * np.cos(np.radians(lat)))
    sx, sy = x0 + 0.12, y0 + 0.1
    ax.plot([sx, sx + 50 * km], [sy, sy], color=INK, lw=2)
    ax.annotate("50 km", (sx + 25 * km, sy + 0.04), ha="center", fontsize=8)
    ax.annotate("N", (x1 - 0.15, y1 - 0.12), xytext=(x1 - 0.15, y1 - 0.4), ha="center",
                fontweight="bold", arrowprops=dict(arrowstyle="-|>", color=INK))
    handles = [Patch(color=RAMP[i], label=str(y)) for i, y in enumerate(YEARS)]
    handles += [
        Line2D([], [], marker="o", ls="", color=VIOLET, ms=4, label="foco 2024"),
        Line2D([], [], marker="o", ls="", color=BLUE, ms=6, label="coordenada citada"),
    ]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=6, frameon=False, fontsize=8)
    return fig


def fire_maps(plt, data):
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Patch

    b = data["geo"]["brazil"]
    d = b["cell"]
    fig, axes = plt.subplots(2, 4, figsize=(10, 6.2))
    for ax, y in zip(axes.flat, range(2017, 2025), strict=True):
        cells = b["cells"][str(y)]
        ax.add_collection(
            PolyCollection(
                [[(x, v), (x + d, v), (x + d, v + d), (x, v + d)] for x, v, _ in cells],
                facecolors=[HEAT[sum(n > t for t in CUTS)] for _, _, n in cells],
                edgecolors="none",
            )
        )
        ax.plot(-55.9, -13.1, "o", ms=8, mfc="none", mec=INK, mew=1.2)
        ax.set(xlim=(-74, -34), ylim=(-34, 6), aspect=1.03)
        ax.set_title(f"{y} · {br(b['totals'][str(y)])} focos", fontsize=9)
        ax.axis("off")
    labels = ["1–50", "51–200", "201–600", "601–1.500", "> 1.500"]
    fig.legend(handles=[Patch(color=c, label=t) for c, t in zip(HEAT, labels, strict=True)],
               loc="lower center", ncol=5, frameon=False, title="Focos por célula de 0,5°")
    fig.subplots_adjust(bottom=0.13, wspace=0.02, hspace=0.12, left=0.01, right=0.99, top=0.95)
    return fig


def criteria(plt, data):
    rows = sorted(data["doc"]["criteria"], key=lambda r: tuple(map(int, r["criterion"].split("."))))
    fig, ax = plt.subplots(figsize=(7.2, 8.4))
    left = np.zeros(len(rows))
    names = [r["criterion"] for r in rows]
    for key, color, label in [("C", BLUE, "Conforme"), ("NC", RED, "Não conforme"),
                              ("SE", GRAY, "Sem evidência"), ("NA", PALE, "Não se aplica")]:
        values = np.array([float(r[key]) for r in rows])
        ax.barh(names, values, left=left, color=color, label=label, height=0.72, edgecolor="white", linewidth=0.8)
        left += values
    ax.invert_yaxis()
    ax.set_xlim(0, left.max())
    ax.set_xlabel("Auditorias")
    ax.set_ylabel("Critério RTRS")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.05), ncol=4, frameon=False)
    return fig


def corpus_criteria(plt, data):
    rows = [r for r in data["corpus"]["criteria"] if r["tier"] == "comparável"]
    return criteria(plt, {"doc": {"criteria": rows}})


def years(plt, data):
    rows = data["doc"]["years"]
    x = [int(r["year"]) for r in rows]
    fig, (top, low) = plt.subplots(2, 1, figsize=(7.2, 5.8), sharex=True, height_ratios=[2, 1])
    score = np.array([float(r["observed_balance"]) for r in rows])
    ci = np.array([r["ci"] for r in rows], float)
    top.vlines(x, ci[:, 0], ci[:, 1], color=BLUE, alpha=0.45, lw=2)
    top.plot(x, score, "o", color=BLUE, ms=7)
    for i, r in zip(x, rows, strict=True):
        top.annotate(f"n={r['audits']}", (i, 108), ha="center", fontsize=8)
    top.axhline(0, color=INK, lw=0.7)
    top.set_ylim(-100, 120)
    top.set_ylabel("Saldo observado")
    low.plot(x, [float(r["coverage_pct"]) for r in rows], "o", color=BLUE, ms=7)
    low.set_ylim(0, 50)
    low.set_ylabel("Cobertura (%)")
    for ax in (top, low):
        ax.axvline(2022.5, color="#666", ls="--", lw=0.8)
    top.annotate("norma 3.1 ", (2022.5, -90), ha="right", fontsize=8)
    top.annotate(" 4.0", (2022.5, -90), ha="left", fontsize=8)
    return fig


def sensitivity(plt, data):
    rows = [r for r in data["doc"]["sensitivity"] if r["scenario"] == "sem repetidas"]
    values = [float(r["score"]) for r in rows]
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    y = range(len(rows))
    ax.hlines(y, 0, values, color=BLUE, lw=2)
    ax.plot(values, y, "o", color=BLUE, ms=8)
    for i, v in zip(y, values, strict=True):
        ax.annotate(br(v, 2), (v, i), xytext=(8 if v >= 0 else -8, -3), textcoords="offset points",
                    ha="left" if v >= 0 else "right", fontsize=9)
    ax.set_yticks(list(y), [r["rule"] for r in rows])
    ax.invert_yaxis()
    ax.axvline(0, color=INK, lw=0.7)
    ax.set_xlim(-100, 100)
    ax.set_xlabel("Saldo (−100 a 100)")
    return fig


def territory(plt, data):
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    rows = data["geo"]["annual"]
    panels = [("planted_ha", "Soja plantada (mil ha)", 1e3), ("tonnes", "Produção (mil t)", 1e3),
              ("native_ha", "Formações nativas (mil ha)", 1e3), ("soy_map_ha", "Soja mapeada (mil ha)", 1e3),
              ("fires", "Focos detectados", 1), ("prodes_ha", "Incremento PRODES (ha)", 1)]
    fig, axes = plt.subplots(3, 2, figsize=(7.2, 8))
    for i, (ax, (key, title, unit)) in enumerate(zip(axes.flat, panels, strict=True)):
        for (code, name), color, marker in zip(data["geo"]["places"].items(), [AQUA, BLUE], "so", strict=True):
            s = sorted((r["year"], r[key] / unit) for r in rows if r["code"] == code and r[key] is not None)
            ax.plot(*zip(*s, strict=True), color=color, marker=marker, ms=3, lw=1.6, label=name)
        ax.set_title(f"({'abcdef'[i]}) {title}", fontsize=9, loc="left")
        ax.set_ylim(bottom=0)
        ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: br(v)))
    fig.legend(*axes.flat[0].get_legend_handles_labels(), loc="lower center", ncol=2, frameon=False)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return fig


def municipalities(plt, data):
    from matplotlib.patches import Patch

    br_data = data["br"]
    last = len(br_data["cover_years"]) - 1
    rows = [r for r in br_data["rows"] if r[3]]
    xy = np.array([r[3] for r in rows])
    soy = np.array([100 * r[4][last] / r[6] for r in rows])
    native = np.array([100 * r[5][last] / r[6] for r in rows])
    loss = np.array([100 * max(0, r[5][3] - r[5][last]) / r[6] for r in rows])
    cited = np.array([r[8] > 0 for r in rows])
    panels = [("(a) Soja no território, 2025", soy, [1, 10, 25, 50]),
              ("(b) Vegetação nativa, 2025", native, [20, 40, 60, 80]),
              ("(c) Perda de nativa, 2003–2025", loss, [2, 5, 10, 20])]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.8))
    for ax, (title, values, cuts) in zip(axes, panels, strict=True):
        colors = np.array(HEAT)[np.searchsorted(cuts, values, side="left")]
        ax.scatter(*xy.T, s=5, c=colors, linewidths=0)
        ax.scatter(*xy[cited].T, s=10, facecolors="none", edgecolors=INK, linewidths=0.6)
        ax.set(xlim=(-74, -34), ylim=(-34, 6), aspect=1.03)
        ax.set_title(title, fontsize=10, loc="left")
        ax.axis("off")
        labels = [f"até {cuts[0]}%"] + [f"{a}–{b}%" for a, b in zip(cuts, cuts[1:])] + [f"> {cuts[-1]}%"]
        ax.legend(handles=[Patch(color=c, label=t) for c, t in zip(HEAT, labels, strict=True)],
                  loc="lower left", frameon=False, fontsize=7)
    fig.tight_layout()
    return fig


def parcels_ndvi(plt, data):
    rows = []
    for p in data["sat"]["parcels"]:
        obs = sorted((o["date"], o["ndvi"]) for o in data["sat"]["observations"] if o["uid"] == p["uid"])
        if len(obs) == 2 and None not in (obs[0][1], obs[1][1]):
            rows.append((obs[0][1], obs[1][1]))
    rows.sort(reverse=True)
    july, september = np.array(rows).T
    x = np.arange(len(rows))
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    ax.vlines(x, july, september, color=GRAY, lw=1.6)
    ax.plot(x, july, "o", color=BLUE, ms=4, label="julho")
    ax.plot(x, september, "s", color=AQUA, ms=4, label="setembro")
    ax.set(ylim=(0, 1), ylabel="NDVI", xlabel=f"Parcelas (n = {len(rows)}), ordenadas pelo NDVI de julho", xticks=[])
    ax.legend(frameon=False, ncol=2)
    return fig


def build(edition):
    try:
        import matplotlib
    except ImportError as e:
        raise SystemExit("Instale: pip install -r requirements-figures.txt") from e
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    folder, manifest = latest(edition / "panel")
    require(digest(folder / "data.json") == manifest["files"]["data.json"], "dados do painel alterados")
    data = json.loads((folder / "data.json").read_bytes())
    out = edition / "figures" / folder.name
    out.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#888", "pdf.fonttype": 42})
    makers = {
        "fig1_mapa_piloto": pilot_map,
        "fig2_focos_brasil": fire_maps,
        "fig3_criterios": criteria,
        "fig4_anos": years,
        "fig5_sensibilidade": sensitivity,
        "fig6_territorio": territory,
        "fig7_municipios": municipalities,
        "fig8_ndvi": parcels_ndvi,
    }
    if data.get("corpus"):
        makers["fig9_acervo"] = corpus_criteria
    if not data.get("sat"):
        del makers["fig8_ndvi"]
    for name, make in makers.items():
        fig = make(plt, data)
        for kind in ("png", "pdf"):
            fig.savefig(out / f"{name}.{kind}", dpi=300, bbox_inches="tight",
                        metadata={"CreationDate": None} if kind == "pdf" else None)
        plt.close(fig)
    text = "\n".join(f"**{n}.** {CAPTIONS[n]}\n" for n in makers)
    Path(out / "LEGENDAS.md").write_text(
        f"# Legendas\n\nDados: síntese `{data['doc']['summary']['synthesis']}`, painel `{folder.name}`.\n\n{text}",
        encoding="utf-8",
    )
    return out
