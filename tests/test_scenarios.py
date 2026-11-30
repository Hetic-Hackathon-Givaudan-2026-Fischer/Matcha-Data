import pandas as pd

from flavortrends import scenarios as scn


def row(**kw):
    base = {"geo": "WORLD", "flavor_id": "ube", "evol_3 mois": 0.66, "direction_3 mois": "hausse",
            "confiance_3 mois": "très sûre", "evol_12 mois": 0.045, "bas_12 mois": -0.42, "haut_12 mois": 0.74}
    return pd.Series({**base, **kw})


def test_texte_calcule_accorde_au_signe():
    t = scn.fallback("Ube", {"haut": 0.74, "central": 0.0, "bas": 0.05}, row(), [])
    assert "progresserait de +74 %" in t["haut"] and "resterait stable" in t["central"]
    assert "progresserait de +5 %" in t["bas"]                       # bas positif : pas « reculerait »
    assert "nan" not in t["a_surveiller"]
    t2 = scn.fallback("Ube", {"haut": 0.1, "central": 0.0, "bas": -0.2}, row(**{"direction_3 mois": float("nan")}), [])
    assert "direction non tranchée" in t2["a_surveiller"]


def test_arrondi_unique():
    assert scn._pct(0.045) == "+5 %" and scn._pct(-0.425) == "-43 %" and scn._pct(None) == "n.d."


def test_controles_des_textes_de_l_ia():
    facts, _ = scn.facts_for(row(), "Ube", "monde", pd.DataFrame(), pd.DataFrame())
    fig = {"haut": 0.74, "central": 0.045, "bas": -0.42}
    ok = {"haut": "Ube progresserait de 74 % dans le scénario haut.", "central": "Ube progresserait de 5 % au centre.",
          "bas": "Ube reculerait de 42 % dans le scénario bas.", "a_surveiller": "La hausse à 3 mois est très sûre."}
    assert scn.problems(ok, facts, "Ube", fig) == []
    mix = {**ok, "central": "Ube progresserait de 74 % dans 12 mois."}            # chiffre du scénario haut
    assert any("autre scénario" in p for p in scn.problems(mix, facts, "Ube", fig))
    cause = {**ok, "bas": "Ube reculerait de 42 %, probablement due à une baisse de la confiance des consommateurs."}
    assert any("inventées" in p for p in scn.problems(cause, facts, "Ube", fig))
    invent = {**ok, "haut": "Ube progresserait de 74 %, soit 120 000 produits."}
    assert any("absents des faits" in p for p in scn.problems(invent, facts, "Ube", fig))
    labels = {**ok, "haut": "Ube progresserait de 74 %. a_surveiller : la persistance de la hausse."}
    assert any("étiquettes" in p for p in scn.problems(labels, facts, "Ube", fig))
    hors = {**ok, "haut": "Ube progresserait de 74 %, porté par la demande des restaurants."}   # non mesuré
    assert any("ne mesurent pas" in p for p in scn.problems(hors, facts, "Ube", fig))
    passe = {**ok, "a_surveiller": "Les recherches ont progressé de +66 % dans 3 mois."}   # prévision = fait ?
    assert any("fait passé" in p for p in scn.problems(passe, facts, "Ube", fig))
    sens = {**ok, "bas": "Ube progresserait de -42 % dans le scénario bas."}       # verbe contraire au chiffre
    assert any("mauvais sens" in p for p in scn.problems(sens, facts, "Ube", fig))
    balise = {**ok, "a_surveiller": "Les recherches progresseraient de [CHIFFRE] dans trois mois."}  # jamais rempli
    assert any("laissé dans a_surveiller" in p for p in scn.problems(balise, facts, "Ube", fig))


def test_chiffre_insere_par_le_code():
    fig = {"haut": 0.74, "central": 0.045, "bas": -0.42}
    cand = {"haut": "Ube progresserait de +[CHIFFRE] sur un an.", "central": "Ube progresserait de [CHIFFRE] %.",
            "bas": "Ube reculerait de [CHIFFRE] (scénario prudent).", "a_surveiller": "La hausse à 3 mois."}
    out, pb = scn.fill(cand, fig)
    assert pb == []
    assert out["haut"] == "Ube progresserait de +74 % sur un an." and out["central"] == "Ube progresserait de +5 %."
    assert out["bas"] == "Ube reculerait de -42 % (scénario prudent)."
    _, pb = scn.fill({**cand, "central": "Ube progresserait de 74 % ou [CHIFFRE]."}, fig)
    assert any("aucun autre nombre" in p for p in pb)
    _, pb = scn.fill({**cand, "haut": "Ube progresserait fortement."}, fig)
    assert any("exactement une fois" in p for p in pb)


def test_tolerances_sures_du_remplissage():
    fig = {"haut": 0.2, "central": 0.031, "bas": -0.15}
    base = {"a_surveiller": "La direction à 3 mois."}
    # durées tolérées, variantes de la balise reconnues, chiffre exact écrit en clair remis au format commun
    out, pb = scn.fill({**base, "haut": "Ube progresserait de {CHIFFRE} sur 12 mois.",
                        "central": "Ube progresserait de 3 % en 1 an.", "bas": "Ube reculerait de [chiffre %]."}, fig)
    assert pb == []
    assert out["haut"] == "Ube progresserait de +20 % sur 12 mois." and out["central"] == "Ube progresserait de +3 % en 1 an."
    assert out["bas"] == "Ube reculerait de -15 %."
    # le chiffre d'un AUTRE scénario n'est pas un remplacement accepté ; 120 % n'est pas 20 % ; « chiffre » est un mot
    _, pb = scn.fill({**base, "haut": "Ube progresserait de 15 % sur un an.", "central": "Ube : [CHIFFRE].",
                      "bas": "Ube reculerait de [CHIFFRE] puis de [CHIFFRE]."}, fig)
    assert any("haut doit contenir" in p for p in pb) and any("bas doit contenir" in p for p in pb)
    out, pb = scn.fill({**base, "haut": "Ube progresserait de 120 % sur un an.", "central": "Ube : [CHIFFRE].",
                        "bas": "Le chiffre de Ube reculerait de [CHIFFRE]."}, fig)
    assert [p for p in pb if "haut" in p] and not [p for p in pb if "bas" in p]
    assert out["bas"] == "Le chiffre de Ube reculerait de -15 %."


def test_scenario_complet_avec_ia_simulee(monkeypatch, tmp_path):
    monkeypatch.setattr(scn, "OUT_DIR", tmp_path)
    reply = {"haut": "Ube progresserait de [CHIFFRE] sur un an dans ce scénario.",
             "central": "Ube progresserait de [CHIFFRE] sur un an, la trajectoire attendue.",
             "bas": "Ube reculerait de [CHIFFRE] sur un an si l'intérêt retombe.",
             "a_surveiller": "La direction à 3 mois, en hausse très sûre, indique le scénario."}
    monkeypatch.setattr(scn.analyst, "call_llm", lambda *a, **k: (reply, "{}"))
    monkeypatch.setattr(scn.analyst, "_language", lambda s: "fr")
    res = scn.scenario(row(), "Ube", "monde", pd.DataFrame(), pd.DataFrame(), model="fake")
    assert res["generated_by"] == "llm", res["llm_error"]
    assert "+74 %" in res["textes"]["haut"] and "-42 %" in res["textes"]["bas"]
    again = scn.scenario(row(), "Ube", "monde", pd.DataFrame(), pd.DataFrame(), model="fake")
    assert again["cached"]
