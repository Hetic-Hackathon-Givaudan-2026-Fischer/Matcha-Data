import numpy as np
import pandas as pd

from flavortrends import leadlag as ll


def test_decalage_retrouve_sur_series_synthetiques():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2010-01-01", periods=180, freq="MS")
    search, target = {}, {}
    for k in range(8):
        # marche aléatoire positive : chaque arôme a sa propre histoire
        x = np.exp(np.cumsum(rng.normal(0, 0.08, 186)))
        search[("FR", f"a{k}")] = pd.Series(x[6:], index=idx)
        target[("FR", f"a{k}")] = pd.Series(x[:-6] * np.exp(rng.normal(0, 0.02, 180)), index=idx)  # en retard de 6 mois
    res = ll.analyse(search, target)
    assert res["meilleur_decalage_mois"] == 6
    assert res["r_au_meilleur_decalage"] > 0.8 and abs(res["r_hasard_au_meilleur_decalage"]) < 0.3


def test_mensualisation():
    s = pd.Series([1.0, 3.0, 5.0], index=pd.to_datetime(["2024-01-07", "2024-01-14", "2024-02-04"]))
    m = ll.monthly(s)
    assert list(m) == [2.0, 5.0] and m.index[0] == pd.Timestamp("2024-01-01")
