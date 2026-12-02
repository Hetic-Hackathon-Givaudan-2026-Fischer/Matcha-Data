"""Modèle de pérennité : durable ou buzz, dès la première alerte, avec plusieurs sources et une validation DANS LE TEMPS.

Différences avec V2 (spike2.py) :
- données : historique MENSUEL de Google Trends depuis 2004 (16 zones) au lieu de 5 ans hebdomadaires ;
  beaucoup plus d'épisodes de hausse, et assez de recul pour tester sur des années jamais vues ;
- variables : forme de la courbe (comme V2) + tendance de fond sur 2 ans, âge de l'arôme, buzz passés,
  DIFFUSION entre pays (combien d'autres pays montent en même temps), Wikipédia, lancements de produits
  (Open Food Facts) et importations (Comtrade) quand ils existent à la date de l'alerte ;
- validation : apprentissage purgé (issues connues avant la date de coupure) sur les alertes AVANT 2019,
  test sur 2019-2025 (le modèle n'a jamais vu ces années), intervalles de confiance par rééchantillonnage
  des arômes (bootstrap).

Règles (mêmes principes que V2, transposés au mois) :
- alerte au mois t : moyenne des 3 derniers mois ≥ +20 % vs les 3 précédents ET ≥ +20 % vs les mêmes mois un an
  avant, avec un niveau ≥ 5/100 ; les alertes à moins de 3 mois d'intervalle forment un seul épisode ;
- étiquette : « durable » si, 10 à 12 mois après la première alerte, l'arôme garde au moins la moitié de son gain ;
- toutes les variables utilisent UNIQUEMENT des données connues au mois de l'alerte.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

RISE, YOY, MIN_LEVEL, KEEP_GAIN = 0.20, 0.20, 5.0, 0.50
EPISODE_GAP = 3                    # mois
SPLIT = pd.Timestamp("2019-01-01")  # apprentissage avant, test à partir de cette date
SHAPE = ["g3", "yoy", "vol12", "peak", "accel"]                    # forme de la courbe (équivalent de V2)
CONTEXT = ["g24", "level", "age_months", "past_episodes"]          # histoire de l'arôme dans le pays
DIFFUSION = ["other_geos_rising", "world_yoy"]                     # les autres pays
SOURCES = ["wiki_yoy", "launch_yoy", "launch_level", "imports_yoy"]  # autres sources (vides avant 2014-2016)
V2_LIKE = ["peak", "vol12", "accel", "g3"]                          # variables de V2
CANDIDATES = ["record", "slope36", "seasonality", "rise_size"]      # testées en validation interne (2005-14 -> 2015-18)
# Choix FIGÉ le 18/11/2026 sur la validation interne, AVANT de regarder le test 2019-2025 :
# forme + niveau + record / pente 3 ans / saisonnalité / taille de la hausse, régression logistique (explicable).
# Les autres sources (Wikipédia, lancements, commerce, diffusion) n'amélioraient pas la validation interne.
FINAL = SHAPE + ["level"] + CANDIDATES
# Benchmark du 18/11/2026 (36 combinaisons : 9 familles de modèles x 4 ensembles de variables, validations internes
# 2005-11 -> 2012-14 et 2005-14 -> 2015-18, JAMAIS le test) : gagnant = extra-trees sur ces variables.
# Réglages (feuilles de 20, 60 % des variables) choisis eux aussi en validation interne.
# Seuil : 0,59 maximisait la validation interne mais NE TENAIT PAS sur 2019-2025 (85 % des buzz repérés, 34 % des
# durables) ; on garde le seuil neutre 0,5 (classes pondérées), le meilleur en validation glissante.
FINAL_KIND = "extratrees"
THRESHOLD = 0.5
ALL = SHAPE + CONTEXT + DIFFUSION + SOURCES
FEATURE_HELP = {
    "g3": "croissance des recherches : 3 derniers mois vs les 3 précédents",
    "yoy": "croissance vs les mêmes 3 mois un an avant (neutralise la saison)",
    "vol12": "irrégularité de la courbe sur 12 mois (écart-type / moyenne)",
    "peak": "pic des 3 derniers mois / moyenne sur 12 mois (forme « coup de buzz »)",
    "accel": "dernier mois / moyenne des 3 derniers mois",
    "g24": "tendance de fond : 12 derniers mois vs les 12 précédents",
    "level": "niveau de recherche (0-100, relatif à la requête)",
    "age_months": "mois depuis que l'arôme dépasse 5/100 dans ce pays",
    "past_episodes": "nombre de hausses précédentes de cet arôme dans ce pays (buzz récurrents)",
    "other_geos_rising": "part des autres pays où l'arôme monte aussi (≥ +20 % sur un an) : diffusion",
    "world_yoy": "croissance mondiale de l'arôme sur un an",
    "wiki_yoy": "croissance sur un an de la part des vues Wikipédia (langue du pays)",
    "launch_yoy": "croissance sur un an de la part des nouveaux produits qui citent l'arôme",
    "launch_level": "part des nouveaux produits qui citent l'arôme (pour 1 000)",
    "imports_yoy": "croissance sur un an des importations (kg) du pays",
    "record": "niveau actuel / plus haut niveau jamais atteint avant (≥ 1 = record historique)",
    "slope36": "pente de la courbe sur 3 ans (par an, relative au niveau moyen)",
    "seasonality": "ressemblance de la courbe avec celle de l'année précédente (arôme saisonnier si proche de 1)",
    "rise_size": "taille de la hausse en points (0-100) : 3 derniers mois - 3 précédents",
    "g6": "croissance : 6 derniers mois vs les 6 précédents",
    "peak_pos": "mois écoulés depuis le plus haut des 12 derniers mois (0 = au sommet)",
    "dist_12max": "niveau actuel / plus haut des 12 derniers mois",
    "family_yoy": "croissance sur un an des autres arômes de la même famille, dans ce pays",
    "past_durable_rate": "part des hausses passées de cet arôme, dans ce pays, qui ont duré (issue connue)",
    "other_geos_durable_rate": "part des hausses passées de cet arôme, dans les autres pays, qui ont duré",
    "months_since_last": "mois depuis la hausse précédente de cet arôme dans ce pays",
    "n_geos_alert_12m": "nombre d'autres pays en alerte sur cet arôme dans les 12 derniers mois",
    "since_change": "évolution du niveau depuis l'alerte",
    "since_max": "plus haut depuis l'alerte / niveau à l'alerte",
    "since_min": "plus bas depuis l'alerte / niveau à l'alerte",
    "since_last": "dernier mois / niveau à l'alerte",
}
SINCE = ["since_change", "since_max", "since_min", "since_last"]   # depuis l'alerte (décision à +3 / +6 mois)
HISTORY = ["g6", "peak_pos", "dist_12max", "family_yoy", "past_durable_rate", "other_geos_durable_rate",
           "months_since_last", "n_geos_alert_12m"]


def known_before(lab: pd.DataFrame, cut: pd.Timestamp) -> pd.DataFrame:
    """Purge : seulement les cas dont l'issue (12 mois après l'alerte) était connue avant `cut`."""
    return lab[lab["alert_month"] + pd.DateOffset(months=12) < cut]


def _ratio(a: float, b: float) -> float:
    return a / b - 1 if b and b > 0 and np.isfinite(a) and np.isfinite(b) else np.nan


def _yoy(s: np.ndarray, i: int, k: int = 3) -> float:
    """Moyenne des k derniers mois (jusqu'à i inclus) vs les mêmes mois un an avant."""
    if i - 12 - k + 1 < 0:
        return np.nan
    cur, old = s[i - k + 1:i + 1], s[i - 12 - k + 1:i - 12 + 1]
    if np.isnan(cur).all() or np.isnan(old).all():
        return np.nan
    return _ratio(np.nanmean(cur), np.nanmean(old))


def alert_at(v: np.ndarray, i: int) -> bool:
    if i < 14:
        return False
    w_cur, w_prev, w_ya = v[i - 2:i + 1], v[i - 5:i - 2], v[i - 14:i - 11]
    if not (np.isfinite(w_cur).all() and np.isfinite(w_prev).all() and np.isfinite(w_ya).all()):
        return False
    m3, prev3, ya = w_cur.mean(), w_prev.mean(), w_ya.mean()
    return bool(m3 >= MIN_LEVEL and prev3 > 0 and ya > 0 and m3 / prev3 - 1 >= RISE and m3 / ya - 1 >= YOY)


def first_alerts(v: np.ndarray) -> list[int]:
    """Indices des PREMIÈRES alertes de chaque épisode (alertes à moins de 3 mois d'écart = même épisode)."""
    out, last = [], None
    for i in range(14, len(v)):
        if alert_at(v, i):
            if last is None or i - last > EPISODE_GAP:
                out.append(i)
            last = i
    return out


def label_at(v: np.ndarray, i: int) -> str | None:
    """Durable si, 10 à 12 mois après, l'arôme garde au moins 50 % de son gain (None si pas assez de recul)."""
    if i + 12 >= len(v):
        return None
    window = v[i - 5:i + 13]
    if not np.isfinite(window).all():        # un mois manquant : pas d'étiquette (sinon NaN >= 0,5 -> « buzz »)
        return None
    m3, before = v[i - 2:i + 1].mean(), v[i - 5:i - 2].mean()
    if m3 <= before:
        return None
    kept = (v[i + 10:i + 13].mean() - before) / (m3 - before)
    return "durable" if kept >= KEEP_GAIN else "buzz"


@dataclass
class Series:
    geo: str
    flavor_id: str
    months: pd.DatetimeIndex
    search: np.ndarray
    wiki: np.ndarray
    launch: np.ndarray
    imports: np.ndarray


def load_series(panel: pd.DataFrame) -> dict[tuple[str, str], Series]:
    """Réindexe chaque série sur un calendrier mensuel régulier sans jeter toute la série pour un mois manquant."""
    out = {}
    for (g, f), sub in panel.groupby(["geo", "flavor_id"]):
        # seulement les mois où Google Trends a une valeur (les autres sources débordent parfois la période)
        sub = sub[sub["search_monthly"].notna()].drop_duplicates("month", keep="last").sort_values("month")
        if len(sub) < 36:
            continue
        expected = pd.date_range(sub["month"].iloc[0], sub["month"].iloc[-1], freq="MS")
        if len(expected) != len(sub):
            log.debug("[trend_persistence] %s/%s : %s mois manquants réindexés en NaN", g, f, len(expected) - len(sub))
        full = sub.set_index("month").reindex(expected)
        v = full["search_monthly"].to_numpy(dtype=float)
        if np.nanmean(v) < 1:
            continue
        out[(g, f)] = Series(
            g, f, expected, v,
            full["wiki_share"].to_numpy(dtype=float),
            full["launch_share"].to_numpy(dtype=float),
            full["imports_kg"].to_numpy(dtype=float),
        )
    return out


def build_cases(panel: pd.DataFrame, horizon: int = 0) -> pd.DataFrame:
    """Un cas par épisode de hausse. horizon = délai de décision en mois après la première alerte (0 = à l'alerte) :
    les variables utilisent les données jusqu'à la date de décision, l'étiquette reste mesurée 10 à 12 mois après
    l'alerte."""
    series = load_series(panel)
    # croissance sur un an de chaque (zone, arôme) à chaque mois : pour la diffusion entre pays
    yoy_map: dict[tuple[str, str], pd.Series] = {}
    for k, s in series.items():
        yoy_vals = []
        for i in range(len(s.search)):
            w = s.search[max(0, i - 2):i + 1]
            yoy_vals.append(_yoy(s.search, i) if np.isfinite(w).all() and w.mean() >= MIN_LEVEL else np.nan)
        yoy_map[k] = pd.Series(yoy_vals, index=s.months)
    by_flavor: dict[str, list[str]] = {}
    for g, f in series:
        by_flavor.setdefault(f, []).append(g)
    # famille aromatique (agrumes, épices…) : les AUTRES arômes de la même famille
    from .taxonomy import read_csv
    fam_map = {fl.flavor_id: fl.family for fl in read_csv()}
    family_of = {f: tuple(f2 for f2 in fam_map if fam_map[f2] == fam_map.get(f) and f2 != f) for f in fam_map}

    rows = []
    for (g, f), s in series.items():
        v = s.search
        alerts = first_alerts(v)
        active = np.where(np.isfinite(v) & (v >= MIN_LEVEL))[0]
        for n_prev, a in enumerate(alerts):
            i = a + horizon                 # date de DÉCISION : variables calculées avec les données jusqu'à i inclus
            if i >= len(v):
                continue
            m3_alert = float(v[a - 2:a + 1].mean())
            t = s.months[i]
            last12, prev12 = v[max(0, i - 11):i + 1], v[max(0, i - 23):max(0, i - 11)]
            others = [yoy_map[(g2, f)].get(t, np.nan) for g2 in by_flavor[f] if g2 not in (g, "WORLD")]
            others = [x for x in others if np.isfinite(x)]
            world = yoy_map.get(("WORLD", f))
            m3 = float(v[i - 2:i + 1].mean()) if np.isfinite(v[i - 2:i + 1]).all() else np.nan
            prev3 = float(v[i - 5:i - 2].mean()) if i >= 5 and np.isfinite(v[i - 5:i - 2]).all() else np.nan
            ya3 = float(v[i - 14:i - 11].mean()) if i >= 14 and np.isfinite(v[i - 14:i - 11]).all() else np.nan
            hist_slice = v[:max(1, i - 2)]
            hist_max = float(np.nanmax(hist_slice)) if np.isfinite(hist_slice).any() else np.nan
            l12_ok = np.isfinite(last12).sum() >= 9
            l12_mean = float(np.nanmean(last12)) if l12_ok else np.nan
            l12_max = float(np.nanmax(last12)) if l12_ok else np.nan
            x36 = v[max(0, i - 35):i + 1]
            ok36 = np.isfinite(x36)
            slope36 = (
                float(np.polyfit(np.arange(len(x36))[ok36], x36[ok36], 1)[0] * 12 / x36[ok36].mean())
                if ok36.sum() >= 24 and x36[ok36].mean() > 0 else np.nan
            )
            seas = np.nan
            if i >= 47:
                a36, b36 = v[i - 35:i + 1], v[i - 47:i - 11]
                ok_s = np.isfinite(a36) & np.isfinite(b36)
                if ok_s.sum() >= 24 and a36[ok_s].std() > 0 and b36[ok_s].std() > 0:
                    seas = float(np.corrcoef(a36[ok_s], b36[ok_s])[0, 1])
            since = v[a:i + 1]
            since_ok = np.isfinite(since).any()
            rows.append({
                "geo": g, "flavor_id": f, "month": t, "alert_month": s.months[a], "horizon": horizon,
                "label": label_at(v, a),       # issue toujours mesurée 10 à 12 mois après l'ALERTE
                "g3": _ratio(m3, prev3), "yoy": _ratio(m3, ya3),
                "vol12": float(np.nanstd(last12)) / l12_mean if l12_ok and l12_mean > 0 else np.nan,
                "peak": float(np.nanmax(v[i - 2:i + 1])) / l12_mean
                if l12_ok and l12_mean > 0 and np.isfinite(v[i - 2:i + 1]).any() else np.nan,
                "accel": v[i] / m3 if np.isfinite(v[i]) and np.isfinite(m3) and m3 > 0 else np.nan,
                "g24": _ratio(l12_mean, float(np.nanmean(prev12)))
                if l12_ok and np.isfinite(prev12).sum() >= 6 else np.nan,
                "level": m3,
                "age_months": int(i - active[0]) if len(active) and active[0] <= i else 0,
                "past_episodes": n_prev,
                "other_geos_rising": float(np.mean([x >= YOY for x in others])) if len(others) >= 3 else np.nan,
                "world_yoy": world.get(t, np.nan) if world is not None and g != "WORLD" else np.nan,
                "wiki_yoy": _yoy(s.wiki, i), "launch_yoy": _yoy(s.launch, i, k=1),
                "launch_level": s.launch[i] if np.isfinite(s.launch[i]) else np.nan,
                "imports_yoy": _ratio(np.nansum(s.imports[max(0, i - 11):i + 1]),
                                      np.nansum(s.imports[max(0, i - 23):max(0, i - 11)]))
                if np.isfinite(s.imports[max(0, i - 23):i + 1]).sum() >= 20 else np.nan,
                "record": m3 / hist_max if np.isfinite(m3) and np.isfinite(hist_max) and hist_max > 0 else np.nan,
                "slope36": slope36,
                "seasonality": seas,
                "rise_size": (m3 - prev3) / 100.0 if np.isfinite(m3) and np.isfinite(prev3) else np.nan,
                "g6": _ratio(float(np.nanmean(v[i - 5:i + 1])), float(np.nanmean(v[i - 11:i - 5])))
                if i >= 11 and np.isfinite(v[i - 11:i + 1]).all() else np.nan,
                "peak_pos": 11 - int(np.nanargmax(last12)) if len(last12) == 12 and l12_ok else np.nan,
                "dist_12max": m3 / l12_max if np.isfinite(m3) and l12_ok and l12_max > 0 else np.nan,
                "family_yoy": float(np.nanmean(fam)) if (fam := [yoy_map[(g, f2)].get(t, np.nan)
                                                                 for f2 in family_of.get(f, ())
                                                                 if (g, f2) in yoy_map]) and np.isfinite(fam).any()
                else np.nan,
                # ce qui s'est passé DEPUIS l'alerte (nul à la date de l'alerte)
                "since_change": _ratio(m3, m3_alert),
                "since_max": float(np.nanmax(since)) / m3_alert if since_ok and m3_alert > 0 else np.nan,
                "since_min": float(np.nanmin(since)) / m3_alert if since_ok and m3_alert > 0 else np.nan,
                "since_last": v[i] / m3_alert if np.isfinite(v[i]) and m3_alert > 0 else np.nan,
            })
    df = pd.DataFrame(rows)
    if len(df):
        df = add_history_features(df)
        for c in ("g3", "yoy", "g24", "wiki_yoy", "launch_yoy", "imports_yoy", "world_yoy"):
            df[c] = df[c].clip(-0.95, 20)          # quelques séries partent de presque 0 : on borne les ratios
    return df


def add_history_features(df: pd.DataFrame) -> pd.DataFrame:
    """Ce que l'on sait des hausses PASSÉES à la date de décision `month` (issues basées sur `alert_month`) :
    - past_durable_rate : part des hausses passées de cet arôme, dans ce pays, qui ont duré ;
    - other_geos_durable_rate : idem dans les autres pays ;
    - months_since_last : mois depuis la hausse précédente dans ce pays ;
    - n_geos_alert_12m : nombre d'autres pays en alerte sur cet arôme dans les 12 derniers mois (diffusion)."""
    df = df.sort_values("month").reset_index(drop=True)
    known = df["label"].notna().to_numpy()
    durable = (df["label"] == "durable").to_numpy()
    alert_months = df["alert_month"].to_numpy()
    geo, fl = df["geo"].to_numpy(), df["flavor_id"].to_numpy()
    out = {k: np.full(len(df), np.nan) for k in ("past_durable_rate", "other_geos_durable_rate",
                                                  "months_since_last", "n_geos_alert_12m")}
    by_f: dict[str, list[int]] = {}
    for idx, f in enumerate(fl):
        by_f.setdefault(f, []).append(idx)
    for idxs in by_f.values():
        idxs = np.array(idxs)
        for j in idxs:
            t = df.at[j, "month"]
            a_t = df.at[j, "alert_month"]
            cut_known = np.datetime64(t - pd.DateOffset(months=12))
            known_by_t = idxs[(alert_months[idxs] <= cut_known) & known[idxs]]
            same = known_by_t[geo[known_by_t] == geo[j]]
            other = known_by_t[geo[known_by_t] != geo[j]]
            if len(same):
                out["past_durable_rate"][j] = durable[same].mean()
            if len(other) >= 2:
                out["other_geos_durable_rate"][j] = durable[other].mean()
            prev_same = idxs[(geo[idxs] == geo[j]) & (alert_months[idxs] < np.datetime64(a_t))]
            if len(prev_same):
                last = pd.Timestamp(alert_months[prev_same].max())
                out["months_since_last"][j] = (a_t.year - last.year) * 12 + a_t.month - last.month
            recent = idxs[
                (alert_months[idxs] > cut_known)
                & (alert_months[idxs] <= np.datetime64(t))
                & (geo[idxs] != geo[j])
                & (geo[idxs] != "WORLD")
            ]
            out["n_geos_alert_12m"][j] = len(set(geo[recent]))
    for k, v in out.items():
        df[k] = v
    return df


# --------------------------------------------------------------------------- modèles
def _xy(df: pd.DataFrame, cols: list[str]) -> tuple[np.ndarray, np.ndarray]:
    X = df[cols].astype(float).copy()
    for c in ("g3", "yoy", "g24", "wiki_yoy", "launch_yoy", "imports_yoy", "world_yoy", "yt_yoy", "yt_g3"):
        if c in X:
            X[c] = np.log1p(X[c].clip(-0.95, 20))
    for c in ("peak", "accel", "level"):
        if c in X:
            X[c] = np.log(X[c].clip(lower=0.01))
    return X.to_numpy(), (df["label"] == "durable").astype(int).to_numpy()


V3_NAME = "Pérennité mensuelle (extra-trees, gagnant du benchmark)"
MODELS = (("V2 (forme de la courbe)", V2_LIKE, "logistic"),
          ("Pérennité régression logistique", FINAL, "logistic"),
          (V3_NAME, FINAL, FINAL_KIND))
THRESHOLDS = {V3_NAME: THRESHOLD}        # seuil choisi en validation interne ; 0,5 pour les autres


def usable(train: pd.DataFrame, cols: list[str], min_filled: float = 0.05) -> list[str]:
    """Variables assez remplies À L'APPRENTISSAGE (une source absente avant 2014 ferait planter le boosting)."""
    return [c for c in cols if train[c].notna().mean() >= min_filled and train[c].nunique(dropna=True) > 1]


def make_model(kind: str):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    if kind == "extratrees":
        from sklearn.ensemble import ExtraTreesClassifier
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                             ExtraTreesClassifier(n_estimators=500, min_samples_leaf=20, max_features=0.6,
                                                  class_weight="balanced", n_jobs=-1, random_state=0))
    if kind == "logistic":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                             LogisticRegression(class_weight="balanced", max_iter=3000, C=0.5))
    return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, min_samples_leaf=40,
                                          l2_regularization=1.0, class_weight="balanced", random_state=0)


