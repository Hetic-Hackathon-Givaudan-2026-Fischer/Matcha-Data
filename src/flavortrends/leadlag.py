"""Qui précède qui ? Recherches Google -> lancements de produits / commerce international.

Méthode (pour ne pas se tromper) :
1. séries MENSUELLES par (pays, arôme) ; on compare des CROISSANCES sur 12 mois (log(x_t / x_t-12), après
   lissage sur 3 mois) : on retire ainsi la saison et les différences de niveau ;
2. corrélation entre la croissance des recherches au mois t et celle des lancements au mois t + d, pour
   d de -12 à +12 mois ; moyenne sur toutes les séries (transformation de Fisher, pondérée par la longueur) ;
   d > 0 au maximum = les recherches PRÉCÈDENT les lancements de d mois ;
3. comparaison au HASARD : les recherches d'un arôme avec les lancements d'un AUTRE arôme du même pays
   (même période, mêmes tendances générales) ; l'écart au hasard est le vrai signal.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LAGS = range(-12, 13)
MIN_MONTHS = 36


def yoy_growth(s: pd.Series, eps: float | None = None) -> pd.Series:
    """Croissance sur 12 mois d'une série mensuelle lissée sur 3 mois."""
    s = s.astype(float).sort_index().rolling(3, min_periods=3).mean()
    eps = eps if eps is not None else max(float(s[s > 0].quantile(0.1)) if (s > 0).any() else 1.0, 1e-6)
    return np.log((s + eps) / (s.shift(12) + eps)).dropna()


def lagged_corr(a: pd.Series, b: pd.Series, lag: int) -> tuple[float, int]:
    """Corrélation entre a(t) et b(t + lag) sur la période commune."""
    b2 = b.copy()
    b2.index = b2.index - pd.DateOffset(months=lag)
    j = pd.concat([a, b2], axis=1, join="inner").dropna()
    if len(j) < MIN_MONTHS or j.iloc[:, 0].std() == 0 or j.iloc[:, 1].std() == 0:
        return np.nan, len(j)
    return float(np.corrcoef(j.iloc[:, 0], j.iloc[:, 1])[0, 1]), len(j)


def pooled_curve(pairs: list[tuple[pd.Series, pd.Series]]) -> pd.DataFrame:
    """Corrélation moyenne (Fisher, pondérée) à chaque décalage, sur toutes les paires (recherches, cible)."""
    rows = []
    for lag in LAGS:
        z, w = [], []
        for a, b in pairs:
            r, n = lagged_corr(a, b, lag)
            if not np.isnan(r):
                z.append(np.arctanh(np.clip(r, -0.999, 0.999)))
                w.append(n - 3)
        rows.append({"lag_months": lag, "r": float(np.tanh(np.average(z, weights=w))) if z else np.nan,
                     "n_pairs": len(z)})
    return pd.DataFrame(rows)


def analyse(search: dict[tuple[str, str], pd.Series], target: dict[tuple[str, str], pd.Series],
            n_random: int = 3, seed: int = 0) -> dict:
    """search, target : {(pays, arôme): série mensuelle}. Renvoie la courbe réelle, la courbe au hasard et le résumé."""
    rng = np.random.default_rng(seed)
    gs = {k: yoy_growth(v) for k, v in search.items()}
    gt = {k: yoy_growth(v) for k, v in target.items()}
    keys = [k for k in gs if k in gt and len(gs[k]) >= MIN_MONTHS and len(gt[k]) >= MIN_MONTHS]
    real = pooled_curve([(gs[k], gt[k]) for k in keys])
    by_country: dict[str, list] = {}
    for c, f in keys:
        by_country.setdefault(c, []).append(f)
    rand_pairs = []
    for _ in range(n_random):
        for c, fl in by_country.items():
            if len(fl) < 2:
                continue
            perm = list(rng.permutation(fl))
            while any(a == b for a, b in zip(fl, perm)):
                perm = list(rng.permutation(fl))
            rand_pairs += [(gs[(c, a)], gt[(c, b)]) for a, b in zip(fl, perm)]
    rand = pooled_curve(rand_pairs) if rand_pairs else real.assign(r=np.nan)
    curve = real.merge(rand[["lag_months", "r"]].rename(columns={"r": "r_hasard"}), on="lag_months")
    curve["ecart"] = curve["r"] - curve["r_hasard"]
    best = curve.loc[curve["ecart"].idxmax()] if curve["ecart"].notna().any() else None
    return {
        "paires": len(keys), "pays": sorted(by_country),
        "meilleur_decalage_mois": None if best is None else int(best["lag_months"]),
        "r_au_meilleur_decalage": None if best is None else round(float(best["r"]), 3),
        "r_hasard_au_meilleur_decalage": None if best is None else round(float(best["r_hasard"]), 3),
        "r_simultane": round(float(curve.loc[curve["lag_months"] == 0, "r"].iloc[0]), 3) if len(curve) else None,
        "courbe": curve.round(4).to_dict(orient="records"),
    }


def monthly(s: pd.Series) -> pd.Series:
    """Série datée (hebdomadaire ou mensuelle) -> moyenne par mois (index = 1er du mois)."""
    s = s.copy()
    s.index = pd.to_datetime(s.index).to_period("M").to_timestamp()
    return s.groupby(level=0).mean()
