"""Erreurs métier de l'API : levées par les services, traduites en `{"detail", "code"}` par les handlers."""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = logging.getLogger(__name__)

ErrorCode = Literal["flavor_not_found", "no_forecast", "data_missing", "unauthorized", "internal_error"]


class ApiError(Exception):
    def __init__(self, status: int, code: ErrorCode, detail: str) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


def flavor_not_found(ref: object) -> ApiError:
    return ApiError(404, "flavor_not_found", f"Arôme inconnu : {ref} (identifiants : GET /api/v2/flavors)")


def no_forecast(what: str) -> ApiError:
    return ApiError(404, "no_forecast", f"Pas de prévision pour {what} (volume de recherche trop faible)")


def data_missing(detail: str) -> ApiError:
    return ApiError(503, "data_missing", detail)


def unauthorized() -> ApiError:
    return ApiError(401, "unauthorized", "Clé d'API absente ou invalide")


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status)


async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    # Le détail (chemin, hôte, utilisateur de base…) reste dans le journal, jamais dans la réponse
    log.exception("Erreur sur %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Erreur interne de l'API", "code": "internal_error"}, status_code=500)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(Exception, _unexpected)


class NoForecastError(Exception):
    """Levée par les dépôts quand le moteur n'a pas de prévision ; le service en fait un 404 `no_forecast`."""
