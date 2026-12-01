from typing import Literal

from fastapi import APIRouter

from ... import analyst
from .. import store, translate
from ..deps import FlavorId, from_outlook
from ..errors import responses
from ..schemas import AiHealth, AiWarmup, AskRequest, AskResponse, Indicators, Insight

router = APIRouter(tags=["IA"])


@router.get("/ai/health", summary="État d'Ollama (LLM local) et modèle utilisé", response_model=AiHealth,
            responses=responses(401))
def ai_health():
    """Lecture seule, toujours 200 : `reachable=false` si Ollama est arrêté. Préchargement : POST /ai/warmup."""
    return analyst.ollama_status()


@router.post("/ai/warmup", summary="Charge le modèle en mémoire avant la première question",
             response_model=AiWarmup, responses=responses(401))
def ai_warmup():
    status = analyst.ollama_status()
    ready = bool(status["reachable"] and status["model_installed"])
    if ready:
        analyst.warm()
    return {"warmed": ready}


@router.get("/ai/indicators", summary="Indicateurs métier des arômes (sans LLM, immédiat)",
            response_model=list[Indicators], responses=responses(401, 503))
def ai_indicators():
    trends = store.trends_data()["trends"]
    return [translate.indicators(t["trend_id"], t["aroma_name"], analyst.compute_indicators(t, trends))
            for t in trends]


@router.get("/flavors/{flavor_id}/insight", summary="Explication métier d'un arôme rédigée par le LLM local",
            response_model=Insight, responses=responses(401, 404, 422, 503))
def flavor_insight(flavor_id: FlavorId, focus: Literal["complete", "trend", "buzz", "emerging", "business"] = "complete",
                   use_llm: bool = True):
    """Chiffres calculés en Python, texte rédigé par le LLM. Première génération : 20 à 80 s sur processeur,
    puis cache (invalidé quand les données changent). Ollama indisponible : texte modèle (`generated_by: fallback`)."""
    d = store.trends_data()
    r = analyst.insight(store.trend(flavor_id), d["trends"], d["generated_at"], focus=focus, use_llm=use_llm)
    return translate.insight(r)


@router.post("/ask", summary="Une question en français, une réponse appuyée sur des faits",
             response_model=AskResponse, responses=responses(401, 422, 503))
def ask(req: AskRequest):
    """Faits numérotés [F1]… calculés par le projet ; le LLM local rédige en les citant, sa réponse est refusée si
    elle invente un chiffre. Ollama absent ou trop lent : réponse calculée. `use_llm=false` : immédiat.
    Avec l'IA : 10 à 50 s sur processeur (chargement du modèle compris)."""
    from ... import assistant, outlook
    r = from_outlook(lambda: assistant.ask(req.question, outlook.bundle(), use_llm=req.use_llm, cache=True),
                     what="la question")
    return translate.ask(r)
