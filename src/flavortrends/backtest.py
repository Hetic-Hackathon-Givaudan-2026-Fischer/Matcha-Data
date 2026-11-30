"""Backtest : le modèle aurait-il vu venir les tendances passées, et combien de temps à l'avance ?

On rejoue l'histoire semaine par semaine, en n'utilisant à chaque date QUE les données connues à cette date.

- Alerte : la règle de détection des cas de référence (spike2) est vraie à la semaine t, c'est-à-dire
  recherches des 13 dernières semaines ≥ +20 % vs les 13 précédentes ET ≥ +20 % vs l'an dernier.
- Épisode : une suite d'alertes (une pause de moins de 13 semaines ne coupe pas l'épisode).
  Première alerte = date à laquelle on « repère » la hausse.
- Pic de l'épisode : la valeur maximale dans les 52 semaines qui suivent la première alerte.
- Avance : nombre de semaines entre la première alerte et ce pic.
- Gros pics manqués : un gros pic (≥ 1,5 × la médiane de l'année précédente, sommet local sur ±13 semaines,
  et ≥ +20 % au-dessus du pic de la même saison l'an dernier : pas un simple pic saisonnier)
  sans aucune alerte dans les 52 semaines avant lui.
- Comparaison au HASARD (indispensable : une courbe bruitée « monte » presque toujours dans l'année) :
  * gros pics : même nombre d'alertes placées au hasard dans la même série (20 tirages) ;
  * gain futur : niveau 3 à 6 mois après l'alerte vs les 13 semaines avant, comparé à toutes les semaines.
- Verdict V2 à la première alerte : durable ou buzz, comparé à ce qui s'est vraiment passé un an après
  (même étiquette que les cas de référence). Le modèle qui juge un arôme n'a jamais vu cet arôme
  (entraîné sur les cas des AUTRES arômes).
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import spike2

log = logging.getLogger(__name__)

EPISODE_GAP = 13      # semaines sans alerte qui séparent deux épisodes
HORIZON = 52          # le pic est cherché dans l'année qui suit la première alerte
BIG_PEAK = 1.5        # gros pic : ≥ 1,5 × la médiane des 52 semaines précédentes
PEAK_WINDOW = 13      # sommet local sur ±13 semaines


def alert_at(v: np.ndarray, i: int) -> bool:
    """Règle de détection à la position i (données [0, i) uniquement)."""
    if i < 65:
        return False
    pre13, prev13, year_ago = v[i - 13:i], v[i - 26:i - 13], v[i - 65:i - 52]
    if pre13.mean() < spike2.MIN_LEVEL or prev13.mean() <= 0 or year_ago.mean() <= 0:
        return False
    return bool(pre13.mean() / prev13.mean() - 1 >= spike2.RISE_THRESHOLD
            and pre13.mean() / year_ago.mean() - 1 >= spike2.YOY_THRESHOLD)


def episodes(s: pd.Series) -> list[dict]:
    """Épisodes de hausse d'une série hebdomadaire : première alerte, pic dans l'année suivante, avance."""
    v = s.to_numpy(dtype=float)
    alerts = [i for i in range(65, len(v) + 1) if alert_at(v, i)]
    out, start, last = [], None, None
    for i in alerts + [None]:
        if i is not None and last is not None and i - last <= EPISODE_GAP:
            last = i
            continue
        if start is not None:
            window = v[start - 1:min(len(v), start - 1 + HORIZON)]
            peak = start - 1 + int(np.argmax(window))
            out.append({
                "first_alert": s.index[start - 1], "last_alert": s.index[last - 1],
                "peak": s.index[peak], "lead_weeks": int(peak - (start - 1)),
                "alert_level": float(v[start - 1]), "peak_level": float(v[peak]),
                "complete": start - 1 + HORIZON <= len(v),   # on a vu toute l'année qui suit
                "pos": start,
            })
        start = last = i
    return out


def big_peaks(s: pd.Series) -> list[int]:
    v = s.to_numpy(dtype=float)
    out = []
    for i in range(65, len(v) - PEAK_WINDOW):
        lo, hi = max(0, i - PEAK_WINDOW), i + PEAK_WINDOW + 1
        base = np.median(v[i - 52:i])
        last_year = v[i - 56:i - 47].max()          # même saison l'an dernier (±4 semaines)
        if (v[i] >= spike2.MIN_LEVEL * 2 and base > 0 and v[i] >= BIG_PEAK * base and v[i] == v[lo:hi].max()
                and v[i] >= (1 + spike2.YOY_THRESHOLD) * last_year):   # pas un simple pic saisonnier
            if not out or i - out[-1] > PEAK_WINDOW:
                out.append(i)
    return out


@dataclass
class BacktestResult:
    episodes: pd.DataFrame
    peaks: pd.DataFrame
    summary: dict


def future_gain(v: np.ndarray, i: int) -> float | None:
    """Niveau moyen 3 à 6 mois après la position i, comparé aux 13 semaines avant i."""
    if i < 13 or i + 26 > len(v) or v[i - 13:i].mean() <= 0:
        return None
    return float(v[i + 13:i + 26].mean() / v[i - 13:i].mean() - 1)


def run(series: dict[tuple[str, str], pd.Series], added: dict | None = None, n_random: int = 20,
        seed: int = 0) -> BacktestResult:
    """series : {(zone, arôme): série hebdomadaire}. added : dates d'ajout des produits (facultatif)."""
    added = added or {}
    rng = np.random.default_rng(seed)
    ep_rows, peak_rows, random_gains, random_caught = [], [], [], 0.0
    for (geo, fid), s in series.items():
        s = s.dropna().sort_index()
        if len(s) < 80:
            continue
        v = s.to_numpy(dtype=float)
        eps = episodes(s)
        valid = [i for i in range(65, len(v) - 26) if v[i - 13:i].mean() >= spike2.MIN_LEVEL]
        random_gains += [g for g in (future_gain(v, i) for i in valid) if g is not None]
        for e in eps:
            e["future_gain"] = future_gain(v, e["pos"])
        for e in eps:
            f = spike2.features_at(s, e["pos"], None, added.get(fid, []))
            label = None
            if f and e["pos"] + HORIZON <= len(s):
                post = s.to_numpy(dtype=float)[e["pos"] + 39:e["pos"] + 52].mean()
                before = f["niveau_13s"] / (1 + f["croissance_13s"])
                kept = (post - before) / (f["niveau_13s"] - before) if f["niveau_13s"] > before else np.nan
                label = None if np.isnan(kept) else ("perenne" if kept >= spike2.KEEP_GAIN else "buzz")
            ep_rows.append({"zone": geo, "flavor_id": fid, **{k: v for k, v in e.items() if k != "pos"},
                            "label": label, **({k: f[k] for k in spike2.MODEL_FEATURES} if f else {})})
        alert_pos = [int(s.index.get_loc(e["first_alert"])) for e in eps]
        alert_spans = [(int(s.index.get_loc(e["first_alert"])), int(s.index.get_loc(e["last_alert"]))) for e in eps]
        peaks = big_peaks(s)
        if peaks and alert_pos and valid:
            k = min(len(alert_pos), len(valid))
            random_caught += float(np.mean([
                sum(any(p - HORIZON <= a - 1 <= p for a in rng.choice(valid, size=k, replace=False)) for p in peaks)
                for _ in range(n_random)]))
        for p in peaks:
            caught = [a for a in alert_pos if p - HORIZON <= a <= p]
            during = any(a0 <= p <= a1 + EPISODE_GAP for a0, a1 in alert_spans)
            peak_rows.append({"zone": geo, "flavor_id": fid, "peak": s.index[p], "level": float(s.iloc[p]),
                              "caught_before": bool(caught), "lead_weeks": (p - min(caught)) if caught else None,
                              "caught_during": during})
    ep = pd.DataFrame(ep_rows)
    pk = pd.DataFrame(peak_rows)
    summary = summarize(ep, pk, np.array(random_gains), random_caught)
    if len(ep):
        ep, v2 = v2_at_first_alert(ep)
        summary["v2_first_alert"] = v2
    return BacktestResult(ep, pk, summary)


