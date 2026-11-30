"""V4 : un verdict AVEC NIVEAU DE CONFIANCE, qui s'affine dans le temps.

Pourquoi : prédire dès le premier mois d'une hausse si elle tiendra un an est difficile (V3 : 61 % de bonnes
réponses sur tous les cas). Un outil utile en entreprise ne doit pas trancher quand il ne sait pas : il dit
- « durable (confiance élevée) » quand le modèle est sûr ;
- « buzz probable » quand il penche nettement vers le buzz ;
- « incertain : à surveiller » sinon ;
et il RÉÉVALUE la hausse à +3 et +6 mois, quand de nouvelles données arrivent (toujours avant l'issue, mesurée
10 à 12 mois après l'alerte).

Méthode (aucune donnée du test n'intervient dans les choix) :
1. pour chaque moment de décision (0, 3, 6 mois après l'alerte), benchmark de modèles sur les validations
   internes (2005-2011 -> 2012-2014 et 2005-2014 -> 2015-2018), avec PURGE : un cas n'entre dans l'apprentissage
   que si son issue était connue avant la période validée ;
2. seuils de confiance choisis sur ces mêmes validations internes (objectif : 90 % de verdicts « durable » justes) ;
3. test UNIQUE sur 2019-2025, plus une validation glissante (réentraînement chaque année, comme en production).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import v3

HORIZONS = (0, 3, 6)
TARGET_DURABLE = 0.90           # précision visée pour « durable (confiance élevée) »
TARGET_BUZZ = 0.70              # précision visée pour « buzz probable »
MIN_COVERAGE = 0.02             # un niveau de confiance qui ne concerne presque aucun cas n'a pas de sens
CANDIDATES = ("extratrees", "lightgbm", "catboost", "logistic")
GRID = np.round(np.arange(0.05, 0.96, 0.01), 2)


def features(horizon: int, extra: list[str] | None = None) -> list[str]:
    return v3.FINAL + (v3.SINCE if horizon else []) + list(extra or [])


def known_before(lab: pd.DataFrame, cut: pd.Timestamp) -> pd.DataFrame:
    """Purge : seulement les cas dont l'issue (12 mois après l'alerte) était connue avant `cut`."""
    return lab[lab["alert_month"] + pd.DateOffset(months=12) < cut]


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
    return v3.make_model(kind)


def inner_predictions(cases: pd.DataFrame, cols_all: list[str], kind: str) -> tuple[np.ndarray, np.ndarray]:
    """Probabilités sur les deux validations internes (purgées), mises bout à bout."""
    lab = cases[cases["label"].notna()]
    P, Y = [], []
    for cut, end in v3.INNER_FOLDS:
        tr = known_before(lab, cut)
        va = lab[(lab["month"] >= cut) & (lab["month"] < end)]
        cols = v3.usable(tr, cols_all)
        X_tr, y_tr = v3._xy(tr, cols)
        X_va, y_va = v3._xy(va, cols)
        P.append(make(kind).fit(X_tr, y_tr).predict_proba(X_va)[:, 1])
        Y.append(y_va)
    return np.concatenate(P), np.concatenate(Y)


def choose_thresholds(p: np.ndarray, y: np.ndarray, target_d: float = TARGET_DURABLE,
                      target_b: float = TARGET_BUZZ) -> dict:
    """Seuil « durable » : le plus BAS qui atteint la précision visée (couverture maximale).
    Seuil « buzz » : le plus HAUT qui atteint la précision visée. None si l'objectif est inatteignable."""
    hi = lo = None
    for t in GRID:
        m = p >= t
        if m.mean() >= MIN_COVERAGE and y[m].mean() >= target_d:
            hi = float(t)
            break
    for t in GRID[::-1]:
        m = p <= t
        if m.mean() >= MIN_COVERAGE and (1 - y[m]).mean() >= target_b:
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
            rep[name]["justes_ic95"] = [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]
    rep["incertain"] = {"couverture": round(float((v == "incertain").mean()), 3)}
    return rep


def select(cases: pd.DataFrame, horizon: int, extra: list[str] | None = None) -> dict:
    """Benchmark interne pour un moment de décision : meilleur modèle (AUC interne) et seuils de confiance."""
    cols = features(horizon, extra)
    best = None
    table = []
    for kind in CANDIDATES:
        p, y = inner_predictions(cases, cols, kind)
        s = v3.scores(y, p)
        th = choose_thresholds(p, y)
        rep = confidence_report(y, verdicts(p, th))
        table.append({"modele": kind, "auc": round(s["roc_auc"], 3), "precision_equilibree": round(s["balanced_accuracy"], 3),
                      "seuils": th, "durable_couverture": rep["durable"]["couverture"],
                      "durable_justes": rep["durable"]["justes"], "buzz_couverture": rep["buzz"]["couverture"],
                      "buzz_justes": rep["buzz"]["justes"]})
        if best is None or s["roc_auc"] > best["auc"]:
            best = {"kind": kind, "auc": s["roc_auc"], "thresholds": th}
    return {"horizon": horizon, "colonnes": cols, "choix": best, "benchmark_interne": table}


