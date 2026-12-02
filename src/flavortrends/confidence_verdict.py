"""Verdict calibré AVEC NIVEAU DE CONFIANCE, qui s'affine dans le temps.

Pourquoi : prédire dès le premier mois d'une hausse si elle tiendra un an est difficile (modèle à l'alerte : 61 % de bonnes
réponses sur tous les cas). Un outil utile en entreprise ne doit pas trancher quand il ne sait pas : il dit
- « durable (confiance élevée) » quand le modèle est sûr ;
- « buzz probable » quand il penche nettement vers le buzz ;
- « incertain : à surveiller » sinon ;
et il RÉÉVALUE la hausse à +3 et +6 mois, quand de nouvelles données arrivent (toujours avant l'issue, mesurée
10 à 12 mois après l'alerte).

Méthode (aucune donnée du test n'intervient dans les choix) :
1. pour chaque moment de décision (0, 3, 6 mois après l'alerte), benchmark de modèles sur les validations
   internes purgées (2005-2011 -> 2012-2014 et 2005-2014 -> 2015-2018) ;
2. calibration des probabilités en espace logit (Platt hors-arôme, ou recalage analytique du prior) pour
   corriger le biais introduit par `class_weight="balanced"` ;
3. seuils de confiance choisis sur les probabilités calibrées internes avec plancher d'effectifs (cas + arômes)
   et borne inférieure bootstrap par arôme ;
4. test UNIQUE sur 2019-2025, plus validation glissante annuelle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import trend_persistence

HORIZONS = (0, 3, 6)
TARGET_DURABLE = 0.90           # précision visée pour « durable (confiance élevée) »
TARGET_BUZZ = 0.70              # précision visée pour « buzz probable »
MIN_COVERAGE = 0.02             # part minimale des cas couverts
MIN_CASES = 30                  # plancher absolu de cas pour fixer un seuil
MIN_FLAVORS = 10                # plancher d'arômes distincts (évite un seuil porté par 1-2 arômes)
BOOT_TOLERANCE = 0.05           # la borne basse (10e percentile par arôme) doit rester >= target - 0.05
CANDIDATES = ("extratrees", "lightgbm", "catboost", "logistic")
GRID = np.round(np.arange(0.05, 0.96, 0.01), 2)


def available_candidates() -> tuple[str, ...]:
    """Modèles candidats disponibles dans l'environnement (ignore LightGBM et CatBoost s'ils manquent)."""
    out = ["extratrees", "logistic", "hgb"]
    for pkg in ("lightgbm", "catboost"):
        try:
            __import__(pkg)
            out.append(pkg)
        except ImportError:
            pass
    return tuple(out)


def features(horizon: int, extra: list[str] | None = None) -> list[str]:
    return trend_persistence.FINAL + (trend_persistence.SINCE if horizon else []) + list(extra or [])


def known_before(lab: pd.DataFrame, cut: pd.Timestamp) -> pd.DataFrame:
    """Purge : seulement les cas dont l'issue (12 mois après l'alerte) était connue avant `cut`."""
    return trend_persistence.known_before(lab, cut)


def make(kind: str):
    if kind == "lightgbm":
        from lightgbm import LGBMClassifier
        return LGBMClassifier(n_estimators=400, learning_rate=0.03, num_leaves=15, min_child_samples=40,
                              subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                              class_weight="balanced", random_state=0, verbose=-1)
    if kind == "catboost":
        from catboost import CatBoostClassifier
        return CatBoostClassifier(iterations=600, learning_rate=0.03, depth=4, auto_class_weights="Balanced",
                                  random_seed=0, verbose=False, thread_count=-1)
    return trend_persistence.make_model(kind)


# --------------------------------------------------------------------------- calibration
def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-4, 1.0 - 1e-4)
    return np.log(p / (1.0 - p))


def fit_calibrator(p_raw: np.ndarray, y: np.ndarray) -> dict:
    """Calibration de Platt en espace logit (monotone) ; repli sur le recalage Bayes du prior si trop peu de cas."""
    from sklearn.linear_model import LogisticRegression
    y = np.asarray(y, dtype=int)
    pi = float(np.clip(y.mean(), 1e-4, 1.0 - 1e-4))
    bayes = {"a": 1.0, "b": round(float(np.log(pi / (1.0 - pi))), 5), "method": "prior_bayes"}
    if len(y) < 30 or len(set(y)) < 2:
        return bayes
    lr = LogisticRegression(C=1.0, max_iter=1000).fit(_logit(p_raw).reshape(-1, 1), y)
    a, b = float(lr.coef_[0, 0]), float(lr.intercept_[0])
    if a <= 0:
        return bayes
    return {"a": round(a, 5), "b": round(b, 5), "method": "platt"}


def apply_calibrator(cal: dict | None, p_raw: np.ndarray) -> np.ndarray:
    p_raw = np.asarray(p_raw, dtype=float)
    if not cal:
        return p_raw
    z = cal["a"] * _logit(p_raw) + cal["b"]
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def oof_calibrate(p_raw: np.ndarray, y: np.ndarray, groups: np.ndarray) -> tuple[np.ndarray, dict]:
    """Probabilités calibrées hors-arôme (pour choisir les seuils sans surapprentissage) + calibrateur final."""
    from sklearn.model_selection import GroupKFold
    uniq = np.unique(groups)
    cal_final = fit_calibrator(p_raw, y)
    if len(uniq) < 5:
        return apply_calibrator(cal_final, p_raw), cal_final
    p_cal = np.empty_like(p_raw, dtype=float)
    for tr_idx, va_idx in GroupKFold(n_splits=5).split(p_raw, y, groups=groups):
        cal_fold = fit_calibrator(p_raw[tr_idx], y[tr_idx])
        p_cal[va_idx] = apply_calibrator(cal_fold, p_raw[va_idx])
    return p_cal, cal_final


def _brier(y: np.ndarray, p: np.ndarray) -> float:
    return round(float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2)), 4)


# --------------------------------------------------------------------------- validation interne et seuils
def inner_predictions(cases: pd.DataFrame, cols_all: list[str], kind: str,
                      return_groups: bool = False):
    """Probabilités brutes sur les deux validations internes purgées, mises bout à bout."""
    lab = cases[cases["label"].notna()]
    P, Y, G = [], [], []
    for cut, end in trend_persistence.INNER_FOLDS:
        tr = known_before(lab, cut)
        va = lab[(lab["month"] >= cut) & (lab["month"] < end)]
        cols = trend_persistence.usable(tr, cols_all)
        X_tr, y_tr = trend_persistence._xy(tr, cols)
        X_va, y_va = trend_persistence._xy(va, cols)
        P.append(make(kind).fit(X_tr, y_tr).predict_proba(X_va)[:, 1])
        Y.append(y_va)
        G.append(va["flavor_id"].to_numpy())
    if return_groups:
        return np.concatenate(P), np.concatenate(Y), np.concatenate(G)
    return np.concatenate(P), np.concatenate(Y)


def _precision_lower_bound(y_sub: np.ndarray, g_sub: np.ndarray | None, cls: int,
                           alpha: float = 0.10, n_boot: int = 200) -> float:
    """Borne inférieure de précision (bootstrap par arôme à 90 %, ou Wilson unilatéral si pas de groupes)."""
    if g_sub is None or len(np.unique(g_sub)) < 2:
        n = len(y_sub)
        p = float((y_sub == cls).mean())
        z = 1.2816
        denom = 1.0 + z * z / n
        center = (p + z * z / (2.0 * n)) / denom
        half = z * np.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
        return float(center - half)
    rng = np.random.default_rng(0)
    uniq = np.unique(g_sub)
    idx_by = {g: np.where(g_sub == g)[0] for g in uniq}
    vals = []
    for _ in range(n_boot):
        idx = np.concatenate([idx_by[g] for g in rng.choice(uniq, len(uniq), replace=True)])
        vals.append((y_sub[idx] == cls).mean())
    return float(np.percentile(vals, alpha * 100.0))


def choose_thresholds(p: np.ndarray, y: np.ndarray, groups: np.ndarray | None = None,
                      target_d: float = TARGET_DURABLE, target_b: float = TARGET_BUZZ,
                      min_cases: int = MIN_CASES, min_flavors: int = MIN_FLAVORS,
                      min_coverage: float = MIN_COVERAGE, tolerance: float = BOOT_TOLERANCE) -> dict:
    """Seuils robustes : précision ponctuelle >= cible, borne basse par arôme >= cible - tolérance,
    et support minimal en nombre de cas et d'arômes distincts."""
    hi = lo = None
    for t in GRID:
        m = p >= t
        if m.mean() < min_coverage or int(m.sum()) < min_cases:
            continue
        if groups is not None and len(np.unique(groups[m])) < min_flavors:
            continue
        if (y[m].mean() >= target_d
                and _precision_lower_bound(y[m], groups[m] if groups is not None else None, 1) >= target_d - tolerance):
            hi = float(t)
            break
    for t in GRID[::-1]:
        m = p <= t
        if m.mean() < min_coverage or int(m.sum()) < min_cases:
            continue
        if groups is not None and len(np.unique(groups[m])) < min_flavors:
            continue
        if ((1 - y[m]).mean() >= target_b
                and _precision_lower_bound(y[m], groups[m] if groups is not None else None, 0) >= target_b - tolerance):
            lo = float(t)
            break
    if hi is not None and lo is not None and lo >= hi:
        lo = None
    return {"durable": hi, "buzz": lo}


