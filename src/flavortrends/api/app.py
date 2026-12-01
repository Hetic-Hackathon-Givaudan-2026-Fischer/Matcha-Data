"""Application FastAPI v2 : CORS, clé d'API, erreurs typées, routeurs (ADR 0017 de hackathon-app)."""
from __future__ import annotations

import os

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import errors
from .deps import require_key
from .routes import ai, flavors, forecasts, system

PREFIX = "/api/v2"

DESCRIPTION = """
Tendances d'arômes calculées sur **données réelles** (Google Trends, Open Food Facts, presse, réseaux, Wikipédia).

### Règles du contrat
- Un arôme a un **`id` entier** stable (`GET /api/v2/flavors`) ; le `slug` est un champ lisible, jamais un identifiant.
  Tout objet qui désigne un arôme porte `flavor_id` (entier) et `flavor_name`.
- Clés et codes en anglais ; libellés et textes en français (`*_label`, `reason`, `texts`…).
- Évolutions et probabilités en **ratio** (0.12 = +12 %) ; mois au format `YYYY-MM` (suffixe `_month`).
- Erreurs : `{"detail": "…", "code": "…"}`. `flavor_not_found` (404, identifiant inconnu), `no_forecast` (404, arôme
  connu sans prévision dans ce pays), `data_missing` (503), `unauthorized` (401), `internal_error` (500).
  Les 422 (paramètre invalide) gardent le format FastAPI.
- Clé `X-API-Key` exigée si le serveur définit `API_KEY`.

### Délais
Réponses immédiates (données pré-calculées), sauf l'IA sur processeur : `POST /ask` 10 à 50 s (`use_llm=false` :
immédiat), `/flavors/{id}/insight` 20 à 80 s la première fois, puis en cache.

Les données sont celles de `data/sample` au moment du build de l'image ; `generated_at` (UTC) donne leur date.
"""


def _cors_origins() -> list[str]:
    """CORS_ORIGINS=https://a.fr,https://b.fr ; vide : tout le monde (poste local)."""
    raw = os.getenv("CORS_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip()] or ["*"]


app = FastAPI(
    title="FlavorTrends · API Data",
    description=DESCRIPTION,
    version="2.0.0",
    swagger_ui_parameters={"displayRequestDuration": True, "docExpansion": "list", "defaultModelsExpandDepth": 0,
                           "filter": True},
    openapi_tags=[
        {"name": "Données", "description": "Arômes, scores et fiches (lecture seule)"},
        {"name": "Modèle", "description": "Validation du modèle V2 et simulation"},
        {"name": "IA", "description": "Textes rédigés par un LLM local (Ollama) ; les chiffres viennent de la Data"},
        {"name": "Prévisions", "description": "Prévisions 3/6/12 mois, durabilité, diffusion, niveaux d'action ; "
                                              "chaque affirmation porte sa fiabilité mesurée sur 2019-2025"},
        {"name": "Système", "description": "État de l'API (sans clé)"},
    ],
)
app.add_middleware(CORSMiddleware, allow_origins=_cors_origins(), allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type", "X-API-Key"])
errors.register(app)
app.include_router(system.router, prefix=PREFIX)
for module in (flavors, ai, forecasts):
    app.include_router(module.router, prefix=PREFIX, dependencies=[Depends(require_key)])
