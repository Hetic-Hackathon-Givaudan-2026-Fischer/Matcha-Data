"""Jour 5 : observatoire (prévisions, durabilité, diffusion, scénarios) et routes API, sur un petit jeu contrôlé."""
import json

import pytest
from fastapi.testclient import TestClient

from flavortrends import api, outlook


def _write(root, name, obj):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


@pytest.fixture()
def sample(tmp_path, monkeypatch):
    row = {"geo": "FR", "flavor_id": "matcha", "last_month": "2026-10-01", "methode": "combinaison pondérée",
           "evol_3 mois": 0.25, "direction_3 mois": "hausse", "confiance_3 mois": "très sûre",
           "bas_3 mois": 0.16, "haut_3 mois": 0.4,
           "evol_6 mois": 0.1, "direction_6 mois": None, "confiance_6 mois": "incertaine",
           "bas_6 mois": -0.1, "haut_6 mois": 0.3,
           "evol_12 mois": 0.05, "direction_12 mois": None, "confiance_12 mois": "incertaine",
           "bas_12 mois": -0.2, "haut_12 mois": 0.35}
    low = {**row, "flavor_id": "yuzu", "evol_3 mois": -0.3, "direction_3 mois": "baisse", "confiance_3 mois": "sûre"}
    _write(tmp_path, "forecast/previsions.json", [row, low])
    _write(tmp_path, "forecast/forecast_metrics.json", {
        "confiance_direction": {"3 mois": [{"niveau": "très sûre", "marge": 0.15, "justesse_test_2019_2025": 0.983},
                                           {"niveau": "sûre", "marge": 0.0, "justesse_test_2019_2025": 0.948}]},
        "sens_annee_sur_annee_test": {"3 mois": 0.89, "6 mois": 0.79, "12 mois": 0.68},
        "couverture_zone_80_test": {"3 mois": 0.84, "6 mois": 0.8, "12 mois": 0.83},
        "combinaison_ponderee_test": {"3 mois": {"gain": 0.38}}, "methode_choisie": "combinaison pondérée"})
    _write(tmp_path, "v4/v4_metrics.json", {"horizons": {"3": {"test_2019_2025": {
        "auc": 0.74, "durable": {"justes": 0.895}, "buzz": {"justes": 0.66}, "taux_durables": 0.75}}}})
    (tmp_path / "v4" / "v4_hausses_en_cours.csv").write_text(
        "geo,flavor_id,alert_month,avis,p_durable,verdict\nFR,matcha,2026-07-01,à +3 mois,0.93,durable\n",
        encoding="utf-8")
    _write(tmp_path, "diffusion/radar.json", [{"flavor_id": "matcha", "decollage": "JP",
                                               "date_decollage": "2026-06-01", "a_surveiller": "FR",
                                               "avance_typique_mois": 2, "suivi_12_mois_mesure": 0.19,
                                               "taux_de_base": 0.06, "gain": 3.2}])
    _write(tmp_path, "diffusion/diffusion.json", {"pays_en_avance": {"JP": 9}, "test_2019_2025": {"suivi_12_mois": 0.07}})
    raw = outlook.bundle.__wrapped__                       # version sans cache, lue dans le dossier de test
    monkeypatch.setattr(outlook, "bundle", lambda: raw(tmp_path))
    return tmp_path


def test_fiche_prevision_avec_fiabilite(sample):
    c = outlook.forecast_card("FR", "matcha")
    h3 = c["horizons"][0]
    assert h3["direction"] == "hausse" and h3["justesse_mesuree"] == 0.983
    assert c["horizons"][1]["justesse_mesuree"] is None                 # incertaine : aucune fiabilité affichée
    assert c["durabilite_hausse_en_cours"]["justesse_mesuree"] == 0.895
    assert c["radar_diffusion"][0]["decollage_pays"] == "JP"


def test_classement_et_filtre_de_confiance(sample):
    all_ = outlook.forecast_list("FR", "3 mois")
    assert [x["flavor_id"] for x in all_] == ["matcha", "yuzu"]          # trié par évolution
    assert [x["flavor_id"] for x in outlook.forecast_list("FR", "3 mois", "sûre")] == ["yuzu"]