def scores(y: np.ndarray, proba: np.ndarray, threshold: float = 0.5) -> dict:
    from sklearn.metrics import balanced_accuracy_score, recall_score, roc_auc_score
    pred = (proba >= threshold).astype(int)
    out = {"balanced_accuracy": float(balanced_accuracy_score(y, pred)),
           "buzz_detectes": float(recall_score(1 - y, 1 - pred, zero_division=0)),
           "durables_reconnus": float(recall_score(y, pred, zero_division=0))}
    out["roc_auc"] = float(roc_auc_score(y, proba)) if len(set(y)) == 2 else np.nan
    return out


def bootstrap(test: pd.DataFrame, proba: np.ndarray, n: int = 500, seed: int = 0, threshold: float = 0.5) -> dict:
    """Intervalle de confiance à 95 % : on rééchantillonne les ARÔMES (pas les lignes) avec remise."""
    rng = np.random.default_rng(seed)
    y = (test["label"] == "durable").astype(int).to_numpy()
    groups = test["flavor_id"].to_numpy()
    uniq = np.unique(groups)
    idx_by = {g: np.where(groups == g)[0] for g in uniq}
    ba, auc = [], []
    for _ in range(n):
        idx = np.concatenate([idx_by[g] for g in rng.choice(uniq, size=len(uniq), replace=True)])
        if len(set(y[idx])) < 2:
            continue
        s = scores(y[idx], proba[idx], threshold)
        ba.append(s["balanced_accuracy"])
        auc.append(s["roc_auc"])
    q = lambda a: [round(float(np.percentile(a, 2.5)), 3), round(float(np.percentile(a, 97.5)), 3)]  # noqa: E731
    return {"balanced_accuracy_ic95": q(ba), "roc_auc_ic95": q(auc), "tirages": len(ba)}


