"""Erreurs de l'API v2 : `{"detail", "code"}`, un code stable par cas (ADR 0017 de hackathon-app)."""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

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


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="Phrase lisible, en français")
    code: ErrorCode = Field(..., description="Cas d'erreur, stable : à tester côté client")


class ValidationErrorItem(BaseModel):
    type: str
    loc: list[str | int] = Field(..., examples=[["query", "geo"]])
    msg: str
    input: object | None = None
    ctx: dict | None = None


class ValidationErrorResponse(BaseModel):
    detail: list[ValidationErrorItem]


_DOCS = {
    401: ("Clé d'API absente ou invalide (en-tête X-API-Key)", "unauthorized", "Clé d'API absente ou invalide"),
    404: ("`flavor_not_found` : identifiant inconnu ; `no_forecast` : arôme connu, pas de prévision dans ce pays",
          "flavor_not_found", "Arôme inconnu : 999 (identifiants : GET /api/v2/flavors)"),
    503: ("Résultats jamais calculés sur ce serveur : ne pas réessayer en boucle", "data_missing",
          "Résultats absents (previsions.json) : lancez flavortrends forecast / v4 / diffusion"),
    500: ("Erreur inattendue, détail dans le journal du serveur", "internal_error", "Erreur interne de l'API"),
}
_422 = {"description": "Paramètre ou corps invalide : `loc` donne le champ, `msg` la raison",
        "model": ValidationErrorResponse,
        "content": {"application/json": {"example": {"detail": [
            {"type": "literal_error", "loc": ["query", "geo"], "msg": "Input should be 'WORLD', 'FR', …",
             "input": "XX"}]}}}}


def responses(*codes: int) -> dict:
    """`responses=` d'une route : les codes listés, plus la 500 (toujours possible)."""
    out: dict = {}
    for code in (*codes, 500):
        if code == 422:
            out[422] = _422
            continue
        description, err, detail = _DOCS[code]
        out[code] = {"model": ErrorResponse, "description": description,
                     "content": {"application/json": {"example": {"detail": detail, "code": err}}}}
    return out


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status)


async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    # Le détail (chemin, hôte, utilisateur de base…) reste dans le journal, jamais dans la réponse
    log.exception("Erreur sur %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Erreur interne de l'API", "code": "internal_error"}, status_code=500)


def register(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(Exception, _unexpected)
