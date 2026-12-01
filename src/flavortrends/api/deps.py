"""Dépendances partagées des routes : identifiant d'arôme, clé d'API, appel aux résultats pré-calculés."""
from __future__ import annotations

import os
import secrets
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Path, Security
from fastapi.security import APIKeyHeader

from .. import outlook
from .errors import ApiError, data_missing, no_forecast

FlavorId = Annotated[int, Path(ge=1, description="Identifiant entier de l'arôme (`id` dans GET /api/v2/flavors)",
                               examples=[57])]

_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Exigée si API_KEY est définie")


def require_key(key: Annotated[str | None, Security(_key_header)] = None) -> None:
    """API_KEY vide (local) : accès libre ; sinon l'en-tête X-API-Key doit correspondre."""
    expected = os.getenv("API_KEY", "")
    if expected and not (key and secrets.compare_digest(key, expected)):
        raise ApiError(401, "unauthorized", "Clé d'API absente ou invalide")


def from_outlook(fn: Callable[..., Any], *args: Any, what: str) -> Any:
    """Résultats pré-calculés : absents → 503 data_missing ; pas de prévision → 404 no_forecast.

    Toute autre KeyError est un bug et remonte en 500 (jamais un faux 404).
    """
    try:
        return fn(*args)
    except outlook.Missing as exc:
        raise data_missing(f"Résultats absents ({exc}) : lancez flavortrends forecast / v4 / diffusion") from exc
    except outlook.NoForecast as exc:
        raise no_forecast(what) from exc
