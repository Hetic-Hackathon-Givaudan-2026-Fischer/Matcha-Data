"""Calendrier des arômes : à quel moment de l'année les recherches culminent, pays par pays.

Profil saisonnier : chaque mois divisé par la moyenne mobile centrée sur 12 mois (la tendance de fond est retirée),
pour chaque année civile complète (moyenne d'au moins 3 sur l'échelle Google) ; profil = médiane de ces rapports sur
les années retenues (100 = mois moyen). La première version divisait par la moyenne de l'année : sur un arôme en forte
croissance (matcha), la tendance se déguisait en « pic de décembre ». Corrigé, puis test refait.
Régularité : corrélation moyenne entre chaque année et le profil des autres années.
Classes fixées À L'AVANCE (seuils ronds) :
- très saisonnier : pic au moins 1,5 fois le creux et régularité d'au moins 0,6 ;
- saisonnier      : pic au moins 1,25 fois le creux et régularité d'au moins 0,4 ;
- peu saisonnier  : le reste.

Ce que vaut le calendrier, MESURÉ (pays seulement) : profil et classe appris sur 2010-2018, puis, pour chaque année
2019-2025, le vrai mois de pic est-il celui du profil (à un mois près) ? Au hasard : 25 % à un mois près.
Le calendrier publié aujourd'hui est appris sur les 8 dernières années complètes. Aucun niveau Google n'est publié :
seulement des indices (100 = mois moyen de l'année).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import ROOT

OUT = ROOT / "observatoire" / "data" / "calendrier.json"
MIN_LEVEL = 3.0
MIN_YEARS = 5
TRAIN, TEST = range(2010, 2019), range(2019, 2026)
CLASSES = ("très saisonnier", "saisonnier", "peu saisonnier")


def year_ratios(sub: pd.DataFrame, years) -> dict[int, np.ndarray]:
    """{année: 12 rapports saisonniers} pour les années complètes avec assez de volume. Rapport = mois / moyenne
    mobile centrée sur 12 mois (la tendance de fond est retirée : un arôme en forte croissance ne doit pas paraître
    culminer en décembre), ramené à une moyenne de 1 sur l'année."""
    out = {}
    for y in years:
        g = sub[sub["y"] == y].sort_values("m")
        r, v = g["ratio"].to_numpy(float), g["value"].to_numpy(float)
        if len(r) == 12 and np.isfinite(r).all() and v.mean() >= MIN_LEVEL and r.mean() > 0:
            out[y] = r / r.mean()
    return out


def profile(ratios: dict[int, np.ndarray]) -> np.ndarray:
    return np.median(np.array(list(ratios.values())), axis=0)


def regularity(ratios: dict[int, np.ndarray]) -> float:
    a = np.array(list(ratios.values()))
    cs = []
    for i in range(len(a)):
        rest = np.median(np.delete(a, i, axis=0), axis=0)
        if a[i].std() > 0 and rest.std() > 0:
            cs.append(np.corrcoef(a[i], rest)[0, 1])
    return float(np.mean(cs)) if cs else float("nan")


def classify(p: np.ndarray, reg: float) -> str:
    amp = p.max() / max(p.min(), 0.05)
    if amp >= 1.5 and reg >= 0.6:
        return CLASSES[0]
    if amp >= 1.25 and reg >= 0.4:
        return CLASSES[1]
    return CLASSES[2]


def circ(a: int, b: int) -> int:
    d = abs(a - b) % 12
    return min(d, 12 - d)


def rise_start(p: np.ndarray) -> int:
    """Premier mois (0-11) de la période au-dessus de la moyenne qui contient le pic."""
    k = int(np.argmax(p))
    for _ in range(11):
        if p[(k - 1) % 12] <= 1:
            break
        k = (k - 1) % 12
    return k


