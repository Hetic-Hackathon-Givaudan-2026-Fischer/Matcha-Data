"""Couches de l'API v2 : clé d'API (réglages injectés) et service de prévisions sur un faux moteur."""
import pytest
from fastapi.testclient import TestClient

from flavortrends.api import app
from flavortrends.api.core.errors import ApiError, NoForecastError
from flavortrends.api.core.settings import Settings, get_settings
from flavortrends.api.repositories.flavor_ids import TaxonomyIds
from flavortrends.api.services.forecasts import ForecastService


@pytest.fixture()
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_cle_d_api_exigee_si_definie(client):
    app.dependency_overrides[get_settings] = lambda: Settings(api_key="s3cret")
    assert client.get("/api/v2/flavors").json()["code"] == "unauthorized"
    assert client.get("/api/v2/flavors", headers={"X-API-Key": "faux"}).status_code == 401
    assert client.get("/api/v2/flavors", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/api/v2/health").status_code == 200                    # sonde Docker : sans clé


class FakeResults:
    """ForecastResults : seul `matcha` / FR est prévu."""

    def geos(self):
        return {"FR"}

    def card(self, geo, slug):
        if (geo, slug) != ("FR", "matcha"):
            raise NoForecastError(f"{slug} / {geo}")
        return {"marker": slug}


def test_inconnu_et_pas_de_prevision_sont_distincts():
    service, ids = ForecastService(FakeResults(), TaxonomyIds()), TaxonomyIds()
    with pytest.raises(ApiError) as unknown:
        service.forecast(9999, "FR")
    with pytest.raises(ApiError) as missing:
        service.forecast(ids.id_of("yuzu"), "FR")
    with pytest.raises(ApiError) as no_country:
        service.ranking("JP", 3, None)
    assert unknown.value.code == "flavor_not_found"
    assert missing.value.code == "no_forecast" and missing.value.status == 404
    assert no_country.value.code == "no_forecast"
