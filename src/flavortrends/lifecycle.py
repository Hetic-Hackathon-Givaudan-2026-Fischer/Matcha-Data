"""Cycle de vie des arômes : où en est chaque arôme, pays par pays, mois par mois depuis 2007.

Règles fixées À L'AVANCE (seuils ronds, jamais réglés sur le test), calculées avec le seul passé connu à chaque mois,
sur la moyenne des 12 derniers mois (m12, sans saison) :
- décollage  : m12 au moins ×3 en 3 ans et à au moins 80 % de son plus haut historique ;
- croissance : m12 au moins ×1,3 en 3 ans et à au moins 80 % de son plus haut ;
- maturité   : à au moins 70 % de son plus haut, sans recul de plus de 20 % en 3 ans ;
- reprise    : sous 70 % de son plus haut mais en hausse d'au moins 10 % sur un an ;
- déclin     : tout le reste (sous son plus haut, sans reprise).
Volume trop faible (m12 < 3 sur l'échelle Google) ou moins de 4 ans d'historique : pas d'étape.

Ce que l'étape vaut, MESURÉ (pays seulement, mise au point 2008-2018 puis test unique 2019-2025) : elle ne prévoit
presque pas la direction de l'année suivante (proche du taux de base), mais elle mesure le RISQUE : chute de plus de
20 % l'année suivante bien plus fréquente en décollage ou en déclin qu'en maturité. C'est une description, pas une
prévision. Aucun niveau Google n'est publié : seulement les étapes.

Limite : les séries Google sont normalisées par lots de mots-clés ; le seuil de volume (MIN_LEVEL) dépend donc du
lot. Les dates où un arôme devient mesurable ne sont pas comparables entre pays et ne sont pas publiées.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import ROOT

OUT = ROOT / "observatoire" / "data" / "cycle.json"
MIN_LEVEL = 3.0
STAGES = {"d": "décollage", "c": "croissance", "m": "maturité", "r": "reprise", "x": "déclin"}
NONE = "."
TEST_START = "2019-01-01"
RULES = {"décollage": "recherches (moyenne sur 12 mois) au moins ×3 en 3 ans, à au moins 80 % de leur plus haut",
         "croissance": "au moins ×1,3 en 3 ans, à au moins 80 % de leur plus haut",
         "maturité": "à au moins 70 % de leur plus haut, sans recul de plus de 20 % en 3 ans",
         "reprise": "sous 70 % de leur plus haut, mais en hausse d'au moins 10 % sur un an",
         "déclin": "sous leur plus haut, sans reprise"}


def stage(m12: float, m12_1y: float, m12_3y: float, peak: float) -> str:
    """Code de l'étape (voir STAGES) ou NONE, à partir de valeurs connues à ce mois-là."""
    if not (np.isfinite(m12) and np.isfinite(m12_3y) and np.isfinite(peak)) or m12 < MIN_LEVEL or peak <= 0:
        return NONE
    rp = m12 / peak
    g1 = m12 / max(m12_1y, 0.5) if np.isfinite(m12_1y) else np.nan
    g3 = m12 / max(m12_3y, 0.5)
    if g3 >= 3 and rp >= 0.8:
        return "d"
    if g3 >= 1.3 and rp >= 0.8:
        return "c"
    if rp >= 0.7 and g3 >= 0.8:
        return "m"
    if rp < 0.7 and np.isfinite(g1) and g1 >= 1.1:
        return "r"
    return "x"


def series_codes(values: np.ndarray) -> tuple[str, np.ndarray]:
    """Une lettre par mois (étape) et m12, pour une série mensuelle complète (NaN = mois manquant)."""
    m12 = pd.Series(values, dtype=float).rolling(12, min_periods=12).mean().to_numpy()
    peak = pd.Series(m12).cummax().to_numpy()            # plus haut connu À CE MOIS-LÀ (rien du futur)
    codes = []
    for i in range(len(m12)):
        codes.append(stage(m12[i], m12[i - 12] if i >= 12 else np.nan, m12[i - 36] if i >= 36 else np.nan, peak[i]))
    return "".join(codes), m12


def build(trends: pd.DataFrame) -> tuple[dict, pd.DataFrame, pd.DatetimeIndex]:
    """{arôme: {pays: codes}} et la table d'évaluation (étape en janvier / juillet, évolution de m12 un an après)."""
    months = pd.date_range("2004-01-01", trends["date"].max(), freq="MS")
    codes, rows = {}, []
    for (g, f), sub in trends.groupby(["geo", "flavor_id"]):
        s = sub.drop_duplicates("date", keep="last").set_index("date")["value"].astype(float).reindex(months)
        c, m12 = series_codes(s.to_numpy())
        if set(c) == {NONE}:
            continue
        codes.setdefault(f, {})[g] = c
        if g == "WORLD":
            continue
        for i in range(36, len(months) - 12):
            if months[i].month in (1, 7) and c[i] != NONE and months[i] >= pd.Timestamp("2008-01-01"):
                rows.append({"geo": g, "flavor_id": f, "mois": months[i], "etape": c[i],
                             "suite": m12[i + 12] / m12[i] - 1})
    return codes, pd.DataFrame(rows), months


def evidence(ev: pd.DataFrame) -> dict:
    """Par période et par étape : part en hausse l'année suivante, médiane, part de chutes de plus de 20 %."""
    out = {}
    for name, g in (("mise_au_point_2008_2018", ev[ev["mois"] < TEST_START]), ("test_2019_2025", ev[ev["mois"] >= TEST_START])):
        g = g[np.isfinite(g["suite"])]
        res = {"tous": _stats(g)}
        for k, lab in STAGES.items():
            res[lab] = _stats(g[g["etape"] == k])
        out[name] = res
    return out


def _stats(g: pd.DataFrame) -> dict:
    if not len(g):
        return {"cas": 0}
    return {"cas": int(len(g)), "hausse_an_suivant": round(float((g["suite"] > 0).mean()), 3),
            "mediane": round(float(g["suite"].median()), 3), "chute_20": round(float((g["suite"] < -0.2).mean()), 3)}


def export(out: Path = OUT, names: dict | None = None, trends: pd.DataFrame | None = None) -> dict:
    from . import history as h
    trends = trends if trends is not None else pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet")
    codes, ev, months = build(trends)
    names = names or {}
    res = {"debut": months[0].strftime("%Y-%m"), "fin": months[-1].strftime("%Y-%m"), "etapes": STAGES,
           "regles": RULES,
           "preuves": evidence(ev),
           "aromes": {f: {"nom": names.get(f, f), "codes": c}
                      for f, c in sorted(codes.items())}}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return res