def evaluate(cases: pd.DataFrame, split: pd.Timestamp = SPLIT) -> dict:
    """Apprend avant `split` (avec purge), teste après. Compare hasard, V1, V2 (mêmes variables que V2) et V3."""
    lab = cases[cases["label"].notna()].copy()
    train, test = known_before(lab, split), lab[lab["month"] >= split]
    y_tr = (train["label"] == "durable").astype(int).to_numpy()
    y_te = (test["label"] == "durable").astype(int).to_numpy()
    res = {"split": split.date().isoformat(), "train": {"cas": len(train), "durables": int(y_tr.sum()),
                                                        "aromes": int(train["flavor_id"].nunique()),
                                                        "periode": [str(train["month"].min().date()), str(train["month"].max().date())]},
           "test": {"cas": len(test), "durables": int(y_te.sum()), "aromes": int(test["flavor_id"].nunique()),
                    "periode": [str(test["month"].min().date()), str(test["month"].max().date())]},
           "modeles": {}}
    unseen = ~test["flavor_id"].isin(set(train["flavor_id"])).to_numpy()
    res["test"]["aromes_jamais_vus"] = int(test.loc[unseen, "flavor_id"].nunique())
    probas = {
        "hasard": np.full(len(test), 0.5) + np.random.default_rng(0).normal(0, 1e-6, len(test)),
        "V1 (gros pic = buzz)": (test["peak"].fillna(1) < 1.5).astype(float).to_numpy(),
    }
    fitted = {}
    for name, cols, kind in MODELS:
        cols = usable(train, cols)
        X_tr, _ = _xy(train, cols)
        X_te, _ = _xy(test, cols)
        m = make_model(kind).fit(X_tr, y_tr)
        probas[name] = m.predict_proba(X_te)[:, 1]
        fitted[name] = (m, cols)
    for name, p in probas.items():
        th = THRESHOLDS.get(name, 0.5)
        s = {k: round(v, 3) for k, v in scores(y_te, p, th).items()}
        if name != "hasard":
            s.update(bootstrap(test, p, threshold=th))
            if unseen.sum() >= 20 and len(set(y_te[unseen])) == 2:
                s["balanced_accuracy_aromes_jamais_vus"] = round(scores(y_te[unseen], p[unseen], th)["balanced_accuracy"], 3)
        s["seuil"] = th
        res["modeles"][name] = s
    res["_fitted"] = fitted
    res["_test"] = test.assign(**{f"p_{k}": v for k, v in probas.items()})
    return res


