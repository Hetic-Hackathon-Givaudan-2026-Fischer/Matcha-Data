from fastapi import APIRouter

from .. import store
from ..errors import responses
from ..schemas import Health

router = APIRouter(tags=["Système"])


@router.get("/health", summary="État de l'API et date des données", response_model=Health,
            responses=responses(503))
def health():
    d = store.trends_data()
    return {"status": "ok", "generated_at": d["generated_at"], "flavor_count": d["count"]}
