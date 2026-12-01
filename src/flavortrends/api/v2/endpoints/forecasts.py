from fastapi import APIRouter

from ...core.vocab import Confidence, GeoCode, HorizonMonths, RegionCode, SegmentCode
from ...schemas.forecasts import (
    CountryForecast, ForecastCard, ForecastItem, Priorities, RadarItem, RegionPriorities, Reliability, ScenarioCard,
    Signals,
)
from ..deps import FlavorId, ForecastServiceDep
from ..responses import responses

router = APIRouter(tags=["Prévisions"])


@router.get("/flavors/{flavor_id}/forecast", summary="Prévision d'un arôme à 3, 6 et 12 mois",
            response_model=ForecastCard, responses=responses(401, 404, 422, 503))
def flavor_forecast(flavor_id: FlavorId, service: ForecastServiceDep, geo: GeoCode = "WORLD"):
    """404 `flavor_not_found` : identifiant inconnu. 404 `no_forecast` : arôme trop peu recherché dans ce pays."""
    return service.forecast(flavor_id, geo)


@router.get("/forecasts", summary="Arômes d'un pays classés par évolution prévue",
            response_model=list[ForecastItem], responses=responses(401, 404, 422, 503))
def forecasts(service: ForecastServiceDep, geo: GeoCode = "WORLD", horizon_months: HorizonMonths = 3,
              confidence: Confidence | None = None):
    """`confidence=high` : directions les plus fiables (≈ 98 % justes à 3 mois sur 2019-2025)."""
    return service.ranking(geo, horizon_months, confidence)


@router.get("/flavors/{flavor_id}/scenarios", summary="Scénarios haut, central et bas à 12 mois",
            response_model=ScenarioCard, responses=responses(401, 404, 422, 503))
def flavor_scenarios(flavor_id: FlavorId, service: ForecastServiceDep, geo: GeoCode = "WORLD"):
    """Texte rédigé à l'avance par le LLM local et contrôlé ; sinon texte calculé (`generated_by: fallback`)."""
    return service.scenarios(flavor_id, geo)


@router.get("/diffusion/radar", summary="Arômes qui décollent dans un pays meneur, pas encore dans ses suiveurs",
            response_model=list[RadarItem], responses=responses(401, 422, 503))
def diffusion_radar(service: ForecastServiceDep, geo: GeoCode | None = None):
    """`geo` filtre sur le pays suiveur (`follower_geo`)."""
    return service.radar(geo)


@router.get("/priorities", summary="Que faire de chaque arôme dans un pays (act, watch, caution, decline)",
            response_model=Priorities, responses=responses(401, 404, 422, 503))
def priorities(service: ForecastServiceDep, geo: GeoCode = "WORLD", segment: SegmentCode | None = None):
    return service.priorities(geo, segment)


@router.get("/regions/{region}/priorities", summary="Une région : pour chaque arôme, les pays où agir",
            response_model=RegionPriorities, responses=responses(401, 404, 422, 503))
def region_priorities(region: RegionCode, service: ForecastServiceDep, segment: SegmentCode | None = None):
    return service.region_priorities(region, segment)


@router.get("/signals", summary="Ce mois-ci dans un pays : directions sûres, hausses durables ou buzz",
            response_model=Signals, responses=responses(401, 404, 422, 503))
def signals(service: ForecastServiceDep, geo: GeoCode = "WORLD"):
    return service.signals(geo)


@router.get("/flavors/{flavor_id}/countries", summary="Un arôme dans tous les pays où il est prévu",
            response_model=list[CountryForecast], responses=responses(401, 404, 422, 503))
def flavor_countries(flavor_id: FlavorId, service: ForecastServiceDep):
    return service.countries(flavor_id)


@router.get("/reliability", summary="Fiabilité mesurée de tout ce que l'API affirme (test 2019-2025)",
            response_model=Reliability, responses=responses(401, 503))
def reliability(service: ForecastServiceDep):
    return service.reliability()