def importance(model, test: pd.DataFrame, cols: list[str], n_repeats: int = 10) -> dict[str, float]:
    """Perte de précision équilibrée quand on mélange une variable (sur le TEST) : ce qui compte vraiment."""
    from sklearn.inspection import permutation_importance
    X, y = _xy(test, cols)
    r = permutation_importance(model, X, y, scoring="balanced_accuracy", n_repeats=n_repeats, random_state=0)
    return dict(sorted(((c, round(float(v), 4)) for c, v in zip(cols, r.importances_mean)), key=lambda x: -x[1]))


def to_json(res: dict) -> str:
    return json.dumps({k: v for k, v in res.items() if not k.startswith("_")}, ensure_ascii=False, indent=2,
                      default=lambda x: None if isinstance(x, float) and np.isnan(x) else str(x))


def evaluate_strict(cases: pd.DataFrame, split: pd.Timestamp = SPLIT, folds: int = 5) -> dict:
    """Validation la plus sévère : chaque cas de test (2019+) est prédit par un modèle qui n'a vu NI ces années
    (apprentissage purgé), NI cet arôme (les arômes sont répartis en 5 groupes ; on apprend sur les 4 autres).
    C'est la situation réelle d'un arôme qui émerge et qu'on n'a jamais suivi."""
    from sklearn.model_selection import GroupKFold
    lab = cases[cases["label"].notna()].reset_index(drop=True)
    test_mask = (lab["month"] >= split).to_numpy()
    train_purged_mask = ((lab["alert_month"] + pd.DateOffset(months=12)) < split).to_numpy()
    flavors = lab["flavor_id"].to_numpy()
    y = (lab["label"] == "durable").astype(int).to_numpy()
    out = {name: np.full(len(lab), np.nan) for name, _, _ in MODELS}
    for _, test_idx in GroupKFold(n_splits=folds).split(lab, y, groups=flavors):
        held = set(flavors[test_idx])
        tr = train_purged_mask & ~np.isin(flavors, list(held))
        te = test_mask & np.isin(flavors, list(held))
        if te.sum() == 0:
            continue
        for name, cols, kind in MODELS:
            cols_ok = usable(lab[tr], cols)
            X_tr, _ = _xy(lab[tr], cols_ok)
            X_te, _ = _xy(lab[te], cols_ok)
            out[name][te] = make_model(kind).fit(X_tr, y[tr]).predict_proba(X_te)[:, 1]
    test = lab[test_mask]
    res = {"principe": "arômes jamais vus ET années jamais vues (5 groupes d'arômes, apprentissage purgé)",
           "cas": int(test_mask.sum()), "modeles": {}}
    res["modeles"]["V1 (gros pic = buzz)"] = {
        k: round(v, 3) for k, v in scores(y[test_mask], (test["peak"].fillna(1) < 1.5).astype(float).to_numpy()).items()}
    for name, p in out.items():
        th = THRESHOLDS.get(name, 0.5)
        s = {k: round(v, 3) for k, v in scores(y[test_mask], p[test_mask], th).items()}
        s.update(bootstrap(test, p[test_mask], threshold=th))
        res["modeles"][name] = s
    return res