def verdicts(p: np.ndarray, th: dict) -> np.ndarray:
    out = np.full(len(p), "incertain", dtype=object)
    if th.get("durable") is not None:
        out[p >= th["durable"]] = "durable"
    if th.get("buzz") is not None:
        out[p <= th["buzz"]] = "buzz"
    return out


def confidence_report(y: np.ndarray, v: np.ndarray, groups: np.ndarray | None = None, n_boot: int = 300) -> dict:
    """Couverture et justesse de chaque niveau de verdict (+ intervalle de confiance en rééchantillonnant les arômes)."""
    rep = {"cas": int(len(y)), "taux_durables": round(float(y.mean()), 3)}
    for name, cls in (("durable", 1), ("buzz", 0)):
        m = v == name
        rep[name] = {"couverture": round(float(m.mean()), 3), "cas": int(m.sum()),
                     "justes": round(float((y[m] == cls).mean()), 3) if m.any() else None}
        if groups is not None and m.sum() >= 20:
            rng = np.random.default_rng(0)
            uniq = np.unique(groups)
            idx_by = {g: np.where(groups == g)[0] for g in uniq}
            vals = []
            for _ in range(n_boot):
                idx = np.concatenate([idx_by[g] for g in rng.choice(uniq, len(uniq), replace=True)])
                mm = v[idx] == name
                if mm.any():
                    vals.append((y[idx][mm] == cls).mean())
            rep[name]["justes_ic95"] = [round(float(np.percentile(vals, 2.5)), 3),
                                        round(float(np.percentile(vals, 97.5)), 3)]
    rep["incertain"] = {"couverture": round(float((v == "incertain").mean()), 3)}
    return rep


