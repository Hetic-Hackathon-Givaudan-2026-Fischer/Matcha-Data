from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from ...spike2 import predict_proba
from .. import store, translate
from ..deps import FlavorId
from ..errors import ApiError, data_missing, responses
from ..schemas import FlavorDetail, FlavorList, ModelMetrics, ProductTypeCount, SimulationRequest, SimulationResponse
from ..vocab import STATUS, Status

router = APIRouter()
STATUS_LABEL = {code: label for label, code in STATUS.items()}


@router.get("/flavors", tags=["Données"], summary="Liste des arômes", response_model=FlavorList,
            responses=responses(401, 422, 503))
def list_flavors(product_type: str | None = None, status: Status | None = None):
    """Filtres en égalité stricte : `product_type` = code d'un type (principal ou secondaire), `status` = code."""
    items = store.trends_data()["trends"]
    if product_type:
        items = [t for t in items if any(p["id"] == product_type for p in t.get("product_types") or [])]
    if status:
        items = [t for t in items if t["status_label"] == STATUS_LABEL[status]]
    return {"count": len(items), "generated_at": store.trends_data()["generated_at"],
            "flavors": [translate.flavor(t) for t in items]}


@router.get("/flavors/{flavor_id}", tags=["Données"], summary="Fiche complète d'un arôme (avec sa courbe)",
            response_model=FlavorDetail, responses=responses(401, 404, 422, 503))
def get_flavor(flavor_id: FlavorId):
    return translate.flavor_detail(store.trend(flavor_id))


@router.get("/flavors/{flavor_id}/packet", tags=["Données"], summary="Fiche Markdown prête pour MiroFish",
            responses={200: {"content": {"text/plain": {}}, "description": "Fiche Markdown"},
                       **responses(401, 404, 422)})
def get_packet(flavor_id: FlavorId):
    slug = store.slug_of(flavor_id)                       # l'arôme d'abord, le fichier ensuite (jamais un chemin reçu)
    path = store.SAMPLE / "mirofish_packets" / f"{slug}.md"
    if not path.exists():
        raise ApiError(404, "flavor_not_found", f"Fiche MiroFish absente pour l'arôme {flavor_id}")
    return PlainTextResponse(path.read_text(encoding="utf-8"))


@router.get("/product-types", tags=["Données"], summary="Les 14 types de produits et leur nombre d'arômes",
            response_model=list[ProductTypeCount], responses=responses(401, 503))
def product_types():
    from ...product_types import PRODUCT_TYPES
    trends = store.trends_data()["trends"]
    return [{"code": code, "label": label,
             "flavors_main": sum(t.get("main_product_type") == code for t in trends),
             "flavors_any": sum(any(p["id"] == code for p in t.get("product_types") or []) for t in trends)}
            for code, label, _, _ in PRODUCT_TYPES]


@router.get("/model-metrics", tags=["Modèle"], summary="Validation du modèle V2, comparé à V1",
            response_model=ModelMetrics, responses=responses(401, 503))
def model_metrics():
    return translate.model_metrics(store.trends_data()["model"])


@router.post("/simulate", tags=["Modèle"], summary="Probabilité V2 qu'une hausse soit durable",
             response_model=SimulationResponse, responses=responses(401, 422, 503))
def simulate(req: SimulationRequest):
    """Calculatrice « et si… ». Verdict : durable si probabilité ≥ 0,6 ; buzz si ≤ 0,4 ; sinon uncertain."""
    model = store.model_v2()
    if model is None:
        raise data_missing("Modèle V2 absent : lancez flavortrends spike2-build")
    prob = predict_proba(model, {"croissance_13s": req.growth_13w, "volatilite_26s": req.volatility_26w,
                                 "pic_ratio": req.spike_ratio, "acceleration": req.acceleration})
    verdict = "durable" if prob >= 0.6 else "buzz" if prob <= 0.4 else "uncertain"
    return {"durable_probability": round(prob, 3), "verdict": verdict,
            "note": "Estimation statistique (modèle V2) ; la simulation MiroFish n'est pas exécutée par cette route."}