def fit_final(cases: pd.DataFrame):
    """Modèle de pérennité de production : mêmes variables, appris sur TOUS les cas étiquetés (2005-2025)."""
    lab = cases[cases["label"].notna()]
    cols = usable(lab, FINAL)
    X, y = _xy(lab, cols)
    return make_model(FINAL_KIND).fit(X, y), cols


def score_current(panel: pd.DataFrame, model, cols: list[str], recent_months: int = 3) -> pd.DataFrame:
    """Arômes en hausse AUJOURD'HUI (alerte dans les 3 derniers mois) et probabilité que ce soit durable."""
    cases = build_cases(panel)
    last = cases.groupby(["geo", "flavor_id"])["month"].transform("max")
    newest = panel.loc[panel["search_monthly"].notna(), "month"].max()
    cur = cases[(cases["month"] == last) & (cases["month"] > newest - pd.DateOffset(months=recent_months))].copy()
    if cur.empty:
        return cur
    X, _ = _xy(cur.assign(label="durable"), cols)
    cur["p_durable_v3"] = model.predict_proba(X)[:, 1]
    cur["verdict_v3"] = np.where(cur["p_durable_v3"] >= THRESHOLD, "probablement durable", "probablement buzz")
    return cur.sort_values("p_durable_v3", ascending=False)


