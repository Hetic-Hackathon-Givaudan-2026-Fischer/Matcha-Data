from fastapi import APIRouter

from ...schemas.flavors import Health
from ..deps import DataDep
from ..responses import responses

router = APIRouter(tags=["Système"])


@router.get("/health", summary="État de l'API et date des données (sans clé)", response_model=Health,
            responses=responses(503))
def health(data: DataDep):
    d = data.trends()
    return {"status": "ok", "generated_at": d["generated_at"], "flavor_count": d["count"]}
