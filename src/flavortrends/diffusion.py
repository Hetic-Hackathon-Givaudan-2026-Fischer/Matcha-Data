"""Jour 4 : diffusion des tendances entre pays. Quand un arôme monte dans un pays A, monte-t-il ensuite dans un pays B ?

Méthode (sans donnée future) :
1. séries mensuelles Google Trends 2004-2026 par (pays, arôme) -> croissance sur 12 mois, lissée sur 3 mois
   (log(m3_t / m3_t-12)) : on compare des DYNAMIQUES, pas des niveaux (non comparables entre pays) ;
2. pour chaque paire de pays (A, B) : corrélation moyenne, sur tous les arômes, entre la croissance de A au mois t et
   celle de B au mois t + d (d de -12 à +12) ; comparée au HASARD (A sur un arôme, B sur un AUTRE arôme) qui capte
   les modes générales (tous les arômes montent en même temps) ; l'avance retenue est le décalage où l'écart au
   hasard est maximal ;
3. décollages : pour chaque (arôme, pays), premier mois où la croissance sur 12 mois dépasse +50 % pendant 3 mois avec
   un niveau suffisant ; on compare les dates de décollage d'un même arôme entre pays ;
4. utilité : les paires « meneur -> suiveur » sont repérées sur 2004-2018, puis testées sur 2019-2025 : quand le
   meneur décolle, le suiveur décolle-t-il dans les 12 mois, plus souvent que d'habitude ?
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LAGS = np.arange(-12, 13)
MIN_LEVEL = 5.0
TAKEOFF = 0.50          # décollage : croissance sur 12 mois ≥ +50 % ...
TAKEOFF_MONTHS = 3      # ... pendant 3 mois de suite


def growth_panel(trends_all: pd.DataFrame, exclude=("WORLD",)) -> tuple[dict, pd.DatetimeIndex]:
    """{(pays, arôme): croissance sur 12 mois (lissée 3 mois)} sur un calendrier mensuel commun ; NaN si niveau < 5."""
    months = pd.date_range(trends_all["date"].min(), trends_all["date"].max(), freq="MS")
    out = {}
    for (g, f), sub in trends_all[~trends_all["geo"].isin(exclude)].groupby(["geo", "flavor_id"]):
        s = sub.set_index("date")["value"].astype(float).reindex(months)
        m3 = s.rolling(3, min_periods=3).mean()
        gr = np.log((m3 + 1) / (m3.shift(12) + 1))
        gr[m3 < MIN_LEVEL] = np.nan
        if gr.notna().sum() >= 48:
            out[(g, f)] = gr.to_numpy()
    return out, months


def _corr_at_lags(a: np.ndarray, b: np.ndarray, min_n: int = 36) -> np.ndarray:
    """Corrélation entre a(t) et b(t + d) pour chaque décalage d de LAGS (NaN si trop peu de mois communs)."""
    out = np.full(len(LAGS), np.nan)
    n = len(a)
    for k, d in enumerate(LAGS):
        x, y = (a[:n - d], b[d:]) if d >= 0 else (a[-d:], b[:n + d])
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.sum() >= min_n and x[ok].std() > 0 and y[ok].std() > 0:
            out[k] = np.corrcoef(x[ok], y[ok])[0, 1]
    return out


def pair_lead(panel: dict, a: str, b: str, rng: np.random.Generator, n_random: int = 3,
              t_slice: slice = slice(None)) -> dict | None:
    """Avance de A sur B (en mois, > 0 = A en avance) : décalage où la corrélation moyenne dépasse le plus le hasard."""
    flavors = sorted({f for g, f in panel if g == a} & {f for g, f in panel if g == b})
    if len(flavors) < 10:
        return None
    real = np.array([_corr_at_lags(panel[(a, f)][t_slice], panel[(b, f)][t_slice]) for f in flavors])
    rand = []
    for _ in range(n_random):
        perm = rng.permutation(flavors)
        while any(x == y for x, y in zip(flavors, perm)):
            perm = rng.permutation(flavors)
        rand.append([_corr_at_lags(panel[(a, f)][t_slice], panel[(b, g)][t_slice]) for f, g in zip(flavors, perm)])
    r_mean, h_mean = np.nanmean(real, axis=0), np.nanmean(np.vstack(rand), axis=0)
    gap = r_mean - h_mean
    if np.isnan(gap).all():
        return None
    k = int(np.nanargmax(gap))
    return {"a": a, "b": b, "aromes": len(flavors), "avance_mois": int(LAGS[k]), "r": float(r_mean[k]),
            "r_hasard": float(h_mean[k]), "ecart": float(gap[k]), "r_simultane": float(r_mean[LAGS == 0][0])}


def lead_matrix(panel: dict, t_slice: slice = slice(None), seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    geos = sorted({g for g, _ in panel})
    rows = []
    for i, a in enumerate(geos):
        for b in geos[i + 1:]:
            r = pair_lead(panel, a, b, rng, t_slice=t_slice)
            if r:
                rows.append(r)
    return pd.DataFrame(rows)


def takeoffs(panel: dict, months: pd.DatetimeIndex) -> pd.DataFrame:
    """Dates de décollage (premier mois d'une période de 3 mois à ≥ +50 % sur un an, après au moins 12 mois calmes)."""
    rows = []
    for (g, f), gr in panel.items():
        up = np.nan_to_num(gr, nan=-9) >= np.log1p(TAKEOFF)
        last = -99
        for t in range(len(up) - TAKEOFF_MONTHS + 1):
            if up[t:t + TAKEOFF_MONTHS].all() and t - last > 12 and not up[max(0, t - 12):t].any():
                rows.append({"geo": g, "flavor_id": f, "month": months[t]})
                last = t
    return pd.DataFrame(rows)


def follow_rate(take: pd.DataFrame, leader: str, follower: str, start: str, end: str, window: int = 12) -> dict:
    """Quand le meneur décolle entre start et end, part des cas où le suiveur décolle dans les `window` mois suivants,
    comparée au taux de base (le suiveur décolle dans une fenêtre de `window` mois prise au hasard sur la période)."""
    t = take[(take["month"] >= start) & (take["month"] <= end)]
    lead = t[t["geo"] == leader]
    fol = take[take["geo"] == follower]
    hits = n = 0
    for r in lead.itertuples():
        f = fol[(fol["flavor_id"] == r.flavor_id) & (fol["month"] > r.month)
                & (fol["month"] <= r.month + pd.DateOffset(months=window))]
        n += 1
        hits += bool(len(f))
    span_months = (pd.Timestamp(end).year - pd.Timestamp(start).year) * 12 + 12
    n_flav = take["flavor_id"].nunique()
    base = min(1.0, len(fol[(fol["month"] >= start) & (fol["month"] <= end)]) / max(n_flav, 1) * window / span_months)
    return {"meneur": leader, "suiveur": follower, "decollages_meneur": n,
            "suivis_12_mois": round(hits / n, 3) if n else None, "taux_de_base": round(base, 3)}


def leader_pairs(lead: pd.DataFrame, min_gap: float = 0.03) -> pd.DataFrame:
    """Paires orientées meneur -> suiveur à partir de la carte des avances (écart au hasard ≥ min_gap)."""
    sig = lead[(lead["avance_mois"] != 0) & (lead["ecart"] >= min_gap)].copy()
    sig["meneur"] = np.where(sig["avance_mois"] > 0, sig["a"], sig["b"])
    sig["suiveur"] = np.where(sig["avance_mois"] > 0, sig["b"], sig["a"])
    sig["avance"] = sig["avance_mois"].abs()
    return sig[["meneur", "suiveur", "avance", "r", "r_hasard", "ecart", "aromes"]]


def radar(take: pd.DataFrame, pairs: pd.DataFrame, rates: pd.DataFrame, latest: pd.Timestamp,
          recent_months: int = 6) -> pd.DataFrame:
    """Arômes qui ont décollé récemment dans un pays meneur mais PAS encore dans ses suiveurs : à surveiller.
    `rates` : fiabilité mesurée de chaque paire (suivi dans les 12 mois vs taux de base, sur 2019-2025)."""
    recent = take[take["month"] > latest - pd.DateOffset(months=recent_months)]
    rows = []
    for r in recent.itertuples():
        for p in pairs[pairs["meneur"] == r.geo].itertuples():
            already = take[(take["geo"] == p.suiveur) & (take["flavor_id"] == r.flavor_id)
                           & (take["month"] >= r.month - pd.DateOffset(months=12))]
            if len(already):
                continue
            rt = rates[(rates["meneur"] == p.meneur) & (rates["suiveur"] == p.suiveur)]
            rows.append({"flavor_id": r.flavor_id, "decollage": r.geo, "date_decollage": r.month,
                         "a_surveiller": p.suiveur, "avance_typique_mois": int(p.avance),
                         "suivi_12_mois_mesure": float(rt["suivi"].iloc[0]) if len(rt) else None,
                         "taux_de_base": float(rt["base"].iloc[0]) if len(rt) else None})
    out = pd.DataFrame(rows)
    if len(out):
        out["gain"] = out["suivi_12_mois_mesure"] / out["taux_de_base"]
        out = out.sort_values(["suivi_12_mois_mesure", "gain", "date_decollage"], ascending=[False, False, False])
    return out
