"""Cycle de vie : règles fixées, rien du futur, preuves calculées sur toutes les étapes."""
import numpy as np
import pandas as pd

from flavortrends import lifecycle as lc


def test_regles_des_etapes():
    assert lc.stage(30, 20, 9, 30) == "d"          # ×3,3 en 3 ans, à son plus haut
    assert lc.stage(30, 25, 20, 32) == "c"         # ×1,5 en 3 ans, à 94 % du plus haut
    assert lc.stage(30, 30, 31, 35) == "m"         # stable, à 86 % du plus haut
    assert lc.stage(15, 12, 30, 40) == "r"         # sous 70 % du plus haut mais +25 % sur un an
    assert lc.stage(15, 16, 30, 40) == "x"         # sous son plus haut, sans reprise
    assert lc.stage(2, 2, 1, 5) == lc.NONE         # volume trop faible
    assert lc.stage(30, 20, np.nan, 30) == lc.NONE  # moins de 4 ans d'historique


def test_aucune_information_du_futur():
    rng = np.random.default_rng(0)
    y = np.abs(np.cumsum(rng.normal(0.3, 2, 160))) + 5
    before, _ = lc.series_codes(y[:120])
    after, _ = lc.series_codes(np.concatenate([y[:120], y[120:] * 5]))   # un futur très différent
    assert after[:120] == before


def test_preuves_par_periode_et_par_etape():
    months = pd.date_range("2004-01-01", periods=240, freq="MS")
    rows = []
    for g, slope in (("FR", 0.5), ("DE", -0.1), ("WORLD", 0.5)):
        v = np.maximum(10 + slope * np.arange(240), 4)
        rows += [{"geo": g, "flavor_id": "matcha", "date": d, "value": x} for d, x in zip(months, v)]
    codes, ev, m = lc.build(pd.DataFrame(rows))
    assert set(codes["matcha"]) == {"FR", "DE", "WORLD"}
    assert "WORLD" not in set(ev["geo"])                               # preuves : pays seulement
    p = lc.evidence(ev)
    assert set(p) == {"mise_au_point_2008_2018", "test_2019_2025"}
    assert p["test_2019_2025"]["tous"]["cas"] == len(ev[ev["mois"] >= lc.TEST_START])
    assert set(lc.STAGES.values()) <= set(p["test_2019_2025"])
