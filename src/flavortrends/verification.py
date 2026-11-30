"""Vérification en conditions réelles : les prévisions faites APRÈS le test (fin janvier et fin juillet, depuis 2026),
comparées à la réalité dès que les mois prévus sont connus.

Rien n'est réglé ici : poids, fourchette, seuils de confiance et contrôle de cohérence sont ceux publiés (choisis sur
2012-2018, testés une fois sur 2019-2025). Chronos-Bolt, publié fin 2024, n'a vu aucun de ces mois. Chaque fenêtre
(3 mois, 6 mois) n'est comptée qu'une fois entièrement observée : la mesure s'enrichit chaque mois, et passera à 2027
toute seule. Le test 2019-2025 est recalculé de la même façon, pour comparer à l'identique.

Limite : Google Trends renormalise toute la série à chaque collecte ; l'historique « connu » à une date est celui de la
collecte actuelle, coupé à cette date (même convention que le test 2019-2025).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import casestudy as cs
from . import forecast as fc
from .config import ROOT

OUT = ROOT / "data" / "sample" / "forecast" / "verification.json"
FIRST_ORIGIN = "2026-01-01"          # première origine après le test 2019-2025 (origines de janvier et de juillet)
WINDOWS = ("3 mois", "6 mois")       # à 12 mois, le système n'annonce jamais de direction


def origins_after_test(last_month: pd.Timestamp) -> pd.DatetimeIndex:
    """Janvier et juillet depuis 2026, tant qu'au moins la fenêtre à 3 mois est entièrement observée."""
    o = pd.date_range(FIRST_ORIGIN, last_month, freq="6MS")
    return o[o + pd.DateOffset(months=3) <= last_month]


def jobs(series: dict, origins: pd.DatetimeIndex) -> list[dict]:
    """Comme forecast.jobs, mais la réalité peut être partielle (NaN pour les mois pas encore connus)."""
    out = []
    for (g, f), s in series.items():
        for o in origins:
            if o not in s.index:
                continue
            t = s.index.get_loc(o)
            if t < 48 or t + 3 >= len(s):
                continue
            y = s.to_numpy()[:t + 1]                    # rien après l'origine
            if y[-36:].mean() < fc.MIN_LEVEL:
                continue
            scale = np.mean(np.abs(y[12:] - y[:-12]))
            if scale <= 0:
                continue
            act = np.full(fc.H, np.nan)
            later = s.to_numpy()[t + 1:t + 1 + fc.H]
            act[:len(later)] = later
            out.append({"geo": g, "flavor_id": f, "origin": o, "y": y, "actual": act, "scale": scale})
    return out