# --------------------------------------------------------------------------- benchmark
FEATURE_SETS = {
    "V2 (forme)": V2_LIKE,
    "V3 (forme + saisonnalité + record)": FINAL,
    "V3 + historique et famille": FINAL + HISTORY,
    "toutes les variables": ALL + CANDIDATES + HISTORY,
}
INNER_FOLDS = ((pd.Timestamp("2012-01-01"), pd.Timestamp("2015-01-01")),   # apprend avant 2012, valide 2012-2014
               (pd.Timestamp("2015-01-01"), pd.Timestamp("2019-01-01")))   # apprend avant 2015, valide 2015-2018


def candidate_models() -> dict:
    """Les familles de modèles comparées. Les classes sont pondérées (les buzz sont 3 fois moins nombreux)."""
    from sklearn.ensemble import ExtraTreesClassifier, HistGradientBoostingClassifier, RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    def imp(m, scale=False):
        steps = [SimpleImputer(strategy="median", add_indicator=True)] + ([StandardScaler()] if scale else []) + [m]
        return make_pipeline(*steps)
    models = {
        "régression logistique": lambda: imp(LogisticRegression(class_weight="balanced", max_iter=3000, C=0.5), True),
        "régression logistique L1": lambda: imp(LogisticRegression(class_weight="balanced", max_iter=3000, C=0.2,
                                                                   penalty="l1", solver="liblinear"), True),
        "forêt aléatoire": lambda: imp(RandomForestClassifier(n_estimators=400, min_samples_leaf=20, max_features=0.5,
                                                               class_weight="balanced_subsample", n_jobs=-1, random_state=0)),
        "extra-trees": lambda: imp(ExtraTreesClassifier(n_estimators=400, min_samples_leaf=20, max_features=0.6,
                                                         class_weight="balanced", n_jobs=-1, random_state=0)),
        "gradient boosting (scikit-learn)": lambda: HistGradientBoostingClassifier(
            max_depth=3, learning_rate=0.05, max_iter=300, min_samples_leaf=40, l2_regularization=1.0,
            class_weight="balanced", random_state=0),
    }
    try:
        from lightgbm import LGBMClassifier
        models["LightGBM"] = lambda: LGBMClassifier(n_estimators=400, learning_rate=0.03, num_leaves=15,
                                                    min_child_samples=40, subsample=0.8, subsample_freq=1,
                                                    colsample_bytree=0.8, reg_lambda=1.0, class_weight="balanced",
                                                    random_state=0, verbose=-1)
    except ImportError:
        pass
    try:
        from xgboost import XGBClassifier
        models["XGBoost"] = lambda: _Balanced(XGBClassifier(n_estimators=400, learning_rate=0.03, max_depth=3,
                                                            subsample=0.8, colsample_bytree=0.8, reg_lambda=1.0,
                                                            eval_metric="logloss", random_state=0, n_jobs=-1))
    except ImportError:
        pass
    try:
        from catboost import CatBoostClassifier
        models["CatBoost"] = lambda: CatBoostClassifier(iterations=600, learning_rate=0.03, depth=4,
                                                        auto_class_weights="Balanced", random_seed=0, verbose=False,
                                                        thread_count=-1)
    except ImportError:
        pass
    return models


