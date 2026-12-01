import numpy as np
import pandas as pd
import pytest

from flavortrends import forecast as fc


def seasonal(n=120, level=30.0, amp=10.0, trend=0.0, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    return level + trend * t + amp * np.sin(2 * np.pi * t / 12) + rng.normal(0, 0.5, n)


def series_dict(values: dict, start="2008-01-01"):
    return {k: pd.Series(v, index=pd.date_range(start, periods=len(v), freq="MS")) for k, v in values.items()}


def test_references_simples():
    y = np.arange(1, 37, dtype=float)
    assert (fc.f_naive(y) == 36).all()
    assert list(fc.f_snaive(y)) == list(range(25, 37))
    assert np.allclose(fc.f_mean12(y), np.mean(range(25, 37)))


def test_lissage_et_theta_suivent_une_saison_nette():
    y = seasonal(120)
    truth = seasonal(132)[120:]
    for f in (fc.f_ets, fc.f_theta):
        p = f(y)
        assert p.shape == (12,) and (p >= 0).all()
        assert np.mean(np.abs(p - truth)) < 6          # bien meilleur que l'amplitude de la saison (10)


def test_aucune_fuite_du_futur():
    """Les historiques donnés aux méthodes s'arrêtent à l'origine ; la réalité comparée commence le mois suivant."""
    full = series_dict({("FR", "a"): seasonal(150)})
    js = fc.jobs(full, pd.DatetimeIndex(["2014-01-01"]))
    assert len(js) == 1
    j = js[0]
    origin_pos = full[("FR", "a")].index.get_loc(pd.Timestamp("2014-01-01"))
    assert len(j["y"]) == origin_pos + 1
    assert np.allclose(j["actual"], full[("FR", "a")].to_numpy()[origin_pos + 1:origin_pos + 13])
    cut = series_dict({("FR", "a"): seasonal(150)[:origin_pos + 13]})     # on retire tout ce qui suit
    j2 = fc.jobs(cut, pd.DatetimeIndex(["2014-01-01"]))[0]
    assert np.allclose(fc.f_ets(j["y"]), fc.f_ets(j2["y"]))


def test_rejeu_et_resume_sans_chronos():
    s = series_dict({("FR", f"a{k}"): seasonal(150, seed=k, trend=0.1 * k) for k in range(4)})
    df = fc.run(s, pd.DatetimeIndex(["2013-01-01", "2014-01-01"]), pipeline=None, n_jobs=1)
    assert set(df["methode"]) == set(fc.MODELS) and set(df["fenetre"]) == set(fc.WINDOWS)
    summ = fc.summarize(df)
    ets = summ[(summ["methode"] == "lissage exponentiel")]["MASE"].mean()
    naive = summ[(summ["methode"] == "dernier mois")]["MASE"].mean()
    assert ets < naive                                   # courbe saisonnière : la saison doit être apprise


def test_poids_optimises_sur_le_passe():
    s = series_dict({("FR", f"a{k}"): seasonal(150, seed=k, trend=0.1 * k) for k in range(4)})
    df = fc.run(s, pd.DatetimeIndex(["2013-01-01", "2014-01-01"]), pipeline=None, n_jobs=1)
    w = fc.optimize_weights(df, step=0.25)
    assert set(w) == set(fc.WINDOWS) and all(abs(sum(v) - 1) < 1e-9 for v in w.values())
    ev = fc.evaluate_weights(df, w)
    assert all(v["MASE"] <= v["MASE_comme_l_an_dernier"] + 1e-9 for v in ev.values())   # jamais pire, à l'apprentissage


def test_niveaux_de_confiance_de_la_direction():
    assert fc.direction_confidence(0.20, 0.60, "3 mois") == ("hausse", "très sûre")
    assert fc.direction_confidence(0.05, 0.40, "3 mois") == ("hausse", "sûre")
    assert fc.direction_confidence(-0.50, -0.20, "3 mois") == ("baisse", "très sûre")
    assert fc.direction_confidence(-0.10, 0.30, "3 mois") == (None, "incertaine")     # zone des deux côtés
    assert fc.direction_confidence(0.30, 0.60, "6 mois") == ("hausse", "sûre")        # pas de « très sûre » à 6 mois
    assert fc.direction_confidence(0.30, 0.60, "12 mois") == (None, "incertaine")     # 12 mois : jamais de verdict


def test_courbes_coherentes_avec_les_fenetres_publiees():
    """La courbe mois par mois redonne, en moyenne sur chaque fenêtre, l'évolution publiée par current()."""
    pytest.importorskip("torch")          # extra optionnel « foundation »
    s = series_dict({("FR", f"a{k}"): seasonal(150, seed=k, trend=0.2 * k) for k in range(3)})
    w = {"3 mois": [0.1, 0.3, 0.5, 0.1], "6 mois": [0.1, 0.2, 0.5, 0.2], "12 mois": [0.0, 0.3, 0.3, 0.4]}

    class FakeChronos:            # quantiles fixes autour de la saisonnalité de la dernière année
        def predict_quantiles(self, chunk, prediction_length, quantile_levels):
            import torch
            base = torch.stack([c[-12:] for c in chunk])
            return torch.stack([base * 0.8, base, base * 1.2], dim=-1), None

    cur = fc.current(s, fc.WEIGHTED, pipeline=FakeChronos(), band_scale=1.05, weights=w, n_jobs=1)
    cv = {(c["geo"], c["flavor_id"]): c for c in fc.curves(s, w, pipeline=FakeChronos(), band_scale=1.05, n_jobs=1)}
    for _, row in cur.iterrows():
        c = cv[(row["geo"], row["flavor_id"])]
        y = s[(row["geo"], row["flavor_id"])].to_numpy()
        base100 = y[-12:].mean() / 100
        for wname, (a, b) in fc.WINDOWS.items():
            p = np.mean(c["prevision"][a - 1:b]) * base100
            assert abs(p / fc.yoy_base(y, a, b) - 1 - row[f"evol_{wname}"]) < 0.01   # arrondi à 0,1 point d'indice
        assert all(lo <= p <= hi for lo, p, hi in zip(c["bas"], c["prevision"], c["haut"]))
        assert len(c["historique"]) == 36 and len(c["prevision"]) == 12


def test_etude_de_cas_rejoue_la_regle_publiee():
    from flavortrends import casestudy as cs
    s = series_dict({("FR", f"a{k}"): seasonal(150, seed=k, trend=0.3 * k) for k in range(3)})
    df = fc.run(s, pd.DatetimeIndex(["2013-01-01", "2014-01-01"]), pipeline=None, n_jobs=1)
    # pas de Chronos ici : on prend « comme l'an dernier » comme fourchette centrale, ±20 %
    ch = df[df["methode"] == "comme l'an dernier"].copy()
    ch["methode"], ch["bas"], ch["haut"] = "chronos", ch["prevu"] * 0.8, ch["prevu"] * 1.2
    df = pd.concat([df[df["methode"] != "chronos"], ch])
    w = {f: [0.25, 0.25, 0.25, 0.25] for f in fc.WINDOWS}
    rep = cs.replay(df, s, w, band_scale=1.0)
    assert len(rep) == 3 * 2 * 3
    ok = rep[rep["direction"].notna()]
    assert ((ok["direction"] == "hausse") == (ok["reel"] > 0)).eq(ok["juste"].astype(bool)).all()
    assert (rep.loc[rep["fenetre"] == "12 mois", "direction"].isna()).all()     # jamais de direction à 12 mois
    summ = cs.summarize(rep)
    assert set(summ) == set(fc.WINDOWS) and summ["3 mois"]["previsions"] == 6


def test_zone_ajustee_au_niveau_prevu():
    assert fc.level_class(-0.5) == 0 and fc.level_class(-0.2) == 0 and fc.level_class(-0.1) == 1
    assert fc.level_class(0.0) == 1 and fc.level_class(0.1) == 2 and fc.level_class(0.6) == 4
    assert fc.level_class(float("nan")) is None
    table = {"3 mois": {"0": 2.0, "2": 0.8}}
    assert fc.band_factor(table, "3 mois", -0.4, 1.05) == 2.0
    assert fc.band_factor(table, "3 mois", 0.1, 1.05) == 0.8
    assert fc.band_factor(table, "6 mois", 0.1, 1.05) == 1.05 and fc.band_factor(None, "3 mois", 0.1, 1.05) == 1.05
    # réglage : une classe où la réalité sort souvent de la zone reçoit un facteur plus grand
    rng = np.random.default_rng(0)
    n = 400
    frame = pd.DataFrame({"fenetre": "3 mois", "chronos": 100.0, "bas": 90.0, "haut": 110.0, "point": 100.0,
                          "yoy_base": 100.0, "classe": np.repeat([1, 2], n // 2),
                          "reel": np.r_[100 + rng.normal(0, 20, n // 2), 100 + rng.normal(0, 5, n // 2)]})
    t = fc.calibrate_band_by_level(frame, default=1.0, min_cases=50)["3 mois"]
    assert t["1"] > 1.5 and t["2"] < 1.0                      # large là où il faut, plus serrée ailleurs
    ev = fc.evaluate_band(frame, {"3 mois": t}, 1.0)["3 mois"]
    assert ev["par_classe"]["1"] >= 0.8 and ev["par_classe"]["2"] >= 0.8


def test_une_fiche_ne_se_contredit_jamais():
    df = pd.DataFrame([
        # pumpkin spice (Suisse) : +153 % publié, « baisse sûre » d'après Chronos, fourchette sans le chiffre
        {"evol_6 mois": 1.531, "bas_6 mois": 1.344, "haut_6 mois": 1.506, "direction_6 mois": "baisse",
         "confiance_6 mois": "sûre"},
        {"evol_6 mois": 0.20, "bas_6 mois": 0.05, "haut_6 mois": 0.40, "direction_6 mois": "hausse",
         "confiance_6 mois": "sûre"},
    ])
    out = fc.coherent(df)
    assert pd.isna(out.loc[0, "direction_6 mois"]) and out.loc[0, "confiance_6 mois"] == "incertaine"
    assert out.loc[0, "bas_6 mois"] <= 1.531 <= out.loc[0, "haut_6 mois"]
    assert out.loc[1].to_dict() == df.loc[1].to_dict()          # une fiche cohérente n'est pas touchée
