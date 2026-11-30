import numpy as np
import pandas as pd

from flavortrends import diffusion as dif


def panel_with_lead(lead=2, n=15, length=200, seed=0):
    """Le pays A précède le pays B de `lead` mois sur chaque arôme (plus du bruit)."""
    rng = np.random.default_rng(seed)
    months = pd.date_range("2004-01-01", periods=length, freq="MS")
    rows = []
    for k in range(n):
        base = 30 + np.cumsum(rng.normal(0, 2, length + lead))
        a, b = base[lead:], base[:-lead]
        for geo, v in (("JP", a), ("ES", b + rng.normal(0, 0.5, length))):
            rows.append(pd.DataFrame({"geo": geo, "flavor_id": f"f{k}", "date": months, "value": np.clip(v, 6, None)}))
    return pd.concat(rows, ignore_index=True)


def test_avance_retrouvee_et_comparee_au_hasard():
    panel, months = dif.growth_panel(panel_with_lead(lead=2))
    r = dif.pair_lead(panel, "ES", "JP", np.random.default_rng(0))
    assert r["avance_mois"] == -2                       # JP (b) précède ES (a) de 2 mois
    assert r["r"] > 0.5 and abs(r["r_hasard"]) < 0.2
    pairs = dif.leader_pairs(pd.DataFrame([r]))
    assert pairs.iloc[0]["meneur"] == "JP" and pairs.iloc[0]["suiveur"] == "ES"


def test_decollages_et_taux_de_suivi():
    months = pd.date_range("2010-01-01", periods=60, freq="MS")
    take = pd.DataFrame({"geo": ["JP", "ES", "JP"], "flavor_id": ["a", "a", "b"],
                         "month": [months[10], months[15], months[30]]})
    r = dif.follow_rate(take, "JP", "ES", "2010-01-01", "2014-12-01")
    assert r["decollages_meneur"] == 2 and r["suivis_12_mois"] == 0.5     # « a » suivi, « b » non
    # une courbe qui double en un an et reste haute : un seul décollage
    gr = {("FR", "x"): np.r_[np.zeros(20), np.full(10, np.log(2.5)), np.zeros(30)]}
    t = dif.takeoffs(gr, months)
    assert len(t) == 1 and t.iloc[0]["month"] == months[20]
