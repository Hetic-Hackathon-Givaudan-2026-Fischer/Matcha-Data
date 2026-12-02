import numpy as np
import pandas as pd
import pytest

from flavortrends import foundation, trend_persistence, confidence_verdict


def test_seuils_de_confiance():
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 1, 5000)
    y = (rng.uniform(0, 1, 5000) < p).astype(int)        # probabilité bien calibrée
    th = confidence_verdict.choose_thresholds(p, y, target_d=0.90, target_b=0.80)
    # probabilités calibrées : justesse au-dessus de t = (1 + t) / 2, en dessous de t = 1 - t / 2
    assert 0.77 <= th["durable"] <= 0.83                 # (1 + 0,8) / 2 = 0,90
    assert 0.36 <= th["buzz"] <= 0.42                    # 1 - 0,4 / 2 = 0,80
    v = confidence_verdict.verdicts(p, th)
    rep = confidence_verdict.confidence_report(y, v)
    assert rep["durable"]["justes"] >= 0.88 and rep["buzz"]["justes"] >= 0.78
    assert abs(rep["durable"]["couverture"] + rep["buzz"]["couverture"] + rep["incertain"]["couverture"] - 1) < 1e-9


def test_objectif_inatteignable_pas_de_verdict():
    p = np.linspace(0, 1, 1000)
    y = np.ones(1000, dtype=int)                          # aucun buzz : « buzz probable » impossible
    th = confidence_verdict.choose_thresholds(p, y)
    assert th["buzz"] is None and th["durable"] is not None
    assert "buzz" not in set(confidence_verdict.verdicts(p, th))


def test_purge_issue_connue_avant_la_coupure():
    lab = pd.DataFrame({"alert_month": pd.to_datetime(["2017-06-01", "2018-02-01", "2018-06-01"])})
    kept = confidence_verdict.known_before(lab, pd.Timestamp("2019-01-01"))
    assert list(kept["alert_month"].dt.strftime("%Y-%m")) == ["2017-06"]   # 2018-02 + 12 mois = 2019-02 : exclu


class FakeChronos:
    """Prévoit que la courbe reste à son dernier niveau (pas de modèle à télécharger dans les tests)."""

    def predict_quantiles(self, context, prediction_length, quantile_levels):
        import torch
        last = torch.stack([c[-1] for c in context])
        q = last[:, None, None].repeat(1, prediction_length, len(quantile_levels))
        q[:, :, 0] *= 0.8
        q[:, :, -1] *= 1.2
        return q, q[:, :, 1]


def test_variables_chronos_sans_futur():
    pytest.importorskip("torch")          # extra optionnel « foundation »
    months = pd.date_range("2010-01-01", periods=96, freq="MS")
    v = np.array([10.0] * 60 + list(np.linspace(10, 40, 6)) + [40.0] * 30)
    panel = pd.DataFrame({"geo": "FR", "flavor_id": "matcha", "month": months, "search_monthly": v,
                          "wiki_share": np.nan, "launch_share": np.nan, "imports_kg": np.nan})
    for h in (0, 3, 6):
        cases = v3.build_cases(panel, horizon=h)
        out = foundation.chronos_features(cases, panel, pipeline=FakeChronos())
        assert out[foundation.CHRONOS].notna().all().all()
        assert (out["chronos_kept_q10"] <= out["chronos_kept_q90"]).all()
    # même résultat si on coupe la série juste après la date de décision : Chronos ne voit pas le futur
    cases = v3.build_cases(panel, horizon=3)
    cut = panel[panel["month"] <= cases["month"].max()]
    a = foundation.chronos_features(cases, panel, pipeline=FakeChronos())[foundation.CHRONOS]
    b = foundation.chronos_features(cases, cut, pipeline=FakeChronos())[foundation.CHRONOS]
    pd.testing.assert_frame_equal(a, b)
