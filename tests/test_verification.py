"""Vérification après le test : dates, rien du futur, fenêtres pas encore observées jamais comptées, IC honnête."""
import numpy as np
import pandas as pd

from flavortrends import forecast as fc
from flavortrends import verification as ve


def test_dates_apres_le_test():
    o = ve.origins_after_test(pd.Timestamp("2026-10-01"))
    assert [x.strftime("%Y-%m") for x in o] == ["2026-01", "2026-07"]       # juillet : août-octobre observés
    assert [x.strftime("%Y-%m") for x in ve.origins_after_test(pd.Timestamp("2026-09-01"))] == ["2026-01"]
    assert len(ve.origins_after_test(pd.Timestamp("2026-03-01"))) == 0      # aucune fenêtre encore complète


def test_rien_du_futur_et_fenetres_partielles_ignorees():
    d = pd.date_range("2018-01-01", "2026-10-01", freq="MS")
    s = pd.Series(np.linspace(20, 60, len(d)), index=d)
    js = ve.jobs({("FR", "matcha"): s}, pd.DatetimeIndex(["2026-07-01"]))
    assert len(js) == 1 and js[0]["y"][-1] == s["2026-07-01"]              # historique coupé à l'origine
    assert np.isfinite(js[0]["actual"][:3]).all() and np.isnan(js[0]["actual"][3:]).all()
    stats = [tuple(np.full(fc.H, 50.0) for _ in range(5))]
    q = np.full((1, fc.H, 3), 50.0)
    rows = ve.backtest_rows(js, stats, q)
    assert set(rows["fenetre"]) == {"3 mois"}                               # 6 et 12 mois : pas encore connus
    assert set(rows["methode"]) == set(fc.MODELS)


def test_intervalle_de_confiance_et_resume():
    assert ve.wilson(0, 0) is None
    lo, hi = ve.wilson(104, 116)
    assert lo < 104 / 116 < hi and hi - lo > 0.08                          # peu de cas : intervalle large
    rep = pd.DataFrame({"fenetre": ["3 mois"] * 4, "direction": ["hausse", "baisse", None, "hausse"],
                        "juste": [True, True, None, False], "confiance": ["sûre", "très sûre", "incertaine", "sûre"],
                        "prevu": [0.2, -0.3, 0.05, 0.1], "reel": [0.3, -0.2, 0.0, -0.1],
                        "comme_l_an_dernier": [0.0, 0.0, 0.0, 0.0], "dans_fourchette": [True, True, True, False],
                        "origine": ["2026-01"] * 4})
    s = ve.summarize(rep)["3 mois"]
    assert (s["previsions"], s["annoncees"], s["justes"]) == (4, 3, 2)
    assert s["par_confiance"]["sûre"] == {"annoncees": 2, "justes": 1, "taux": 0.5}
    assert ve.months_checked(rep) == ["2026-02", "2026-04"]