def backtest_rows(js: list[dict], stats: list[tuple], chronos_q: np.ndarray) -> pd.DataFrame:
    """Même format que le rejeu du passé (forecast.run) ; seules les fenêtres entièrement observées sont gardées."""
    names = ["dernier mois", "comme l'an dernier", "moyenne 12 mois", "lissage exponentiel", "theta"]
    rows = []
    for k, j in enumerate(js):
        preds = dict(zip(names, stats[k]))
        preds["chronos"] = chronos_q[k, :, 1]
        preds["combinaison"] = np.median(np.stack([preds["lissage exponentiel"], preds["theta"], preds["chronos"]]), axis=0)
        for w, (a, b) in fc.WINDOWS.items():
            act = j["actual"][a - 1:b]
            if np.isnan(act).any():
                continue
            for m in fc.MODELS:
                p = float(preds[m][a - 1:b].mean())
                row = {"geo": j["geo"], "flavor_id": j["flavor_id"], "origin": j["origin"], "methode": m, "fenetre": w,
                       "prevu": p, "reel": float(act.mean()), "base12": float(j["y"][-12:].mean()),
                       "erreur_relative": abs(p - act.mean()) / j["scale"]}
                if m == "chronos":
                    row["bas"], row["haut"] = chronos_q[k, a - 1:b, 0].mean(), chronos_q[k, a - 1:b, 2].mean()
                rows.append(row)
    return pd.DataFrame(rows)


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """Intervalle de confiance à 95 % d'une proportion (Wilson) : honnête même avec peu de cas."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 3), round(c + h, 3)]


def summarize(rep: pd.DataFrame) -> dict:
    """Par fenêtre : directions annoncées et justes (avec IC 95 %), par niveau de confiance, fourchette, erreur."""
    out = {}
    for w in WINDOWS:
        g = rep[rep["fenetre"] == w]
        if not len(g):
            continue
        d = g[g["direction"].notna()]
        k = int(d["juste"].sum())
        err, naive = float((g["prevu"] - g["reel"]).abs().mean()), float((g["comme_l_an_dernier"] - g["reel"]).abs().mean())
        out[w] = {"previsions": int(len(g)), "annoncees": int(len(d)), "justes": k,
                  "taux": round(k / len(d), 3) if len(d) else None, "ic95": wilson(k, len(d)),
                  "par_confiance": {c: {"annoncees": int(len(x)), "justes": int(x["juste"].sum()),
                                        "taux": round(float(x["juste"].mean()), 3)} for c, x in d.groupby("confiance")},
                  "dans_fourchette_80": round(float(g["dans_fourchette"].mean()), 3),
                  "erreur_points": round(err * 100, 1), "erreur_comme_l_an_dernier_points": round(naive * 100, 1),
                  "erreur_en_moins": round(1 - err / naive, 3) if naive > 0 else None}
    return out


def months_checked(rep: pd.DataFrame) -> list[str]:
    """Premier et dernier mois réellement vérifiés (fenêtres observées)."""
    spans = []
    for o, w in rep[["origine", "fenetre"]].drop_duplicates().itertuples(index=False):
        a, b = fc.WINDOWS[w]
        start = pd.Timestamp(o + "-01")
        spans += [start + pd.DateOffset(months=a), start + pd.DateOffset(months=b)]
    return [min(spans).strftime("%Y-%m"), max(spans).strftime("%Y-%m")] if spans else []


def run(write: bool = True, on_progress=print) -> dict:
    from joblib import Parallel, delayed

    from . import foundation, history as h, timemachine as tm
    trends = pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet")
    series = fc.load_series(trends)
    last = max(s.index.max() for s in series.values())
    origins = origins_after_test(last)
    js = jobs(series, origins)
    on_progress(f"{len(js)} prévisions faites après le test ({', '.join(o.strftime('%Y-%m') for o in origins)}) : "
                "méthodes statistiques…")
    stats = Parallel(n_jobs=-1, batch_size=64)(delayed(fc._stat_methods)(j["y"]) for j in js)
    on_progress("Chronos…")
    q = fc.chronos_batch([j["y"] for j in js], foundation.load_pipeline())
    weights, k, table = cs.load_rule()
    rep = tm.coherent(cs.replay(backtest_rows(js, stats, q), series, weights, k, table))
    on_progress("même calcul sur le test 2019-2025, pour comparer…")
    rep_test, _ = tm.replay_all(trends)
    res = {"regle": "prévisions faites après le test (fin janvier et fin juillet), avec la règle publiée et les seules "
                    "données connues à chaque date ; une fenêtre n'est comptée qu'une fois entièrement observée",
           "donnees_jusqu_a": last.strftime("%Y-%m"),
           "origines": sorted(rep["origine"].unique().tolist()) if len(rep) else [],
           "mois_verifies": months_checked(rep) if len(rep) else [],
           "apres_test": summarize(rep) if len(rep) else {},
           "par_origine": {o: summarize(g) for o, g in rep.groupby("origine")} if len(rep) else {},
           "test_2019_2025": summarize(rep_test)}
    if write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    return res


def load(path: Path = OUT) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