def v2_at_first_alert(ep: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Verdict V2 dès la première alerte, modèle entraîné sans l'arôme jugé (leave-one-flavor-out)."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import balanced_accuracy_score, recall_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    ep = ep.copy()
    ep["p_durable"] = np.nan
    lab = ep[ep["label"].notna() & ep[spike2.MODEL_FEATURES].notna().all(axis=1)] \
        if set(spike2.MODEL_FEATURES) <= set(ep.columns) else ep.iloc[0:0]
    if len(lab) < 20 or lab["label"].nunique() < 2:
        return ep, {"warning": "pas assez d'épisodes terminés pour évaluer V2"}
    y = (lab["label"] == "perenne").astype(int).to_numpy()
    X = spike2.model_matrix(lab)
    proba = np.full(len(lab), np.nan)
    for fid in lab["flavor_id"].unique():
        test = (lab["flavor_id"] == fid).to_numpy()
        if len(set(y[~test])) < 2:
            continue
        m = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=2000))
        m.fit(X[~test], y[~test])
        proba[test] = m.predict_proba(X[test])[:, 1]
    ok = ~np.isnan(proba)
    pred = (proba[ok] >= 0.5).astype(int)
    ep.loc[lab.index[ok], "p_durable"] = proba[ok]
    spike = (lab["pic_ratio"].to_numpy()[ok] < spike2.V1_SPIKE).astype(int)
    yy = y[ok]
    return ep, {
        "episodes_evalues": int(ok.sum()), "durables": int(yy.sum()), "buzz": int(len(yy) - yy.sum()),
        "v2_balanced_accuracy": round(float(balanced_accuracy_score(yy, pred)), 3),
        "v2_buzz_detectes": round(float(recall_score(1 - yy, 1 - pred, zero_division=0)), 3),
        "v1_balanced_accuracy": round(float(balanced_accuracy_score(yy, spike)), 3),
        "v1_buzz_detectes": round(float(recall_score(1 - yy, 1 - spike, zero_division=0)), 3),
    }


