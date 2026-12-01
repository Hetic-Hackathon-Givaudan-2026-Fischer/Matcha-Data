"""Injection (Depends) : le seul endroit qui choisit les implémentations des ports.

Les tests remplacent ces fonctions par des faux via `app.dependency_overrides`.
"""
from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Path, Security
from fastapi.security import APIKeyHeader
from pydantic import BeforeValidator

from ..core.errors import unauthorized
from ..core.settings import Settings, get_settings
from ..core.vocab import HorizonMonths
from ..repositories.flavor_ids import TaxonomyIds
from ..repositories.local_analyst import LocalAnalyst
from ..repositories.outlook_results import OutlookResults
from ..repositories.published import PublishedFiles
from ..services.ai import AiService
from ..services.flavors import FlavorService
from ..services.forecasts import ForecastService
from ..services.ports import Analyst, FlavorIds, ForecastResults, PublishedData

FlavorId = Annotated[int, Path(ge=1, description="Identifiant entier de l'arôme (`id` dans GET /api/v2/flavors)",
                               examples=[26])]
# Une URL ne transporte que du texte : "3" doit devenir 3 avant le contrôle du Literal
HorizonQuery = Annotated[HorizonMonths, BeforeValidator(int)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Exigée si API_KEY est définie")


def require_key(settings: SettingsDep, key: Annotated[str | None, Security(_key_header)] = None) -> None:
    """API_KEY vide (poste local) : accès libre ; sinon l'en-tête X-API-Key doit correspondre."""
    if settings.api_key and not (key and secrets.compare_digest(key, settings.api_key)):
        raise unauthorized()


# --- Dépôts (un par processus) ------------------------------------------------------------------
@lru_cache(maxsize=1)
def get_published_data() -> PublishedData:
    return PublishedFiles()


@lru_cache(maxsize=1)
def get_flavor_ids() -> FlavorIds:
    return TaxonomyIds()


def get_forecast_results() -> ForecastResults:
    return OutlookResults()


def get_analyst() -> Analyst:
    return LocalAnalyst()


DataDep = Annotated[PublishedData, Depends(get_published_data)]
IdsDep = Annotated[FlavorIds, Depends(get_flavor_ids)]


# --- Services -----------------------------------------------------------------------------------
def get_flavor_service(data: DataDep, ids: IdsDep) -> FlavorService:
    return FlavorService(data, ids)


FlavorServiceDep = Annotated[FlavorService, Depends(get_flavor_service)]


def get_ai_service(data: DataDep, ids: IdsDep, analyst: Annotated[Analyst, Depends(get_analyst)],
                   flavors: FlavorServiceDep) -> AiService:
    return AiService(data, ids, analyst, flavors)


def get_forecast_service(results: Annotated[ForecastResults, Depends(get_forecast_results)],
                         ids: IdsDep) -> ForecastService:
    return ForecastService(results, ids)


AiServiceDep = Annotated[AiService, Depends(get_ai_service)]
ForecastServiceDep = Annotated[ForecastService, Depends(get_forecast_service)]