def select(cases: pd.DataFrame, horizon: int, extra: list[str] | None = None) -> dict:
    """Benchmark interne : meilleur modèle (AUC interne), calibration hors-arôme et seuils robustes."""
    cols = features(horizon, extra)
    best = None
    table = []
    for kind in available_candidates():
        p_raw, y, g = inner_predictions(cases, cols, kind, return_groups=True)
        p_cal, cal = oof_calibrate(p_raw, y, g)
        s = trend_persistence.scores(y, p_cal)
        th = choose_thresholds(p_cal, y, groups=g)
        rep = confidence_report(y, verdicts(p_cal, th))
        brier_raw, brier_cal = _brier(y, p_raw), _brier(y, p_cal)
        table.append({
            "modele": kind, "auc": round(s["roc_auc"], 3),
            "precision_equilibree": round(s["balanced_accuracy"], 3),
            "brier_brut": brier_raw, "brier_calibre": brier_cal,
            "calibrateur": cal, "seuils": th,
            "durable_couverture": rep["durable"]["couverture"], "durable_justes": rep["durable"]["justes"],
            "buzz_couverture": rep["buzz"]["couverture"], "buzz_justes": rep["buzz"]["justes"],
        })
        if best is None or s["roc_auc"] > best["auc"]:
            best = {"kind": kind, "auc": s["roc_auc"], "thresholds": th, "calibrator": cal, "brier": brier_cal}
    return {"horizon": horizon, "colonnes": cols, "choix": best, "benchmark_interne": table}