def _q(x: pd.Series, q: float):
    return None if x.empty else float(x.quantile(q))


def summarize(ep: pd.DataFrame, pk: pd.DataFrame, random_gains: np.ndarray | None = None,
              random_caught: float = 0.0) -> dict:
    """Chaque mesure est donnée avec sa valeur « au hasard » : sans elle, le chiffre ne prouve rien."""
    out: dict = {}
    if len(ep):
        g = ep["future_gain"].dropna() if "future_gain" in ep else pd.Series(dtype=float)
        out.update({"episodes": int(len(ep)), "episodes_termines": int(ep["complete"].sum()),
                    "aromes": int(ep["flavor_id"].nunique())})
        if len(g):
            out["gain_3_6_mois_apres_alerte"] = {"mediane": round(float(g.median()), 3),
                                                  "part_en_hausse": round(float((g > 0).mean()), 3)}
        if random_gains is not None and len(random_gains):
            out["gain_3_6_mois_hasard"] = {"mediane": round(float(np.median(random_gains)), 3),
                                           "part_en_hausse": round(float((random_gains > 0).mean()), 3)}
    if len(pk):
        out.update({
            "gros_pics": int(len(pk)),
            "gros_pics_vus_avant": round(float(pk["caught_before"].mean()), 3),
            "gros_pics_vus_avant_hasard": round(random_caught / len(pk), 3),
            "avance_mediane_sur_gros_pics": _q(pk["lead_weeks"].dropna(), .5),
        })
    return out


def series_from_history(df: pd.DataFrame, min_mean: float = 1.0) -> dict[tuple[str, str], pd.Series]:
    """Séries hebdomadaires {(zone, arôme)} depuis data/history/trends_5y.parquet (séries quasi vides exclues)."""
    out = {}
    for (geo, fid), sub in df.groupby(["geo", "flavor_id"]):
        s = sub.set_index("date")["value"].astype(float).sort_index()
        s = s[~s.index.duplicated(keep="last")]
        if s.mean() >= min_mean:
            out[(geo, fid)] = s
    return out


def series_from_wiki(df: pd.DataFrame, min_views: float = 100.0) -> dict[tuple[str, str], pd.Series]:
    """Séries hebdomadaires {(langue, arôme)} depuis data/history/wikipedia_weekly.parquet.

    Les vues Wikipédia baissent partout (moins de visites directes depuis les résumés IA des moteurs) :
    on mesure donc la PART de chaque arôme dans les vues de nos 102 arômes de la même langue, ramenée sur
    0-100. Les articles trop peu lus (< 100 vues par semaine en moyenne) sont exclus : trop de bruit.
    """
    df = df[df["days"] == 7]
    total = df.groupby(["lang", "week"])["views"].sum()
    out = {}
    for (lang, fid), sub in df.groupby(["lang", "flavor_id"]):
        if sub["views"].mean() < min_views:
            continue
        s = sub.set_index("week")["views"].astype(float).sort_index()
        share = s / total.loc[lang].reindex(s.index)
        if share.max() > 0:
            out[(lang, fid)] = (share / share.max() * 100).rename(None)
    return out


def fmt_summary(summary: dict) -> list[str]:
    s = summary
    lines = []
    if s.get("episodes"):
        lines.append(f"Épisodes de hausse repérés : {s['episodes']} sur {s['aromes']} arômes "
                     f"({s['episodes_termines']} avec un an de recul)")
    if s.get("gros_pics"):
        lead = s.get("avance_mediane_sur_gros_pics")
        lines.append(f"Gros pics non saisonniers : {s['gros_pics']}, signalés avant le sommet : "
                     f"{s['gros_pics_vus_avant']:.0%} (hasard : {s['gros_pics_vus_avant_hasard']:.0%})"
                     + (f", avance médiane {lead:.0f} semaines" if lead is not None and not math.isnan(lead) else ""))
    ga, gr = s.get("gain_3_6_mois_apres_alerte"), s.get("gain_3_6_mois_hasard")
    if ga and gr:
        lines.append(f"Niveau 3-6 mois après : après une alerte {ga['mediane']:+.0%} (en hausse {ga['part_en_hausse']:.0%}) | "
                     f"semaine au hasard {gr['mediane']:+.0%} (en hausse {gr['part_en_hausse']:.0%})")
    v2 = s.get("v2_first_alert") or {}
    if "v2_balanced_accuracy" in v2:
        lines.append(f"Verdict dès la première alerte ({v2['episodes_evalues']} épisodes : {v2['durables']} durables, "
                     f"{v2['buzz']} buzz) :")
        lines.append(f"  V2 : précision équilibrée {v2['v2_balanced_accuracy']:.0%}, buzz détectés {v2['v2_buzz_detectes']:.0%}")
        lines.append(f"  V1 : précision équilibrée {v2['v1_balanced_accuracy']:.0%}, buzz détectés {v2['v1_buzz_detectes']:.0%}")
        lines.append("  (hasard : précision équilibrée 50 %)")
    elif v2:
        lines.append(f"Verdict V2 : {v2.get('warning')}")
    return lines
