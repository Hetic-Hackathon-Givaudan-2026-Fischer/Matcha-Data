"""Calendrier : tendance retirée, classes fixées, pic retrouvé mesuré par classe."""
import numpy as np
import pandas as pd

from flavortrends import seasonality as se


def _series(geo, fid, start, years, season, growth=0.0, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    d = pd.date_range(f"{start}-01-01", periods=12 * years, freq="MS")
    trend = 20 * (1 + growth) ** (np.arange(len(d)) / 12)
    v = trend * np.tile(season, years) * (1 + rng.normal(0, noise, len(d)))
    return pd.DataFrame({"geo": geo, "flavor_id": fid, "date": d, "value": np.maximum(v, 0)})


SUMMER = np.array([.5, .55, .6, .8, 1.4, 1.9, 2.1, 1.5, .9, .6, .5, .45])
FLAT = np.ones(12)


def test_la_tendance_ne_se_deguise_pas_en_saison():
    """Un arôme sans saison qui double chaque année ne doit pas « culminer en décembre »."""
    t = se._frame(_series("FR", "matcha", 2015, 8, FLAT, growth=1.0))
    r = se.year_ratios(t, range(2016, 2022))
    p = se.profile(r)
    assert p.max() / p.min() < 1.05 and se.classify(p, se.regularity(r)) == "peu saisonnier"


def test_classes_et_mois_de_pic():
    t = se._frame(_series("FR", "watermelon", 2010, 10, SUMMER, noise=0.03))
    r = se.year_ratios(t, range(2011, 2019))
    p = se.profile(r)
    assert int(np.argmax(p)) + 1 == 7 and se.classify(p, se.regularity(r)) == "très saisonnier"
    assert se.rise_start(p) + 1 == 5                      # au-dessus du mois moyen à partir de mai
    assert se.circ(0, 11) == 1 and se.circ(2, 8) == 6     # distance entre mois sur le cercle de l'année


def test_preuves_par_classe_et_publication_sans_nan():
    trends = pd.concat([_series("FR", "watermelon", 2009, 17, SUMMER, noise=0.05),
                        _series("DE", "vanilla", 2009, 17, FLAT, noise=0.2, seed=1),
                        _series("FR", "zero", 2009, 17, FLAT * 0)])          # série vide : jamais de NaN publié
    ev = se.evaluate(trends)
    assert ev["très saisonnier"]["pic_a_un_mois"] == 1.0 and ev["hasard"]["un_mois"] == 0.25
    cal, period = se.current(trends)
    assert cal["watermelon"]["FR"]["pic"] == 7 and "zero" not in cal
