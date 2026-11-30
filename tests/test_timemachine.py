"""Machine à remonter le temps : mêmes règles que le site, vagues choisies sur la réalité seule, aucun niveau Google."""
import numpy as np
import pandas as pd

from flavortrends import timemachine as tm


def _row(geo, fid="cherry", origine="2023-01", fenetre="3 mois", prevu=0.2, reel=0.5, direction="hausse",
         confiance="sûre", base=20.0):
    juste = None if direction is None else (direction == "hausse") == (reel > 0)
    return {"geo": geo, "flavor_id": fid, "origine": origine, "fenetre": fenetre, "prevu": prevu, "reel": reel,
            "comme_l_an_dernier": 0.0, "direction": direction, "confiance": confiance if direction else "incertaine",
            "juste": juste, "dans_fourchette": True, "base": base, "bas": prevu - 0.2, "haut": prevu + 0.2}


def test_direction_contraire_a_la_prevision_jamais_annoncee():
    rep = tm.coherent(pd.DataFrame([_row("FR", prevu=-0.05, direction="hausse"), _row("DE")]))
    fr, de = rep.iloc[0], rep.iloc[1]
    assert pd.isna(fr["direction"]) and pd.isna(fr["juste"]) and fr["confiance"] == "incertaine"
    assert de["direction"] == "hausse" and de["juste"]


def test_vagues_choisies_sur_la_realite_rates_compris():
    rows = [_row(g, reel=0.6, direction=None) for g in ("FR", "DE", "ES", "IT")]      # vague non vue
    rows += [_row(g, fid="vanilla", reel=0.6) for g in ("FR", "DE")]                  # vague vue, plus petite
    rows += [_row("GB", fid="vanilla", reel=-0.95, base=30.0)]                         # rupture : exclue
    rows += [_row("US", fid="vanilla", reel=0.9, base=3.0)]                            # volume trop faible
    rep = tm.coherent(pd.DataFrame(rows))
    v = tm.waves(rep, n_up=5, n_down=5)
    up = [x for x in v if x["sens"] == "hausse"]
    assert [x["flavor_id"] for x in up] == ["cherry", "vanilla"]      # classées sur le nombre de pays en vague
    assert up[0]["pays_en_vague"] == 4 and up[0]["vus_a_l_avance"] == 0
    assert up[1]["pays_en_vague"] == 2 and up[1]["vus_a_l_avance"] == 2
    assert not [x for x in v if x["sens"] == "baisse"]                # la chute à zéro n'est pas une vague


def test_score_compte_toutes_les_previsions():
    rep = tm.coherent(pd.DataFrame([_row("FR"), _row("DE", reel=-0.1), _row("ES", direction=None)]))
    s = tm.score(rep)["3 mois"]
    assert s == {"previsions": 3, "annoncees": 2, "justes": 1, "dans_fourchette": 1.0}


def test_courbes_publiees_en_indice_jamais_en_niveau_google():
    months = pd.date_range("2016-01-01", periods=24, freq="MS")
    series = {("FR", "cherry"): pd.Series(np.linspace(10, 40, 24), index=months)}
    rep = tm.coherent(pd.DataFrame([_row("FR", origine="2017-06")]))
    f = tm.flavor_file("cherry", "Cerise", rep, series, months)
    curve = np.array(f["courbes"]["FR"], dtype=float)
    assert abs(curve.mean() - 100) < 0.5                              # indice : 100 = moyenne de la période
    row = dict(zip(f["champs"], f["previsions"]["FR"]["2017-06"]["3 mois"]))
    assert abs(row["base"] - 20.0 / 25.0 * 100) < 0.01                # même échelle que la courbe
    assert row["direction"] == "hausse" and row["juste"] is True and row["rupture"] is False