class _Balanced:
    """Ajoute la pondération des classes aux modèles qui n'ont pas d'option class_weight (XGBoost)."""

    def __init__(self, model):
        self.model = model

    def fit(self, X, y):
        w = np.where(y == 1, 0.5 / max(y.mean(), 1e-6), 0.5 / max(1 - y.mean(), 1e-6))
        self.model.fit(X, y, sample_weight=w)
        return self

    def predict_proba(self, X):
        return self.model.predict_proba(X)


def benchmark(cases: pd.DataFrame, feature_sets: dict | None = None, top_k_ensemble: int = 3,
              on_progress=None) -> pd.DataFrame:
    """Compare chaque (modèle, ensemble de variables) sur les validations INTERNES purgées (jamais le test).
    Ajoute un « ensemble » = moyenne des probabilités des k meilleurs modèles (choisis eux aussi en interne)."""
    feature_sets = feature_sets or FEATURE_SETS
    lab = cases[cases["label"].notna() & (cases["month"] < SPLIT)]
    models = candidate_models()
    rows, probas = [], {}
    for fs_name, cols_all in feature_sets.items():
        for m_name, factory in models.items():
            fold_scores, fold_p = [], []
            for cut, end in INNER_FOLDS:
                tr = known_before(lab, cut)
                va = lab[(lab["month"] >= cut) & (lab["month"] < end)]
                cols = usable(tr, cols_all)
                X_tr, y_tr = _xy(tr, cols)
                X_va, y_va = _xy(va, cols)
                p = factory().fit(X_tr, y_tr).predict_proba(X_va)[:, 1]
                fold_scores.append(scores(y_va, p))
                fold_p.append(p)
            probas[(fs_name, m_name)] = fold_p
            rows.append({"variables": fs_name, "modele": m_name,
                         "precision_equilibree": np.mean([s["balanced_accuracy"] for s in fold_scores]),
                         "auc": np.mean([s["roc_auc"] for s in fold_scores]),
                         "buzz_detectes": np.mean([s["buzz_detectes"] for s in fold_scores])})
            if on_progress:
                on_progress(rows[-1])
    res = pd.DataFrame(rows)
    res["score"] = (res["precision_equilibree"] + res["auc"]) / 2
    # ensemble des k meilleurs (par ensemble de variables) : moyenne des probabilités
    for fs_name in feature_sets:
        best = res[res["variables"] == fs_name].nlargest(top_k_ensemble, "score")["modele"].tolist()
        fold_scores = []
        for fold, (cut, end) in enumerate(INNER_FOLDS):
            va = lab[(lab["month"] >= cut) & (lab["month"] < end)]
            p = np.mean([probas[(fs_name, m)][fold] for m in best], axis=0)
            fold_scores.append(scores((va["label"] == "durable").astype(int).to_numpy(), p))
        rows.append({"variables": fs_name, "modele": "ensemble : " + " + ".join(best),
                     "precision_equilibree": np.mean([s["balanced_accuracy"] for s in fold_scores]),
                     "auc": np.mean([s["roc_auc"] for s in fold_scores]),
                     "buzz_detectes": np.mean([s["buzz_detectes"] for s in fold_scores])})
    res = pd.DataFrame(rows)
    res["score"] = (res["precision_equilibree"] + res["auc"]) / 2
    return res.sort_values("score", ascending=False).reset_index(drop=True)


