"""Machine à remonter le temps : chaque prévision du TEST 2019-2025 rejouée avec la règle publiée aujourd'hui.

Pour chaque date d'origine du test (janvier et juillet, 2019-2025), chaque arôme et chaque pays : ce que le système
aurait annoncé avec les seules données connues ce jour-là (casestudy.replay : poids, fourchette et confiance publiés,
plus le contrôle de cohérence de forecast.coherent), puis ce qui est vraiment arrivé.

Rien n'est choisi sur la réussite du système :
- les « vagues » mises en avant sont choisies sur la RÉALITÉ seule (dates où le plus de pays ont connu une hausse, ou
  une baisse, réelle de plus de 30 % à 3 mois), ratés compris ;
- les scores par date portent sur TOUS les arômes et pays.

Aucun niveau Google Trends n'est publié : les courbes sont des indices (100 = moyenne de la série sur la période
affichée), comme le reste de l'observatoire.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import casestudy as cs
from . import forecast as fc
from .config import ROOT

OUT = ROOT / "observatoire" / "data" / "machine"
START = "2016-01-01"     # trois ans avant la première origine du test : assez de contexte à l'écran
WAVE = 0.30              # vague : hausse (ou baisse) réelle de plus de 30 % à 3 mois vs les mêmes mois un an avant
MIN_BASE = 10.0          # volume minimal (même échelle que Google, 0-100) pour compter un pays dans une vague
COLLAPSE = -0.90         # série qui tombe à presque zéro : rupture probable de la série Google, pas une tendance
WINDOWS = ("3 mois", "6 mois", "12 mois")


def coherent(rep: pd.DataFrame) -> pd.DataFrame:
    """Même contrôle que forecast.coherent : une direction contraire à la prévision publiée n'est pas annoncée."""
    rep = rep.copy()
    rep["direction"], rep["juste"] = rep["direction"].astype(object), rep["juste"].astype(object)
    bad =((rep["direction"] == "hausse") & (rep["prevu"] < 0)) | ((rep["direction"] == "baisse") & (rep["prevu"] > 0))
    rep.loc[bad, ["direction", "juste"]] = None
    rep.loc[bad, "confiance"] = "incertaine"
    rep["rupture"] = rep["reel"] <= COLLAPSE
    return rep


def replay_all(trends: pd.DataFrame | None = None, test: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    from . import history as h
    weights, k, table = cs.load_rule()
    trends = trends if trends is not None else pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet")
    series = fc.load_series(trends)
    test = test if test is not None else pd.read_parquet(h.HISTORY_DIR / "forecast_backtest_test.parquet")
    return coherent(cs.replay(test, series, weights, k, table)), series


def score(rep: pd.DataFrame) -> dict:
    """Par fenêtre : prévisions, directions annoncées, justes, réalité dans la fourchette à 80 %."""
    out = {}
    for w in WINDOWS:
        g = rep[rep["fenetre"] == w]
        d = g[g["direction"].notna()]
        out[w] = {"previsions": int(len(g)), "annoncees": int(len(d)), "justes": int(d["juste"].sum()),
                  "dans_fourchette": round(float(g["dans_fourchette"].mean()), 3) if len(g) else None}
    return out


def waves(rep: pd.DataFrame, n_up: int = 6, n_down: int = 3) -> list[dict]:
    """Les plus grandes vagues du test, choisies sur la réalité seule : (arôme, date) où le plus de pays (hors monde)
    ont connu une hausse (baisse) réelle de plus de WAVE à 3 mois. Une seule date par arôme ; ratés compris."""
    g = rep[(rep["fenetre"] == "3 mois") & (rep["geo"] != "WORLD") & (rep["base"] >= MIN_BASE) & ~rep["rupture"]]
    out = []
    for sens, n, sign in (("hausse", n_up, 1), ("baisse", n_down, -1)):
        hit = g[g["reel"] * sign > WAVE]
        cnt = (hit.groupby(["flavor_id", "origine"]).size().rename("n").reset_index()
               .sort_values(["n", "origine"], ascending=[False, False]).drop_duplicates("flavor_id").head(n))
        for t in cnt.itertuples():
            in_wave = set(hit[(hit["flavor_id"] == t.flavor_id) & (hit["origine"] == t.origine)]["geo"])
            a = rep[(rep["flavor_id"] == t.flavor_id) & (rep["origine"] == t.origine) & (rep["fenetre"] == "3 mois")]
            d = a[a["direction"].notna()]
            seen = d[(d["direction"] == sens) & d["geo"].isin(in_wave)]
            out.append({"flavor_id": t.flavor_id, "origine": t.origine, "sens": sens, "pays_en_vague": len(in_wave),
                        "vus_a_l_avance": int(len(seen)), "annoncees": int(len(d)), "justes": int(d["juste"].sum())})
    return out


def _r(x, nd=3):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), nd)


