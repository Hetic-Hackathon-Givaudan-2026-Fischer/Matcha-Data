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
    ex404 = o["paths"]["/api/v1/trends/{trend_id}"]["get"]["responses"]["404"]["content"]["application/json"]["example"]
    real404 = c.get("/api/v1/trends/pitaya").json()
    assert set(ex404) == set(real404) == {"detail"}
    ex422 = o["paths"]["/api/v1/forecasts"]["get"]["responses"]["422"]["content"]["application/json"]["example"]
    real422 = c.get("/api/v1/forecasts?geo=XX").json()
    assert isinstance(real422["detail"], list) and real422["detail"][0]["loc"] == ex422["detail"][0]["loc"] == ["query", "geo"]
    assert c.post("/api/v1/ask", json={"question": "ab"}).status_code == 422