def test(cases: pd.DataFrame, horizon: int, choice: dict, cols: list[str]) -> dict:
    """Test UNIQUE 2019-2025 (apprentissage purgé avant 2019) + validation glissante annuelle."""
    lab = cases[cases["label"].notna()].reset_index(drop=True)
    y_all = (lab["label"] == "durable").astype(int).to_numpy()
    th = choice["thresholds"]
    # 1. test fixe
    tr = known_before(lab, v3.SPLIT)
    te_mask = (lab["month"] >= v3.SPLIT).to_numpy()
    c = v3.usable(tr, cols)
    model = make(choice["kind"]).fit(*v3._xy(tr, c))
    p_fixed = model.predict_proba(v3._xy(lab[te_mask], c)[0])[:, 1]
    y_te = y_all[te_mask]
    s = v3.scores(y_te, p_fixed)
    fixed = {"precision_equilibree": round(s["balanced_accuracy"], 3), "auc": round(s["roc_auc"], 3),
             **confidence_report(y_te, verdicts(p_fixed, th), lab.loc[te_mask, "flavor_id"].to_numpy())}
    # 2. validation glissante : réentraînement chaque année
    p_wf = np.full(len(lab), np.nan)
    for year in range(2019, 2026):
        start = pd.Timestamp(f"{year}-01-01")
        te = ((lab["month"] >= start) & (lab["month"] < start + pd.DateOffset(years=1))).to_numpy()
        if te.sum() == 0:
            continue
        tr_y = known_before(lab, start)
        cy = v3.usable(tr_y, cols)
        p_wf[te] = make(choice["kind"]).fit(*v3._xy(tr_y, cy)).predict_proba(v3._xy(lab[te], cy)[0])[:, 1]
    m = ~np.isnan(p_wf)
    s2 = v3.scores(y_all[m], p_wf[m])
    walk = {"precision_equilibree": round(s2["balanced_accuracy"], 3), "auc": round(s2["roc_auc"], 3),
            **confidence_report(y_all[m], verdicts(p_wf[m], th), lab.loc[m, "flavor_id"].to_numpy())}
    return {"horizon": horizon, "modele": choice["kind"], "seuils": th, "test_2019_2025": fixed,
            "validation_glissante": walk, "_p_walk": p_wf, "_lab": lab}


def run(cases_by_h: dict[int, pd.DataFrame], extra: list[str] | None = None) -> dict:
    """Chaîne complète : pour chaque moment de décision, sélection interne (avec et sans les variables `extra`),
    choix figé sur l'AUC interne, puis test unique et validation glissante."""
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
            "auc_interne": round(sel["choix"]["auc"], 3),
            "selection_interne": {n: s["benchmark_interne"] for n, _, s in sels},
            "test_2019_2025": res["test_2019_2025"], "validation_glissante": res["validation_glissante"],
            "_res": res, "_cols": sel["colonnes"]}
    return report


NEXT = {0: 3, 3: 6, 6: 12}


def current(cases_by_h: dict[int, pd.DataFrame], report: dict, latest: pd.Timestamp) -> pd.DataFrame:
    """Hausses en cours (alerte depuis moins de 12 mois) : dernier avis disponible et son niveau de confiance.
    Le modèle de production apprend sur TOUS les cas dont l'issue est connue aujourd'hui."""
    rows = []
    for hz, cases in cases_by_h.items():
        info = report["horizons"][hz]
        lab = cases[cases["label"].notna()]
        tr = known_before(lab, latest + pd.DateOffset(months=1))
        cols = v3.usable(tr, info["_cols"])
        model = make(info["modele"]).fit(*v3._xy(tr, cols))
        due = (cases["alert_month"] + pd.DateOffset(months=hz) <= latest) & \
              (latest < cases["alert_month"] + pd.DateOffset(months=NEXT[hz])) & cases["label"].isna()
        cur = cases[due].copy()
        if cur.empty:
            continue
        cur["p_durable"] = model.predict_proba(v3._xy(cur.assign(label="durable"), cols)[0])[:, 1]
        cur["verdict"] = verdicts(cur["p_durable"].to_numpy(), info["seuils"])
        cur["avis"] = {0: "à l'alerte", 3: "à +3 mois", 6: "à +6 mois"}[hz]
        rows.append(cur)
    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows, ignore_index=True)
    order = {"durable": 0, "incertain": 1, "buzz": 2}
    return out.sort_values(["verdict", "p_durable"], key=lambda s: s.map(order) if s.name == "verdict" else -s)


YOUTUBE = ["yt_yoy", "yt_g3", "yt_minus_web"]


def youtube_features(cases: pd.DataFrame, yt: pd.DataFrame) -> pd.DataFrame:
    """Recherches SUR YOUTUBE (Google Trends, propriété youtube) à la date de décision, connues à cette date :
    - yt_yoy : 3 derniers mois vs les mêmes mois un an avant ;
    - yt_g3 : 3 derniers mois vs les 3 précédents ;
    - yt_minus_web : croissance YouTube - croissance recherche web (un buzz « réseaux sociaux » monte d'abord là)."""
    idx = {(g, f): sub.set_index("date")["value"].astype(float).sort_index()
           for (g, f), sub in yt.groupby(["geo", "flavor_id"])}
    vals = {c: [] for c in YOUTUBE}
    for r in cases.itertuples():
        s = idx.get((r.geo, r.flavor_id))
        yoy = g3 = np.nan
        if s is not None and r.month in s.index:
            i = s.index.get_loc(r.month)
            v = s.to_numpy()
            if i >= 14:
                m3, prev3, ya = v[i - 2:i + 1].mean(), v[i - 5:i - 2].mean(), v[i - 14:i - 11].mean()
                yoy = m3 / ya - 1 if ya > 0 else np.nan
                g3 = m3 / prev3 - 1 if prev3 > 0 else np.nan
        vals["yt_yoy"].append(yoy)
        vals["yt_g3"].append(g3)
        vals["yt_minus_web"].append(yoy - r.yoy if np.isfinite(yoy) and np.isfinite(r.yoy) else np.nan)
    out = cases.copy()
    for c in YOUTUBE:
        out[c] = np.clip(vals[c], -0.95, 20)
    return out