def test_scenarios_sans_llm_et_cache_controle(sample):
    s = outlook.scenarios_card("FR", "matcha")
    assert s["generated_by"] == "fallback" and "+5 %" in s["textes"]["central"]
    # un texte IA en cache mais qui ne passe plus les contrôles (étiquette recopiée) n'est pas servi
    from flavortrends import scenarios as scn
    b = outlook.bundle()
    facts, _ = scn.facts_for(b["fc"].iloc[0], s["aroma_name"], "France", b["v4"], b["radar"])
    bad = {**s, "facts": facts, "generated_by": "llm",
           "textes": {**s["textes"], "central": s["textes"]["central"] + " a_surveiller : rien."}}
    _write(sample, "scenarios/FR__matcha.json", bad)
    assert outlook.scenarios_card("FR", "matcha")["generated_by"] == "fallback"


def test_routes_api(sample):
    c = TestClient(api.app)
    r = c.get("/api/v1/trends/matcha/forecast", params={"geo": "FR"})
    assert r.status_code == 200 and r.json()["horizons"][0]["confiance"] == "très sûre"
    assert c.get("/api/v1/trends/inconnu/forecast", params={"geo": "FR"}).status_code == 404
    assert c.get("/api/v1/forecasts", params={"geo": "XX"}).status_code == 422
    assert len(c.get("/api/v1/forecasts", params={"geo": "FR", "confidence": "très sûre"}).json()) == 1
    assert c.get("/api/v1/trends/matcha/scenarios", params={"geo": "FR"}).json()["horizon"] == "12 mois"
    assert c.get("/api/v1/diffusion/radar", params={"geo": "FR"}).json()[0]["a_surveiller_pays"] == "FR"
    assert c.get("/api/v1/reliability").json()["prevision"]["gain_vs_comme_l_an_dernier"]["3 mois"] == 0.38


def test_resultats_absents_503(tmp_path, monkeypatch):
    raw = outlook.bundle.__wrapped__
    monkeypatch.setattr(outlook, "bundle", lambda: raw(tmp_path))
    r = TestClient(api.app).get("/api/v1/reliability")
    assert r.status_code == 503 and "previsions.json" in r.json()["detail"]


def test_ce_mois_ci_et_comparaison_entre_pays(sample):
    s = outlook.signals("FR")
    assert [x["flavor_id"] for x in s["hausses_sures_3_mois"]] == ["matcha"]
    assert [x["flavor_id"] for x in s["baisses_sures_3_mois"]] == ["yuzu"]
    assert s["hausses_durables"][0]["flavor_id"] == "matcha" and s["buzz_probables"] == []
    c = outlook.countries("matcha")
    assert [x["geo"] for x in c] == ["FR"] and c[0]["horizons"][0]["direction"] == "hausse"
    client = TestClient(api.app)
    assert client.get("/api/v1/signals", params={"geo": "FR"}).status_code == 200
    assert client.get("/api/v1/trends/matcha/countries").json()[0]["geo"] == "FR"
    assert client.get("/api/v1/trends/inconnu/countries").status_code == 404
    assert client.get("/api/v1/signals", params={"geo": "JP"}).status_code == 404     # pas de prévision pour ce pays


def test_niveaux_d_action_et_route_priorities(sample):
    _write(sample, "actions/actions.json", {
        "regle": "test", "preuves": {"hausse_3_mois_vers_12_mois": {"plus_haut_a_12_mois_au_hasard": 0.6}},
        "produits_lances": {"periode": "2025-11 à 2026-10", "source": "Open Food Facts", "usage": "contexte",
                            "par_pays_arome": {"FR|matcha": {"nouveaux_produits_12_mois": 42, "part_12_mois": 0.002,
                                                             "part_12_mois_avant": 0.001}}}})
    c = outlook.forecast_card("FR", "matcha")
    assert c["niveau_action"]["niveau"] == "agir" and c["niveau_action"]["fiabilite_mesuree"] == 0.895
    assert c["produits_lances"]["nouveaux_produits_12_mois"] == 42
    assert outlook.forecast_card("FR", "yuzu")["produits_lances"] is None          # pays/arôme non couvert
    p = outlook.priorities("FR")
    lv = {x["niveau"]: [a["flavor_id"] for a in x["aromes"]] for x in p["niveaux"]}
    assert lv["agir"] == ["matcha"] and lv["recul"] == ["yuzu"] and lv["neutre"] == []
    assert [x["niveau"] for x in p["niveaux"]] == ["agir", "surveiller", "prudence", "recul", "neutre"]
    client = TestClient(api.app)
    r = client.get("/api/v1/priorities", params={"geo": "FR"})
    assert r.status_code == 200 and r.json()["niveaux"][0]["aromes"][0]["raison"].lower().startswith("matcha (france)")
    assert client.get("/api/v1/priorities", params={"geo": "JP"}).status_code == 404
    assert client.get("/api/v1/trends/matcha/countries").json()[0]["niveau_action"]["niveau"] == "agir"
