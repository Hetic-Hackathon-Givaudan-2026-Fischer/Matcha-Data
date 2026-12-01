from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from ...core.vocab import Status
from ...schemas.flavors import FlavorDetail, FlavorList, ModelMetrics, ProductTypeCount, SimulationRequest, SimulationResponse
from ..deps import FlavorId, FlavorServiceDep
from ..responses import responses

router = APIRouter()


@router.get("/flavors", tags=["Données"], summary="Liste des arômes", response_model=FlavorList,
            responses=responses(401, 422, 503))
def list_flavors(service: FlavorServiceDep, product_type: str | None = None, status: Status | None = None):
    """Filtres en égalité stricte : `product_type` = code d'un type (principal ou secondaire), `status` = code."""
    return service.list(product_type, status)


@router.get("/flavors/{flavor_id}", tags=["Données"], summary="Fiche complète d'un arôme (avec sa courbe)",
            response_model=FlavorDetail, responses=responses(401, 404, 422, 503))
def get_flavor(flavor_id: FlavorId, service: FlavorServiceDep):
    return service.get(flavor_id)


@router.get("/flavors/{flavor_id}/packet", tags=["Données"], summary="Fiche Markdown prête pour MiroFish",
            responses={200: {"content": {"text/plain": {}}, "description": "Fiche Markdown"},
                       **responses(401, 404, 422)})
def get_packet(flavor_id: FlavorId, service: FlavorServiceDep):
    return PlainTextResponse(service.packet(flavor_id))


@router.get("/product-types", tags=["Données"], summary="Les 14 types de produits et leur nombre d'arômes",
            response_model=list[ProductTypeCount], responses=responses(401, 503))
def product_types(service: FlavorServiceDep):
    return service.product_types()


@router.get("/model-metrics", tags=["Modèle"], summary="Validation du modèle V2, comparé à V1",
            response_model=ModelMetrics, responses=responses(401, 503))
def model_metrics(service: FlavorServiceDep):
    return service.model_metrics()


@router.post("/simulate", tags=["Modèle"], summary="Probabilité V2 qu'une hausse soit durable",
             response_model=SimulationResponse, responses=responses(401, 422, 503))
def simulate(req: SimulationRequest, service: FlavorServiceDep):
    """Calculatrice « et si… ». Verdict : durable si probabilité ≥ 0,6 ; buzz si ≤ 0,4 ; sinon uncertain."""
    return service.simulate(req.growth_13w, req.volatility_26w, req.spike_ratio, req.acceleration)
