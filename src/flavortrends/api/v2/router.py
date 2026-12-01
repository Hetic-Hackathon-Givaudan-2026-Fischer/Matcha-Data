"""Routes de la v2 : /health sans clé, tout le reste derrière la clé d'API (si API_KEY est définie).

Une v3 se crée à côté (api/v3/), sans casser la v2.
"""
from fastapi import APIRouter, Depends

from .deps import require_key
from .endpoints import ai, flavors, forecasts, system

API_V2_PREFIX = "/api/v2"

api_router = APIRouter(prefix=API_V2_PREFIX)
api_router.include_router(system.router)
for module in (flavors, ai, forecasts):
    api_router.include_router(module.router, dependencies=[Depends(require_key)])