def _frame(trends: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par (pays, arôme, mois) avec le rapport à la moyenne mobile centrée 2×12 (méthode classique)."""
    t = trends.drop_duplicates(["geo", "flavor_id", "date"], keep="last").copy()
    t["date"] = pd.to_datetime(t["date"])
    parts = []
    for _, sub in t.groupby(["geo", "flavor_id"]):
        sub = sub.set_index("date").sort_index()
        full = sub.reindex(pd.date_range(sub.index.min(), sub.index.max(), freq="MS"))
        v = full["value"].astype(float)
        cma = v.rolling(12, min_periods=12).mean().rolling(2, min_periods=2).mean().shift(-6)
        sub = sub.assign(ratio=(v / cma.where(cma > 0)).reindex(sub.index))
        parts.append(sub.reset_index(names="date"))
    t = pd.concat(parts, ignore_index=True)
    t["y"], t["m"] = t["date"].dt.year, t["date"].dt.month
    return t


def evaluate(trends: pd.DataFrame) -> dict:
    """Pic du profil 2010-2018 retrouvé sur chaque année 2019-2025 (exact, à un mois près), par classe."""
    rows = []
    for (g, f), sub in _frame(trends[trends["geo"] != "WORLD"]).groupby(["geo", "flavor_id"]):
        tr = year_ratios(sub, TRAIN)
        if len(tr) < MIN_YEARS:
            continue
        p = profile(tr)
        c, pk = classify(p, regularity(tr)), int(np.argmax(p))
        for v in year_ratios(sub, TEST).values():
            rows.append({"classe": c, "exact": int(np.argmax(v)) == pk, "un_mois": circ(int(np.argmax(v)), pk) <= 1})
    d = pd.DataFrame(rows)
    out = {"annees_test": int(len(d)), "hasard": {"exact": round(1 / 12, 3), "un_mois": 0.25}}
    for c in CLASSES:
        g = d[d["classe"] == c]
        out[c] = {"annees_test": int(len(g)),
                  "pic_exact": round(float(g["exact"].mean()), 3) if len(g) else None,
                  "pic_a_un_mois": round(float(g["un_mois"].mean()), 3) if len(g) else None}
    return out


def current(trends: pd.DataFrame, n_years: int = 8) -> tuple[dict[str, dict[str, dict]], str]:
    """Calendrier publié : profil des n dernières années civiles complètes, par arôme et par pays (monde compris)."""
    t = _frame(trends)
    last_full = int(t.groupby("y")["m"].nunique().loc[lambda s: s == 12].index.max())
    years = range(last_full - n_years + 1, last_full + 1)
    out: dict[str, dict[str, dict]] = {}
    for (g, f), sub in t.groupby(["geo", "flavor_id"]):
        r = year_ratios(sub, years)
        if len(r) < MIN_YEARS:
            continue
        p = profile(r)
        reg = regularity(r)
        out.setdefault(f, {})[g] = {"profil": [int(round(x * 100)) for x in p], "pic": int(np.argmax(p)) + 1,
                                    "creux": int(np.argmin(p)) + 1, "debut_hausse": rise_start(p) + 1,
                                    "classe": classify(p, reg),
                                    "regularite": round(reg, 2) if np.isfinite(reg) else None, "annees": len(r)}
    return out, f"{years.start}-{years.stop - 1}"


def export(out: Path = OUT, names: dict | None = None, trends: pd.DataFrame | None = None) -> dict:
    from . import history as h
    trends = trends if trends is not None else pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet")
    cal, period = current(trends)
    names = names or {}
    res = {"periode": period, "preuves": evaluate(trends),
           "regles": {CLASSES[0]: "pic au moins 1,5 fois le creux, même forme d'une année à l'autre (régularité ≥ 0,6)",
                      CLASSES[1]: "pic au moins 1,25 fois le creux, régularité ≥ 0,4",
                      CLASSES[2]: "pas de saison nette ou d'une année à l'autre différente"},
           "aromes": {f: {"nom": names.get(f, f), "pays": v} for f, v in sorted(cal.items())}}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return res