def evaluate_walk_forward(cases: pd.DataFrame, years: range = range(2019, 2026), models=None) -> dict:
    """Validation GLISSANTE, comme en production (modèle réentraîné chaque année) : pour prédire les alertes de
    l'année Y, on n'apprend que sur les épisodes dont l'issue était CONNUE au 1er janvier de Y (alerte + 12 mois < Y).
    Aucune donnée future n'est utilisée."""
    lab = cases[cases["label"].notna()].reset_index(drop=True)
    models = models or [(n, c, k) for n, c, k in MODELS]
    y_all = (lab["label"] == "durable").astype(int).to_numpy()
    preds = {n: np.full(len(lab), np.nan) for n, _, _ in models}
    for year in years:
        start = pd.Timestamp(f"{year}-01-01")
        tr = ((lab["alert_month"] + pd.DateOffset(months=12)) < start).to_numpy()
        te = ((lab["month"] >= start) & (lab["month"] < start + pd.DateOffset(years=1))).to_numpy()
        if te.sum() == 0 or len(set(y_all[tr])) < 2:
            continue
        for name, cols, kind in models:
            c = usable(lab[tr], cols)
            X_tr, _ = _xy(lab[tr], c)
            X_te, _ = _xy(lab[te], c)
            preds[name][te] = make_model(kind).fit(X_tr, y_all[tr]).predict_proba(X_te)[:, 1]
    mask = ~np.isnan(next(iter(preds.values())))
    test = lab[mask]
    out = {"principe": "réentraînement chaque année, prédiction de l'année suivante (2019-2025)",
           "cas": int(mask.sum()), "modeles": {}}
    for name, p in preds.items():
        s = {k: round(v, 3) for k, v in scores(y_all[mask], p[mask]).items()}
        s.update(bootstrap(test, p[mask]))
        out["modeles"][name] = s
    return out
