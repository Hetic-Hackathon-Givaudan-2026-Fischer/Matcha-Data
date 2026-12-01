"""Réponses d'erreur documentées dans l'OpenAPI : schéma et exemple réel pour chaque code."""
from __future__ import annotations

from ..schemas.errors import ErrorResponse, ValidationErrorResponse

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


def _documented(code: int) -> dict:
    description, err, detail = _DOCS[code]
    return {"model": ErrorResponse, "description": description,
            "content": {"application/json": {"example": {"detail": detail, "code": err}}}}


def responses(*codes: int) -> dict:
    """`responses=` d'une route : les codes listés, plus la 500 (toujours possible)."""
    return {code: _422 if code == 422 else _documented(code) for code in (*codes, 500)}
