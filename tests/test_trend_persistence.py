import numpy as np
import pandas as pd

from flavortrends import trend_persistence


def panel_from(series: dict[tuple[str, str], np.ndarray], start="2010-01-01") -> pd.DataFrame:
    rows = []
    for (geo, fid), v in series.items():
        months = pd.date_range(start, periods=len(v), freq="MS")
        rows.append(pd.DataFrame({"geo": geo, "flavor_id": fid, "month": months, "search_monthly": v,
                                  "wiki_share": np.nan, "launch_share": np.nan, "imports_kg": np.nan}))
    return pd.concat(rows, ignore_index=True)


def durable(n=96, at=60):
    return np.array([10.0] * at + list(np.linspace(10, 40, 6)) + [40.0] * (n - at - 6))


def buzz(n=96, at=60):
    return np.array([10.0] * at + list(np.linspace(10, 40, 6)) + list(np.linspace(40, 10, 6)) + [10.0] * (n - at - 12))


def test_etiquettes_durable_et_buzz():
    for maker, expected in ((durable, "durable"), (buzz, "buzz")):
        v = maker()
        alerts = trend_persistence.first_alerts(v)
        assert len(alerts) == 1 and 60 <= alerts[0] <= 66
        assert trend_persistence.label_at(v, alerts[0]) == expected


def test_pas_d_etiquette_si_donnees_manquantes():
    v = durable()
    i = trend_persistence.first_alerts(v)[0]
    v[i + 11] = np.nan                       # un mois manquant dans la fenêtre « un an après »
    assert trend_persistence.label_at(v, i) is None         # et surtout pas « buzz » par défaut
    assert trend_persistence.label_at(durable()[: i + 5], i) is None    # pas assez de recul


def test_aucune_fuite_du_futur():
    """Les variables d'une alerte sont identiques avec ou sans les mois qui suivent l'alerte."""
    rng = np.random.default_rng(0)
    series = {("FR", f"a{k}"): durable() + rng.normal(0, 0.3, 96) for k in range(3)}
    series.update({("DE", f"a{k}"): buzz() + rng.normal(0, 0.3, 96) for k in range(3)})
    full = trend_persistence.build_cases(panel_from(series))
    cut_month = full["month"].max()
    cut = trend_persistence.build_cases(panel_from({k: v[: pd.date_range("2010-01-01", cut_month, freq="MS").size]
                                     for k, v in series.items()}))
    a = full[full["month"] <= cut_month].set_index(["geo", "flavor_id", "month"])[trend_persistence.FINAL].sort_index()
    b = cut.set_index(["geo", "flavor_id", "month"])[trend_persistence.FINAL].sort_index()
    pd.testing.assert_frame_equal(a, b)


def spike(n=96, at=60):
    """Buzz réaliste : saut brutal en un mois (forme « coup de buzz »), puis retour au niveau de départ."""
    return np.array([10.0] * at + [40.0, 38.0, 30.0] + list(np.linspace(25, 10, 6)) + [10.0] * (n - at - 9))


def test_evaluation_bout_en_bout():
    """Montée progressive (durable) vs saut brutal (buzz) : différents AU MOMENT de l'alerte, donc séparables."""
    rng = np.random.default_rng(1)
    series = {}
    for k in range(200):                       # 200 séries : assez de cas pour des arbres à 20 cas par feuille
        at = 30 + (k % 10) * 12
        maker = durable if k % 2 == 0 else spike
        series[("FR", f"x{k}")] = maker(n=at + 30, at=at) + rng.normal(0, 0.3, at + 30)
    cases = trend_persistence.build_cases(panel_from(series, start="2008-01-01"))
    res = trend_persistence.evaluate(cases, split=pd.Timestamp("2014-01-01"))
    assert {"hasard", trend_persistence.V3_NAME} <= set(res["modeles"])
    assert res["modeles"][trend_persistence.V3_NAME]["roc_auc"] > 0.8     # séries très nettes : le modèle doit les séparer
    model, cols = trend_persistence.fit_final(cases)
    assert set(cols) <= set(trend_persistence.FINAL)


def test_aucune_fuite_du_futur_a_3_et_6_mois():
    """Verdicts à +3 et +6 mois : les variables ne dépendent que des données jusqu'à la date de décision."""
    rng = np.random.default_rng(2)
    series = {("FR", f"a{k}"): durable() + rng.normal(0, 0.3, 96) for k in range(2)}
    series.update({("DE", f"b{k}"): spike() + rng.normal(0, 0.3, 96) for k in range(2)})
    for h in (3, 6):
        full = trend_persistence.build_cases(panel_from(series), horizon=h)
        cut_month = full["month"].max()
        n = pd.date_range("2010-01-01", cut_month, freq="MS").size
        cut = trend_persistence.build_cases(panel_from({k: v[:n] for k, v in series.items()}), horizon=h)
        cols = trend_persistence.FINAL + trend_persistence.SINCE
        a = full[full["month"] <= cut_month].set_index(["geo", "flavor_id", "month"])[cols].sort_index()
        b = cut.set_index(["geo", "flavor_id", "month"])[cols].sort_index()
        pd.testing.assert_frame_equal(a, b)
        assert (full["month"] == full["alert_month"] + pd.DateOffset(months=h)).all()
