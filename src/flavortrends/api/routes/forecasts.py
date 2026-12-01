"""Prévisions : résultats pré-calculés (outlook), traduits au contrat v2. Aucun calcul lourd, aucun LLM."""
from fastapi import APIRouter

from ... import outlook
from .. import store, translate
from ..deps import FlavorId, from_outlook
from ..errors import no_forecast, responses
from ..schemas import (
    CountryForecast, ForecastCard, ForecastItem, Priorities, RadarItem, RegionPriorities, Reliability, ScenarioCard,
    Signals,
)
from ..vocab import FORECAST_CONFIDENCE, Confidence, GeoCode, HorizonMonths, RegionCode, SegmentCode, horizon_label

router = APIRouter(tags=["Prévisions"])


def _flavor(flavor_id: int, geo: str | None = None) -> tuple[str, str]:
    """(slug, libellé pour le 404) ; flavor_not_found si l'identifiant n'existe pas."""
    slug = store.slug_of(flavor_id)
    return slug, f"l'arôme {flavor_id}" + (f" / {geo}" if geo else "")


@router.get("/flavors/{flavor_id}/forecast", summary="Prévision d'un arôme à 3, 6 et 12 mois",
            response_model=ForecastCard, responses=responses(401, 404, 422, 503))
def flavor_forecast(flavor_id: FlavorId, geo: GeoCode = "WORLD"):
    """404 `flavor_not_found` : identifiant inconnu. 404 `no_forecast` : arôme trop peu recherché dans ce pays."""
    slug, what = _flavor(flavor_id, geo)
    return translate.card(from_outlook(outlook.forecast_card, geo, slug, what=what))


@router.get("/forecasts", summary="Arômes d'un pays classés par évolution prévue",
            response_model=list[ForecastItem], responses=responses(401, 404, 422, 503))
def forecasts(geo: GeoCode = "WORLD", horizon_months: HorizonMonths = 3, confidence: Confidence | None = None):
    """`confidence=high` : directions les plus fiables (≈ 98 % justes à 3 mois sur 2019-2025)."""
    if geo not in from_outlook(lambda: set(outlook.bundle()["fc"]["geo"]), what=geo):
        raise no_forecast(geo)               # même règle que /priorities et /signals (pays sans données : 404)
    internal = FORECAST_CONFIDENCE[confidence] if confidence else None
    rows = from_outlook(outlook.forecast_list, geo, horizon_label(horizon_months), internal, what=geo)
    return [translate.forecast_item(x) for x in rows]


@router.get("/flavors/{flavor_id}/scenarios", summary="Scénarios haut, central et bas à 12 mois",
            response_model=ScenarioCard, responses=responses(401, 404, 422, 503))
def flavor_scenarios(flavor_id: FlavorId, geo: GeoCode = "WORLD"):
    """Texte rédigé à l'avance par le LLM local et contrôlé ; sinon texte calculé (`generated_by: fallback`)."""
    slug, what = _flavor(flavor_id, geo)
    return translate.scenarios(from_outlook(outlook.scenarios_card, geo, slug, what=what))


@router.get("/diffusion/radar", summary="Arômes qui décollent dans un pays meneur, pas encore dans ses suiveurs",
            response_model=list[RadarItem], responses=responses(401, 422, 503))
def diffusion_radar(geo: GeoCode | None = None):
    """`geo` filtre sur le pays suiveur (`follower_geo`)."""
    rows = from_outlook(lambda: outlook.radar_rows(outlook.bundle(), None, geo), what="le radar")
    return [translate.radar_item(r) for r in rows]


@router.get("/priorities", summary="Que faire de chaque arôme dans un pays (act, watch, caution, decline)",
            response_model=Priorities, responses=responses(401, 404, 422, 503))
def priorities(geo: GeoCode = "WORLD", segment: SegmentCode | None = None):
    return translate.priorities(from_outlook(outlook.priorities, geo, segment, what=geo))


@router.get("/regions/{region}/priorities", summary="Une région : pour chaque arôme, les pays où agir",
            response_model=RegionPriorities, responses=responses(401, 404, 422, 503))
def region_priorities(region: RegionCode, segment: SegmentCode | None = None):
    return translate.region_priorities(from_outlook(outlook.region_priorities, region, segment, what=region))


@router.get("/signals", summary="Ce mois-ci dans un pays : directions sûres, hausses durables ou buzz",
            response_model=Signals, responses=responses(401, 404, 422, 503))
def signals(geo: GeoCode = "WORLD"):
    return translate.signals(from_outlook(outlook.signals, geo, what=geo))


@router.get("/flavors/{flavor_id}/countries", summary="Un arôme dans tous les pays où il est prévu",
            response_model=list[CountryForecast], responses=responses(401, 404, 422, 503))
def flavor_countries(flavor_id: FlavorId):
    slug, what = _flavor(flavor_id)
    return [translate.country(x) for x in from_outlook(outlook.countries, slug, what=what)]


@router.get("/reliability", summary="Fiabilité mesurée de tout ce que l'API affirme (test 2019-2025)",
            response_model=Reliability, responses=responses(401, 503))
def reliability():
    return translate.reliability(from_outlook(outlook.reliability_summary, what="la fiabilité"))