def test(cases: pd.DataFrame, horizon: int, choice: dict, cols: list[str]) -> dict:
    """Test UNIQUE 2019-2025 (apprentissage purgé avant 2019) + validation glissante annuelle, calibrés."""
    lab = cases[cases["label"].notna()].reset_index(drop=True)
    y_all = (lab["label"] == "durable").astype(int).to_numpy()
    th = choice["thresholds"]
    cal = choice.get("calibrator")
    # 1. test fixe
    tr = known_before(lab, trend_persistence.SPLIT)
    te_mask = (lab["month"] >= trend_persistence.SPLIT).to_numpy()
    c = trend_persistence.usable(tr, cols)
    model = make(choice["kind"]).fit(*trend_persistence._xy(tr, c))
    p_raw_fixed = model.predict_proba(trend_persistence._xy(lab[te_mask], c)[0])[:, 1]
    p_fixed = apply_calibrator(cal, p_raw_fixed)
    y_te = y_all[te_mask]
    s = trend_persistence.scores(y_te, p_fixed)
    fixed = {
        "precision_equilibree": round(s["balanced_accuracy"], 3), "auc": round(s["roc_auc"], 3),
        "brier_brut": _brier(y_te, p_raw_fixed), "brier_calibre": _brier(y_te, p_fixed),
        **confidence_report(y_te, verdicts(p_fixed, th), lab.loc[te_mask, "flavor_id"].to_numpy()),
    }
    # 2. validation glissante : réentraînement chaque année
    p_wf = np.full(len(lab), np.nan)
    for year in range(2019, 2026):
        start = pd.Timestamp(f"{year}-01-01")
        te = ((lab["month"] >= start) & (lab["month"] < start + pd.DateOffset(years=1))).to_numpy()
        if te.sum() == 0:
            continue
        tr_y = known_before(lab, start)
        cy = trend_persistence.usable(tr_y, cols)
        p_raw_y = make(choice["kind"]).fit(*trend_persistence._xy(tr_y, cy)).predict_proba(trend_persistence._xy(lab[te], cy)[0])[:, 1]
        p_wf[te] = apply_calibrator(cal, p_raw_y)
    m = ~np.isnan(p_wf)
    s2 = trend_persistence.scores(y_all[m], p_wf[m])
    walk = {
        "precision_equilibree": round(s2["balanced_accuracy"], 3), "auc": round(s2["roc_auc"], 3),
        "brier_calibre": _brier(y_all[m], p_wf[m]),
        **confidence_report(y_all[m], verdicts(p_wf[m], th), lab.loc[m, "flavor_id"].to_numpy()),
    }
    return {"horizon": horizon, "modele": choice["kind"], "seuils": th, "calibrateur": cal,
            "test_2019_2025": fixed, "validation_glissante": walk, "_p_walk": p_wf, "_lab": lab}


def run(cases_by_h: dict[int, pd.DataFrame], extra: list[str] | None = None) -> dict:
    """Chaîne complète : sélection interne (avec et sans `extra`), calibration, test unique et validation glissante."""
    report = {"objectif": {"durable": TARGET_DURABLE, "buzz": TARGET_BUZZ}, "horizons": {}}
    for h, cases in cases_by_h.items():
        options = [("sans variables supplémentaires", [])]
        if extra and all(c in cases for c in extra):
            options.append(("avec " + ", ".join(extra), list(extra)))
        sels = [(name, ex, select(cases, h, ex)) for name, ex in options]
        name, ex, sel = max(sels, key=lambda t: t[2]["choix"]["auc"])
        res = test(cases, h, sel["choix"], sel["colonnes"])
        report["horizons"][h] = {
            "choix_variables": name, "modele": sel["choix"]["kind"], "seuils": sel["choix"]["thresholds"],
            "calibrateur": sel["choix"]["calibrator"],
            "auc_interne": round(sel["choix"]["auc"], 3),
            "brier_interne": sel["choix"]["brier"],
            "selection_interne": {n: s["benchmark_interne"] for n, _, s in sels},
            "test_2019_2025": res["test_2019_2025"], "validation_glissante": res["validation_glissante"],
            "_res": res, "_cols": sel["colonnes"],
        }
    return report


