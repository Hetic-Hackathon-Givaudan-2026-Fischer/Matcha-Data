"""Le contrat Swagger reste utile à l'équipe tech : chaque erreur est documentée avec un schéma et un exemple réel."""
from fastapi.testclient import TestClient

from flavortrends.api import app


def test_chaque_erreur_a_un_schema_et_un_exemple():
    o = app.openapi()
    for path, ops in o["paths"].items():
        for method, op in ops.items():
            for code, r in op["responses"].items():
                if code == "200":
                    continue
                body = r.get("content", {}).get("application/json", {})
                assert body.get("schema") and body.get("example") is not None, f"{method} {path} {code}"
            params = op.get("parameters") or op.get("requestBody")
            assert ("422" in op["responses"]) == bool(params), f"{method} {path} : 422 si et seulement si paramètres"
            assert "500" in op["responses"], f"{method} {path} : 500 documentée"


def test_exemples_conformes_aux_vraies_reponses():
    """Les exemples du contrat ont la même forme que ce que l'API renvoie vraiment."""
    o, c = app.openapi(), TestClient(app)
    ex404 = o["paths"]["/api/v2/flavors/{flavor_id}"]["get"]["responses"]["404"]["content"]["application/json"]["example"]
    real404 = c.get("/api/v2/flavors/9999").json()
    assert set(ex404) == set(real404) == {"detail", "code"} and ex404["code"] == real404["code"] == "flavor_not_found"
    ex422 = o["paths"]["/api/v2/forecasts"]["get"]["responses"]["422"]["content"]["application/json"]["example"]
    real422 = c.get("/api/v2/forecasts?geo=XX").json()
    assert isinstance(real422["detail"], list) and real422["detail"][0]["loc"] == ex422["detail"][0]["loc"] == ["query", "geo"]
    assert c.post("/api/v2/ask", json={"question": "ab"}).status_code == 422


def test_aucun_identifiant_texte_dans_les_chemins():
    """Contrat v2 : tout paramètre de chemin `*_id` est un entier."""
    for path, ops in app.openapi()["paths"].items():
        for op in ops.values():
            for p in op.get("parameters", []):
                if p["in"] == "path" and p["name"].endswith("_id"):
                    assert p["schema"]["type"] == "integer", f"{path} : {p['name']}"