def flavor_file(fid: str, name: str, rep: pd.DataFrame, series: dict, months: pd.DatetimeIndex) -> dict:
    """Courbes en indice (100 = moyenne de la série sur la période affichée) et prévisions rejouées, par pays."""
    curves, prev = {}, {}
    for geo, g in rep[rep["flavor_id"] == fid].groupby("geo"):
        s = series[(geo, fid)].reindex(months)
        scale = float(s.mean())
        if not np.isfinite(scale) or scale <= 0:
            continue
        curves[geo] = [None if not np.isfinite(v) else round(v / scale * 100, 1) for v in s.to_numpy()]
        by = {}
        for r in g.itertuples():
            by.setdefault(r.origine, {})[r.fenetre] = [
                _r(r.prevu), _r(r.bas), _r(r.haut), _r(r.reel), _r(r.base / scale * 100, 2),
                r.direction if isinstance(r.direction, str) else None,
                r.confiance if isinstance(r.direction, str) else None,
                None if not isinstance(r.direction, str) else bool(r.juste), bool(r.dans_fourchette),
                bool(r.rupture)]
        prev[geo] = by
    return {"flavor_id": fid, "nom": name, "debut": months[0].strftime("%Y-%m"),
            "champs": ["prevu", "bas", "haut", "reel", "base", "direction", "confiance", "juste", "dans_fourchette",
                       "rupture"],
            "courbes": curves, "previsions": prev}


def export(out_dir: Path = OUT, names: dict | None = None, rep: pd.DataFrame | None = None,
           series: dict | None = None) -> dict:
    if rep is None or series is None:
        rep, series = replay_all()
    names = names or {}
    last = max(s.index.max() for s in series.values())
    months = pd.date_range(START, last, freq="MS")
    out_dir.mkdir(parents=True, exist_ok=True)
    aromes = {}
    for fid in sorted(rep["flavor_id"].unique()):
        f = flavor_file(fid, names.get(fid, fid), rep, series, months)
        if not f["courbes"]:
            continue
        (out_dir / f"{fid}.json").write_text(json.dumps(f, ensure_ascii=False, separators=(",", ":")),
                                             encoding="utf-8")
        aromes[fid] = {"nom": f["nom"], "pays": sorted(f["courbes"])}
    origins = sorted(rep["origine"].unique())
    index = {"methode": "test 2019-2025 rejoué avec la règle publiée (poids, fourchette, confiance, cohérence) ; "
                        "données jusqu'à chaque origine seulement",
             "regle_vagues": f"dates où le plus de pays (hors monde) ont connu une hausse ou une baisse réelle de plus "
                             f"de {WAVE:.0%} à 3 mois (volume suffisant, séries tombées à zéro exclues) ; choisies sur la "
                             "réalité seule, ratés compris",
             "origines": origins, "donnees_jusqu_a": last.strftime("%Y-%m"),
             "global": score(rep), "par_origine": {o: score(rep[rep["origine"] == o]) for o in origins},
             "vagues": [{**v, "nom": names.get(v["flavor_id"], v["flavor_id"])} for v in waves(rep)],
             "aromes": aromes}
    (out_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return index