NEXT = {0: 3, 3: 6, 6: 12}


def current(cases_by_h: dict[int, pd.DataFrame], report: dict, latest: pd.Timestamp) -> pd.DataFrame:
    """Hausses en cours (alerte depuis moins de 12 mois) : dernier avis disponible, calibré et dédupliqué."""
    rows = []
    for hz, cases in cases_by_h.items():
        info = report["horizons"][hz]
        lab = cases[cases["label"].notna()]
        tr = known_before(lab, latest + pd.DateOffset(months=1))
        cols = trend_persistence.usable(tr, info["_cols"])
        model = make(info["modele"]).fit(*trend_persistence._xy(tr, cols))
        due = (
            (cases["alert_month"] + pd.DateOffset(months=hz) <= latest)
            & (latest < cases["alert_month"] + pd.DateOffset(months=NEXT[hz]))
            & cases["label"].isna()
        )
        cur = cases[due].copy()
        if cur.empty:
            continue
        p_raw = model.predict_proba(trend_persistence._xy(cur.assign(label="durable"), cols)[0])[:, 1]
        cur["p_durable"] = apply_calibrator(info.get("calibrateur"), p_raw)
        cur["verdict"] = verdicts(cur["p_durable"].to_numpy(), info["seuils"])
        cur["avis"] = {0: "à l'alerte", 3: "à +3 mois", 6: "à +6 mois"}[hz]
        rows.append(cur)
    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True)
    # Un seul verdict actif par (geo, flavor_id) : on garde l'épisode le plus récent
    out = out.sort_values(["alert_month", "horizon"], ascending=[False, False]).drop_duplicates(
        subset=["geo", "flavor_id"], keep="first"
    )
    order = {"durable": 0, "incertain": 1, "buzz": 2}
    return out.sort_values(["verdict", "p_durable"], key=lambda s: s.map(order) if s.name == "verdict" else -s)


YOUTUBE = ["yt_yoy", "yt_g3", "yt_minus_web"]


def youtube_features(cases: pd.DataFrame, yt: pd.DataFrame) -> pd.DataFrame:
    """Recherches SUR YOUTUBE (Google Trends, propriété youtube) réindexées en mensuel régulier."""
    idx = {}
    for (g, f), sub in yt.groupby(["geo", "flavor_id"]):
        s = sub.drop_duplicates("date", keep="last").set_index("date")["value"].astype(float).sort_index()
        s.index = pd.to_datetime(s.index)
        idx[(g, f)] = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="MS"))
    vals = {c: [] for c in YOUTUBE}
    for r in cases.itertuples():
        s = idx.get((r.geo, r.flavor_id))
        yoy = g3 = np.nan
        if s is not None and r.month in s.index:
            i = s.index.get_loc(r.month)
            v = s.to_numpy()
            if i >= 14:
                w_cur, w_prev, w_ya = v[i - 2:i + 1], v[i - 5:i - 2], v[i - 14:i - 11]
                if np.isfinite(w_cur).all():
                    m3 = float(w_cur.mean())
                    if np.isfinite(w_ya).all() and w_ya.mean() > 0:
                        yoy = m3 / float(w_ya.mean()) - 1
                    if np.isfinite(w_prev).all() and w_prev.mean() > 0:
                        g3 = m3 / float(w_prev.mean()) - 1
        vals["yt_yoy"].append(yoy)
        vals["yt_g3"].append(g3)
        vals["yt_minus_web"].append(yoy - r.yoy if np.isfinite(yoy) and np.isfinite(r.yoy) else np.nan)
    out = cases.copy()
    for c in YOUTUBE:
        out[c] = np.clip(vals[c], -0.95, 20)
    return out
