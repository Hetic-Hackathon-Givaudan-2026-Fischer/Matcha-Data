"""Marchés (segments) et régions : lire les niveaux d'action par marché et par grande zone."""
import json

from fastapi.testclient import TestClient

from flavortrends import outlook, segments
from flavortrends.api import app
from flavortrends.api.repositories.flavor_ids import TaxonomyIds


def test_segments_d_un_arome():
    t = {"main_product_type": "boissons", "product_types": [
        {"id": "boissons", "share": 0.5}, {"id": "glaces", "share": 0.2}, {"id": "desserts-lactes", "share": 0.1}]}
    s = segments.aroma_segments(t)
    assert s["principal"] == "boissons" and [x["id"] for x in s["tous"]] == ["boissons", "laitier"]
    assert s["tous"][1]["part"] == 0.3                                   # glaces + desserts lactés
    assert segments.in_segment(s, "laitier") and not segments.in_segment(s, "sale") and segments.in_segment(s, None)
    assert segments.aroma_segments({"product_types": []}) is None
    assert all(segments.TYPE_TO_SEGMENT.get(t) for t in (
        "nutrition", "glaces", "vegetal", "produits-laitiers", "desserts-lactes", "biscuits", "viennoiseries",
        "cereales", "chocolats", "confiseries", "snacks", "sauces", "plats", "boissons"))   # les 14 types


def test_filtre_marche_et_vue_region(tmp_path, monkeypatch):
    base = {"last_month": "2026-10-01", "methode": "combinaison pondérée", "evol_3 mois": 0.2,
            "direction_3 mois": "hausse", "confiance_3 mois": "sûre", "bas_3 mois": 0.1, "haut_3 mois": 0.3}
    rows = [{**base, "geo": g, "flavor_id": f} for g in ("FR", "DE") for f in ("matcha", "curry")]
    rows.append({**base, "geo": "DE", "flavor_id": "yuzu", "evol_3 mois": None, "direction_3 mois": None,
                 "confiance_3 mois": "incertaine"})
    for name, obj in {"forecast/previsions.json": rows, "forecast/forecast_metrics.json": {},
                      "trends_scored.json": {"trends": [
                          {"trend_id": "matcha", "main_product_type": "boissons",
                           "product_types": [{"id": "boissons", "share": 0.7}]},
                          {"trend_id": "curry", "main_product_type": "plats",
                           "product_types": [{"id": "plats", "share": 0.6}]}]}}.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj), encoding="utf-8")
    raw = outlook.bundle.__wrapped__
    monkeypatch.setattr(outlook, "bundle", lambda: raw(tmp_path))
    c = outlook.forecast_card("FR", "matcha")
    assert c["segment"]["principal"] == "boissons" and c["region"] == "europe"
    assert outlook.forecast_card("FR", "curry")["segment"]["libelle"].startswith("Salé")
    p = outlook.priorities("FR", "boissons")
    assert [a["flavor_id"] for lv in p["niveaux"] for a in lv["aromes"]] == ["matcha"]
    r = outlook.region_priorities("europe")
    assert r["pays"] == ["FR", "DE"] and {a["flavor_id"] for a in r["aromes"]} == {"matcha", "curry"}   # yuzu : rien
    assert [x["geo"] for x in r["aromes"][0]["surveiller"]] == ["FR", "DE"]
    client = TestClient(app)
    first = client.get("/api/v2/regions/europe/priorities", params={"segment": "sale"}).json()["flavors"][0]
    assert first["flavor_id"] == TaxonomyIds().id_of("curry")
    assert client.get("/api/v2/regions/afrique/priorities").status_code == 422
    assert client.get("/api/v2/priorities", params={"geo": "FR", "segment": "inconnu"}).status_code == 422
    assert client.get("/api/v2/regions/ameriques/priorities").json()["flavors"] == []      # aucun pays prévu
