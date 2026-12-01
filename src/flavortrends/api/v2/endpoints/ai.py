from typing import Literal

from fastapi import APIRouter

from ...schemas.ai import AiHealth, AiWarmup, AskRequest, AskResponse, Indicators, Insight
from ..deps import AiServiceDep, FlavorId
from ..responses import responses

router = APIRouter(tags=["IA"])
Focus = Literal["complete", "trend", "buzz", "emerging", "business"]


@router.get("/ai/health", summary="État d'Ollama (LLM local) et modèle utilisé", response_model=AiHealth,
            responses=responses(401))
def ai_health(service: AiServiceDep):
    """Lecture seule, toujours 200 : `reachable=false` si Ollama est arrêté. Préchargement : POST /ai/warmup."""
    return service.health()


@router.post("/ai/warmup", summary="Charge le modèle en mémoire avant la première question",
             response_model=AiWarmup, responses=responses(401))
def ai_warmup(service: AiServiceDep):
    return service.warmup()


@router.get("/ai/indicators", summary="Indicateurs métier des arômes (sans LLM, immédiat)",
            response_model=list[Indicators], responses=responses(401, 503))
def ai_indicators(service: AiServiceDep):
    return service.indicators()


@router.get("/flavors/{flavor_id}/insight", summary="Explication métier d'un arôme rédigée par le LLM local",
            response_model=Insight, responses=responses(401, 404, 422, 503))
def flavor_insight(flavor_id: FlavorId, service: AiServiceDep, focus: Focus = "complete", use_llm: bool = True):
    """Chiffres calculés en Python, texte rédigé par le LLM : 20 à 80 s la première fois sur processeur, puis cache.
    Ollama indisponible : texte modèle (`generated_by: fallback`)."""
    return service.insight(flavor_id, focus, use_llm)


@router.post("/ask", summary="Une question en français, une réponse appuyée sur des faits",
             response_model=AskResponse, responses=responses(401, 422, 503))
def ask(req: AskRequest, service: AiServiceDep):
    """Faits numérotés [F1]… calculés par le projet ; le LLM local rédige en les citant, sa réponse est refusée si
    elle invente un chiffre. Ollama absent ou trop lent : réponse calculée. `use_llm=false` : immédiat.
    Avec l'IA : 10 à 50 s sur processeur (chargement du modèle compris)."""
    return service.ask(req.question, req.use_llm)
