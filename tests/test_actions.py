"""Niveaux d'action : une seule réponse par arôme et par pays, construite avec les seuls signaux validés."""
import pandas as pd

from flavortrends import actions


def card(d3=None, c3="incertaine", e3=0.0, verdict=None, p=None, radar=None, j3=None, jv=None):
    return {"flavor_id": "ube", "aroma_name": "Ube", "geo": "FR", "geo_label": "France",
            "horizons": [{"horizon": "3 mois", "direction": d3, "confiance": c3, "evolution": e3,
                          "justesse_mesuree": j3}],
            "durabilite_hausse_en_cours": verdict and {"verdict": verdict, "probabilite_durable": p,
                                                       "hausse_depuis": "2026-05", "justesse_mesuree": jv},
            "radar_diffusion": radar or []}


def test_regles_des_niveaux():
    assert actions.level(card(verdict="durable", p=0.8, jv=0.9))["niveau"] == "agir"
    # durable mais baisse sûre annoncée : contradiction, pas « agir »
    assert actions.level(card("baisse", "sûre", -0.2, "durable", 0.8))["niveau"] == "surveiller"
    assert actions.level(card(verdict="buzz", p=0.2, jv=0.63))["niveau"] == "prudence"
    assert actions.level(card("baisse", "très sûre", -0.3, "buzz", 0.2, j3=0.98))["niveau"] == "recul"
    assert actions.level(card("baisse", "sûre", -0.2, j3=0.95))["fiabilite_mesuree"] == 0.95
    # une hausse sûre à 3 mois seule = signal court terme : « surveiller », jamais « agir »
    up = actions.level(card("hausse", "très sûre", 0.4, j3=0.98))
    assert up["niveau"] == "surveiller" and "+40 %" in up["raison"]
    radar = [{"decollage_pays": "JP", "decollage_mois": "2026-06", "avance_typique_mois": 2,
              "suivi_12_mois_mesure": 0.19, "taux_de_base": 0.06, "gain": 3.2}]
    r = actions.level(card(radar=radar))
    assert r["niveau"] == "surveiller" and "Japon (juin 2026)" in r["raison"] and r["fiabilite_mesuree"] == 0.19
    assert actions.level(card())["niveau"] == "neutre"


def test_ordre_des_niveaux():
    items = [{"niveau": "recul", "score": 0.3}, {"niveau": "agir", "score": 0.6}, {"niveau": "agir", "score": 0.9}]
    assert [(x["niveau"], x["score"]) for x in sorted(items, key=actions.sort_key)] == \
        [("agir", 0.9), ("agir", 0.6), ("recul", 0.3)]


def test_preuve_a_12_mois():
    rows = []
    for i, (d, c, real) in enumerate([("hausse", "très sûre", -0.1), ("hausse", "très sûre", 0.2), (None, "incertaine", 0.3),
                                      ("hausse", "sûre", 0.1)]):
        rows += [{"geo": "FR", "flavor_id": f"a{i}", "origine": "2020-01", "fenetre": "3 mois", "direction": d,
                  "confiance": c, "reel": 0.0},
                 {"geo": "FR", "flavor_id": f"a{i}", "origine": "2020-01", "fenetre": "12 mois", "direction": None,
                  "confiance": "incertaine", "reel": real}]
    ev = actions.evidence_12_months(pd.DataFrame(rows))
    assert ev["cas"] == 4 and ev["plus_haut_a_12_mois_au_hasard"] == 0.75
    assert ev["apres_hausse_très_sûre_3_mois"] == {"cas": 2, "plus_haut_a_12_mois": 0.5}


def test_contexte_produits_et_part():
    months = pd.date_range("2024-11-01", "2026-10-01", freq="MS")
    tot = pd.DataFrame({"source": "off", "country": "FR", "month": months, "n_total": 500})
    lau = pd.DataFrame({"source": "off", "country": "FR", "month": months, "flavor_id": "ube",
                        "n": [1] * 12 + [2] * 12})
    ctx = actions.product_context(lau, tot, pd.Timestamp("2026-10-01"))
    x = ctx["par_pays_arome"]["FR|ube"]
    assert ctx["periode"] == "2025-11 à 2026-10" and x["nouveaux_produits_12_mois"] == 24
    assert x["part_12_mois"] == 0.004 and x["part_12_mois_avant"] == 0.002
    small = tot.assign(n_total=10)                       # trop peu de nouveaux produits : pas de contexte
    assert actions.product_context(lau, small, pd.Timestamp("2026-10-01"))["par_pays_arome"] == {}
