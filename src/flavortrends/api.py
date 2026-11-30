"""API Data pour l'équipe Tech (FastAPI) : sert les résultats SPIKE-2 calculés sur données réelles.

Lancement : flavortrends serve   puis   http://localhost:8000/docs   (Swagger interactif)
Les réponses sont pré-calculées (data/sample/trends_scored.json) : instantanées et sans dépendance réseau,
donc fiables en démo. Pour les rafraîchir : flavortrends spike2-build.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .config import ROOT
from .spike2 import predict_proba

SAMPLE = ROOT / "data" / "sample"
log = logging.getLogger(__name__)

DESCRIPTION = """
Tendances d'arômes calculées sur **données réelles** (Google Trends, Open Food Facts, presse, réseaux, Wikipédia).

- **V1** = règle simple « gros pic = buzz » (premier résultat).
- **V2** = régression logistique validée en leave-one-flavor-out (modèle du prototype).
- **MiroFish** = simulation séparée, `null` tant qu'aucune simulation n'a été exécutée.

### Quelle route pour quoi ?
| Besoin côté Tech | Route |
|---|---|
| Vérifier que l'API répond et la date des données | `GET /api/v1/health` |
| Liste des 102 arômes (dashboard, rayons du supermarché 3D) | `GET /api/v1/trends` |
| Fiche détaillée d'un arôme (courbe, preuves, points de vigilance) | `GET /api/v1/trends/{trend_id}` |
| Fiabilité du modèle (panneau « validation ») | `GET /api/v1/model-metrics` |
| Calculatrice « et si… » (variables saisies à la main) | `POST /api/v1/simulate` |
| Indicateurs métier des 102 arômes (buzz score, trend status…) | `GET /api/v1/ai/indicators` |
| Explication en langage simple d'un arôme (LLM local) | `GET /api/v1/trends/{trend_id}/insight` |
| Prévision à 3, 6 et 12 mois avec confiance (16 pays) | `GET /api/v1/trends/{trend_id}/forecast?geo=FR` |
| Classement des arômes d'un pays (ex. directions « très sûres ») | `GET /api/v1/forecasts` |
| Scénarios haut / central / bas à 12 mois | `GET /api/v1/trends/{trend_id}/scenarios` |
| Arômes à surveiller (diffusion entre pays) | `GET /api/v1/diffusion/radar` |
| **Que faire de chaque arôme dans un pays (agir, surveiller, prudence, recul)** | `GET /api/v1/priorities?geo=FR&segment=boissons` |
| **Que faire dans toute une région (Europe, Amériques, Asie-Pacifique)** | `GET /api/v1/regions/europe/priorities` |
| Ce mois-ci dans un pays (directions sûres, durable / buzz) | `GET /api/v1/signals?geo=FR` |
| Un arôme dans tous les pays | `GET /api/v1/trends/{trend_id}/countries` |
| Fiabilité mesurée de chaque affirmation (dont la vérification 2026) | `GET /api/v1/reliability` |
| **Assistant : une question en français, une réponse appuyée sur des faits** | `POST /api/v1/ask` |
| Ollama est-il joignable (et préchargement du modèle) | `GET /api/v1/ai/health` |

### Erreurs
Toutes les erreurs renvoient du JSON avec un champ `detail`. Chaque route liste ses erreurs possibles, avec un
exemple réel.

| Code | Quand | Que faire côté application |
|---|---|---|
| `404` | arôme inconnu, ou pas de prévision pour cet arôme dans ce pays (volume de recherche trop faible) | proposer la liste des arômes ou `geo=WORLD` ; ce n'est pas une panne |
| `422` | paramètre ou corps invalide : `detail` est une **liste**, `loc` indique le champ (`["query","geo"]`) et `msg` la raison | corriger l'appel |
| `503` | résultats jamais calculés sur ce serveur : `detail` cite la commande à lancer | afficher « données indisponibles », ne pas réessayer en boucle |
| `500` | erreur inattendue : `{"detail": "...", "error": "internal_error"}`, le détail reste dans le journal du serveur | réessayer une fois, puis message générique |

Ne sont **pas** des erreurs : Ollama absent ou lent (`/ask` et `/insight` répondent en 200 avec `generated_by` à
`calcul` ou `fallback`), et `direction: null` (le système ne tranche pas, c'est une réponse valide).

### Délais
Toutes les routes répondent immédiatement (données pré-calculées), sauf l'IA sur processeur :
`POST /api/v1/ask` 10 à 25 s (`use_llm=false` : immédiat), `/insight` 20 à 60 s la première fois, puis en cache.

Guide d'intégration complet : `docs/API.md` dans le dépôt.

Les données sont recalculées chaque nuit (3 h) ; `generated_at` (UTC) indique leur date.
"""

app = FastAPI(
    title="FlavorTrends · API Data",
    description=DESCRIPTION,
    version="1.5.0",
    swagger_ui_parameters={"displayRequestDuration": True, "docExpansion": "list", "defaultModelsExpandDepth": 0,
                           "filter": True},
    openapi_tags=[
        {"name": "Données", "description": "Arômes, scores et fiches (lecture seule)"},
        {"name": "Modèle", "description": "Validation du modèle V2 et simulation"},
        {"name": "IA", "description": "AI Trend Analyst : explications métier rédigées par un LLM local (Ollama). "
                                      "Les chiffres viennent toujours de la Data, jamais du LLM."},
        {"name": "Prévisions", "description": "Courbes à 3, 6 et 12 mois, durabilité des hausses (V4), diffusion "
                                              "entre pays et scénarios. Chaque affirmation porte sa fiabilité "
                                              "mesurée sur 2019-2025."},
        {"name": "Système", "description": "État de l'API"},
    ],
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------------------------------------------------------------- schémas (documentation Swagger)
# Ils décrivent les réponses sans les filtrer : les routes renvoient les données telles quelles.

class ErrorResponse(BaseModel):
    detail: str = Field(..., examples=["Arôme inconnu : pitaya"])
    error: str | None = Field(None, description="Type d'exception (erreurs 500 uniquement)")


class Health(BaseModel):
    status: Literal["ok"]
    generated_at: str = Field(..., description="Date de calcul des données (ISO 8601, UTC)",
                              examples=["2026-11-12T05:27:22+00:00"])
    trends: int = Field(..., description="Nombre d'arômes disponibles", examples=[102])


class Scores(BaseModel):
    v1_rule_verdict: Literal["buzz", "perenne"] | None = Field(
        None, description="V1 : « buzz » si pic ≥ 1,5 × la moyenne. null si l'arôme n'est pas en vraie hausse")
    v2_perennity_score: int | None = Field(
        None, ge=0, le=100, description="V2 : probabilité (0-100) que la hausse soit durable. null hors hausse")
    mirofish_simulation_score: int | None = Field(None, description="Toujours null (simulation non exécutée)")
    confidence_level: Literal["haute", "moyenne", "basse"]


class Metrics(BaseModel):
    search_growth_13w_pct: float | None = Field(None, description="Croissance Google Trends sur 13 semaines (%)")
    search_growth_52w_pct: float | None = Field(None, description="Croissance vs la même période l'an dernier (%)")
    search_volatility_26w: float | None = Field(None, description="Écart-type / moyenne sur 26 semaines")
    search_spike_ratio: float | None = Field(None, description="Pic des 13 dernières semaines / moyenne sur 26")
    popularity_vs_vanilla: float | None = Field(None, description="Obsolète, souvent null")
    wikipedia_growth_12m_relative_pts: float | None = Field(
        None, description="Croissance Wikipédia sur 12 mois, en points au-dessus de la médiane des arômes")
    openfoodfacts_products_count: int | None = Field(None, description="Produits en rayon citant l'arôme")
    openfoodfacts_brands: int | None = None
    openfoodfacts_countries: int | None = None
    press_mentions_30d: int | None = None
    social_mentions_30d: int | None = None
    youtube_views_30d: int | None = None
    sponsored_share_30d: float | None = Field(None, description="Part de contenus sponsorisés (0-1)")
    efsa_regulatory_status: str | None = Field(None, examples=["non_verifie"])


class SeriesPoint(BaseModel):
    week: str = Field(..., examples=["2024-11-10"])
    value: float | None = Field(None, description="Indice Google Trends (0-100)")


class Series(BaseModel):
    google_trends_world_weekly: list[SeriesPoint] = Field(..., description="104 semaines, monde")


class Evidence(BaseModel):
    source: str = Field(..., examples=["google_news"])
    date: str | None = Field(None, examples=["2026-11-12"])
    title: str | None = None
    url: str | None = None


class MiroFish(BaseModel):
    status: str = Field(..., examples=["fiche_prete"])
    packet: str | None = Field(None, description="Chemin de la fiche ; contenu via /trends/{id}/packet")
    simulation: dict | None = None


PRODUCT_TYPE_IDS = Literal["desserts-lactes", "produits-laitiers", "boissons", "glaces", "confiseries", "chocolats",
                           "biscuits", "viennoiseries", "cereales", "snacks", "sauces", "plats", "vegetal",
                           "nutrition"]


class ProductType(BaseModel):
    id: PRODUCT_TYPE_IDS = Field(..., examples=["boissons"])
    label: str = Field(..., examples=["Boissons"])
    products: int = Field(..., description="Produits Open Food Facts de ce type qui citent l'arôme")
    share: float | None = Field(None, description="Part des produits de l'arôme (0-1) ; null si basis = famille")
    basis: Literal["produits", "famille"] = Field(
        ..., description="« produits » = calculé sur les vrais produits ; « famille » = aucun produit, "
                         "type déduit de la famille de l'arôme")


class TrendSummary(BaseModel):
    trend_id: str = Field(..., examples=["matcha"])
    aroma_name: str = Field(..., examples=["Matcha"])
    aroma_name_en: str
    family: str = Field(..., examples=["herbace"])
    category_3d_aisle: str = Field(..., description="Libellé du type principal (= product_types[0].label)",
                                   examples=["Boissons"])
    main_product_type: PRODUCT_TYPE_IDS = Field(..., description="Identifiant du type principal (rayon 3D)")
    product_types: list[ProductType] = Field(
        ..., description="Types de produits associés, du plus fréquent au moins fréquent : tout type qui pèse "
                         "au moins 10 % des produits de l'arôme (et 2 produits), toujours au moins un")
    status_label: str = Field(..., examples=["Stable", "En hausse : probablement passager (buzz)", "En baisse",
                                              "En hausse saisonnière (niveau proche de l'an dernier)",
                                              "Volume de recherche trop faible pour conclure"])
    scores: Scores
    metrics: Metrics
    evidence: list[Evidence] = Field(..., description="Jusqu'à 6 titres réels récents (presse, YouTube)")
    watch_points: list[str] = Field(..., description="Points de vigilance en français")
    mirofish: MiroFish
    data_origin: Literal["reel"]


class Trend(TrendSummary):
    series: Series


class TrendList(BaseModel):
    count: int
    generated_at: str
    trends: list[TrendSummary] = Field(..., description="Avec include_series=true, chaque arôme a aussi `series`")


class ModelMetrics(BaseModel):
    model_version: str = Field(..., examples=["V2"])
    n_cases: int
    n_flavors: int
    n_perenne: int
    n_buzz: int
    validation: str
    accuracy: float
    balanced_accuracy: float
    buzz_detectes: float
    precision_buzz: float
    roc_auc: float | None = None
    confusion_matrix: dict[str, int]
    baselines: dict[str, dict[str, float]] = Field(..., description="v1_regle_gros_pic, reference_toujours_perenne")
    features: list[str]
    coefficients: dict[str, float]


class SimulationResponse(BaseModel):
    v2_probability_perenne: float = Field(..., ge=0, le=1, examples=[0.42])
    verdict: Literal["durable", "buzz probable", "incertain"]
    note: str


class ValidationErrorItem(BaseModel):
    type: str = Field(..., examples=["literal_error"],
                      description="nature de l'erreur : literal_error, string_too_short, missing, json_invalid…")
    loc: list[str | int] = Field(..., examples=[["query", "geo"]], description="où : query, path ou body, puis le champ")
    msg: str = Field(..., examples=["Input should be 'WORLD', 'FR', 'GB', … or 'AU'"])
    input: object | None = Field(None, examples=["XX"], description="valeur reçue")
    ctx: dict | None = None


class ValidationErrorResponse(BaseModel):
    detail: list[ValidationErrorItem]


def _err(code: int, description: str, example: dict, model=ErrorResponse) -> dict:
    return {code: {"model": model, "description": description, "content": {"application/json": {"example": example}}}}


ERR_404 = _err(404, "Arôme inconnu : proposer la liste (`GET /api/v1/trends`)", {"detail": "Arôme inconnu : pitaya"})
ERR_404_GEO = _err(404, "Arôme inconnu, ou pas de prévision pour cet arôme dans ce pays (volume de recherche trop "
                        "faible). Ce n'est pas une panne : masquer le bloc ou proposer `geo=WORLD`",
                   {"detail": "Pas de prévision pour yuzu / JP (volume de recherche trop faible dans ce pays)"})
ERR_404_PAYS = _err(404, "Aucune prévision calculée pour ce pays",
                    {"detail": "Pas de prévision pour FR (volume de recherche trop faible dans ce pays)"})
ERR_422 = _err(422, "Paramètre ou corps invalide : `detail` est une liste ; `loc` donne le champ, `msg` la raison. "
                    "Exemples réels : `geo=XX`, `segment=bonbons`, `region=afrique`, question de moins de 3 caractères, "
                    "JSON mal formé",
               {"detail": [{"type": "literal_error", "loc": ["query", "geo"],
                            "msg": "Input should be 'WORLD', 'FR', 'GB', 'DE', 'ES', 'IT', 'CH', 'US', 'CA', 'BR', "
                                   "'MX', 'JP', 'KR', 'IN', 'TH' or 'AU'", "input": "XX"}]}, ValidationErrorResponse)
ERR_503 = _err(503, "Données ou modèle absents sur ce serveur (calcul jamais lancé) : ne pas réessayer en boucle",
               {"detail": "Données absentes : lancez flavortrends spike2-build"})
ERR_503_FC = _err(503, "Résultats de prévision absents sur ce serveur (calcul jamais lancé) : ne pas réessayer en "
                       "boucle", {"detail": "Résultats absents (previsions.json) : lancez flavortrends forecast / v4 / "
                                            "diffusion"})
ERR_500 = _err(500, "Erreur inattendue : le détail reste dans le journal du serveur. Réessayer une fois",
               {"detail": "Erreur interne de l'API (détail dans le journal du serveur)", "error": "internal_error"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """Erreur imprévue : JSON lisible au lieu d'un texte brut, et trace complète dans le terminal de l'API."""
    log.exception("Erreur sur %s %s", request.method, request.url.path)
    # Message générique : le détail (qui peut contenir un chemin, un hôte ou un nom d'utilisateur de la base)
    # reste dans le journal de l'API et n'est jamais envoyé au visiteur.
    return JSONResponse(status_code=500, content={"detail": "Erreur interne de l'API (détail dans le journal du serveur)",
                                                  "error": "internal_error"})


@lru_cache(maxsize=1)
def _data() -> dict:
    path = SAMPLE / "trends_scored.json"
    if not path.exists():
        raise HTTPException(503, "Données absentes : lancez flavortrends spike2-build")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _model() -> dict | None:
    path = SAMPLE / "model_v2.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@app.get("/api/v1/health", summary="État de l'API et date des données", tags=["Système"],
         responses={200: {"model": Health}, **ERR_503, **ERR_500})
def health():
    d = _data()
    return {"status": "ok", "generated_at": d["generated_at"], "trends": d["count"]}


@app.get("/api/v1/trends", summary="Liste des arômes (dashboard et supermarché 3D)", tags=["Données"],
         description="Route principale pour le front. Filtres optionnels, insensibles à la casse : "
                     "`category` = identifiant d'un des 14 types de produits (ex. `glaces`, `desserts-lactes`) ; "
                     "renvoie les arômes associés à ce type (principal ou secondaire). "
                     "`status` = partie du statut (ex. `buzz`, `stable`). "
                     "`include_series=true` ajoute la courbe de 104 semaines à chaque arôme (réponse plus lourde).",
         responses={200: {"model": TrendList}, **ERR_503, **ERR_500})
def list_trends(category: str | None = None, status: str | None = None, include_series: bool = False):
    items = _data()["trends"]
    if category:
        c = category.lower()
        items = [t for t in items
                 if any(c == pt["id"] or c in pt["label"].lower() for pt in t.get("product_types", []))
                 or c in t["category_3d_aisle"].lower()]
    if status:
        items = [t for t in items if status.lower() in t["status_label"].lower()]
    if not include_series:
        items = [{k: v for k, v in t.items() if k != "series"} for t in items]
    return {"count": len(items), "generated_at": _data()["generated_at"], "trends": items}


class ProductTypeCount(BaseModel):
    id: PRODUCT_TYPE_IDS
    label: str
    flavors_main: int = Field(..., description="Arômes dont c'est le type principal")
    flavors_any: int = Field(..., description="Arômes associés à ce type (principal ou secondaire)")


@app.get("/api/v1/product-types", summary="Les 14 types de produits (rayons 3D) et leur nombre d'arômes",
         tags=["Données"], responses={200: {"model": list[ProductTypeCount]}, **ERR_503, **ERR_500})
def product_types():
    from .product_types import PRODUCT_TYPES
    trends = _data()["trends"]
    return [{"id": tid, "label": label,
             "flavors_main": sum(t.get("main_product_type") == tid for t in trends),
             "flavors_any": sum(any(pt["id"] == tid for pt in t.get("product_types", [])) for t in trends)}
            for tid, label, _, _ in PRODUCT_TYPES]


@app.get("/api/v1/trends/{trend_id}", summary="Fiche complète d'un arôme (rapport détaillé)", tags=["Données"],
         description="`trend_id` = identifiant anglais en minuscules, tel que renvoyé par /trends "
                     "(ex. `matcha`, `curry`, `dragon_fruit`). Inclut la courbe Google Trends.",
         responses={200: {"model": Trend}, **ERR_404, **ERR_503, **ERR_500})
def get_trend(trend_id: str):
    for t in _data()["trends"]:
        if t["trend_id"] == trend_id:
            return t
    raise HTTPException(404, f"Arôme inconnu : {trend_id}")


@app.get("/api/v1/trends/{trend_id}/packet", response_class=PlainTextResponse,
         summary="Fiche Markdown prête pour MiroFish", tags=["Données"],
         responses={200: {"content": {"text/plain": {}}, "description": "Fiche au format Markdown"},
                    **ERR_404, **ERR_500})
def get_packet(trend_id: str):
    path = SAMPLE / "mirofish_packets" / f"{trend_id}.md"
    if not path.exists():
        raise HTTPException(404, f"Fiche absente : {trend_id}")
    return path.read_text(encoding="utf-8")


@app.get("/api/v1/model-metrics", summary="Validation du modèle V2, comparé à V1 (matrice de confusion, F1, comparaisons)",
         tags=["Modèle"], responses={200: {"model": ModelMetrics}, **ERR_503, **ERR_500})
def model_metrics():
    return _data()["model"]


# ---------------------------------------------------------------- IA : AI Trend Analyst (Ollama local)
FocusName = Literal["complete", "trend", "buzz", "emerging", "business"]


class IndicatorDefinition(BaseModel):
    type: str
    definition: str


class Indicators(BaseModel):
    trend_id: str
    aroma_name: str
    trend_status: Literal["exploding", "emerging", "growing", "seasonal", "stable", "declining", "insufficient_data"]
    trend_status_reason: str
    growth_rate: float | None = Field(None, description="Évolution des recherches Google sur 13 semaines, en %")
    buzz_score: int | None = Field(None, ge=0, le=100, description="Bêta : rang relatif de l'attention médiatique")
    trend_score: int | None = Field(None, ge=0, le=100, description="Bêta : rang relatif de la dynamique de recherche")
    perennity_score_v2: int | None = Field(None, description="Modèle V2 : probabilité (0-100) que la hausse dure 1 an")
    confidence_level: Literal["high", "medium", "low"]


class Insight(Indicators):
    trend_summary: str
    evolution_explanation: str
    key_drivers: list[str]
    business_opportunity: str
    recommendation: str
    data_limitations: list[str]
    indicator_definitions: dict[str, IndicatorDefinition]
    focus: FocusName
    generated_by: Literal["llm", "fallback"] = Field(
        ..., description="« llm » = texte rédigé par Ollama ; « fallback » = texte modèle (Ollama indisponible)")
    model: str | None = None
    llm_error: str | None = Field(None, description="Raison du repli, si generated_by = fallback")
    llm_seconds: float | None = None
    llm_attempts: int = Field(..., description="0 = LLM non appelé ; 2 ou 3 = la première réponse a été corrigée")
    warnings: list[str] = Field(..., description="Avertissements éventuels sur la réponse")
    data_generated_at: str
    cached: bool


def _trend(trend_id: str) -> dict:
    for t in _data()["trends"]:
        if t["trend_id"] == trend_id:
            return t
    raise HTTPException(404, f"Arôme inconnu : {trend_id}")


class AIHealth(BaseModel):
    reachable: bool = Field(..., description="Ollama répond-il ?")
    host: str = Field(..., examples=["http://127.0.0.1:11434"])
    model: str = Field(..., examples=["qwen2.5:7b"])
    model_installed: bool = Field(..., description="le modèle est-il installé (sinon : ollama pull <modèle>)")
    installed_models: list[str] | None = None
    error: str | None = Field(None, description="raison si Ollama est injoignable")


@app.get("/api/v1/ai/health", tags=["IA"], summary="État d'Ollama (LLM local) et modèle utilisé",
         description="Répond toujours en 200 : `reachable=false` si Ollama est arrêté (l'assistant donne alors sa "
                     "réponse calculée). Si le modèle est prêt, il est préchargé en mémoire pour la première question.",
         responses={200: {"model": AIHealth}, **ERR_500})
def ai_health():
    from . import analyst
    st = analyst.ollama_status()
    if st["reachable"] and st["model_installed"]:
        analyst.warm()             # le site vérifie l'IA à l'ouverture : le modèle se charge avant la 1re question
    return st


@app.get("/api/v1/ai/indicators", tags=["IA"],
         summary="Indicateurs métier des 102 arômes (instantané, sans LLM)",
         description="Trend status, growth rate, buzz score, trend score, confiance. Calculés en Python à partir "
                     "des données Data (aucun LLM, réponse immédiate). Définitions : voir /ai/insight.",
         responses={200: {"model": list[Indicators]}, **ERR_503, **ERR_500})
def ai_indicators():
    from . import analyst
    trends = _data()["trends"]
    return [{"trend_id": t["trend_id"], "aroma_name": t["aroma_name"], **analyst.compute_indicators(t, trends)}
            for t in trends]


@app.get("/api/v1/trends/{trend_id}/insight", tags=["IA"],
         summary="Explication métier d'un arôme par l'AI Trend Analyst (LLM local Ollama)",
         description="Les chiffres et le statut sont calculés en Python ; le LLM ne rédige que le texte. "
                     "Première génération : 20 à 60 s sur CPU, puis réponse instantanée (cache, invalidé à chaque "
                     "recalcul nocturne des données). Si Ollama est indisponible, la réponse arrive quand même "
                     "avec un texte modèle (`generated_by: fallback`) et la raison dans `llm_error`.\n\n"
                     "`focus` : complete (défaut), trend, buzz, emerging, business. "
                     "`refresh=true` force une nouvelle génération. `use_llm=false` = texte modèle immédiat.",
         responses={200: {"model": Insight}, **ERR_404, **ERR_503, **ERR_500})
def trend_insight(trend_id: str, focus: FocusName = "complete", refresh: bool = False, use_llm: bool = True):
    from . import analyst
    d = _data()
    return analyst.insight(_trend(trend_id), d["trends"], d["generated_at"], focus=focus, refresh=refresh,
                           use_llm=use_llm)


class SimulationRequest(BaseModel):
    """Variables d'un arôme EN HAUSSE (mêmes définitions que les cas de référence)."""
    croissance_13s: float = Field(0.45, description="croissance sur 13 semaines (0.45 = +45 %)")
    croissance_52s: float | None = Field(0.30, description="vs la même période l'an dernier")
    volatilite_26s: float | None = Field(0.25, description="écart-type / moyenne sur 26 semaines")
    pic_ratio: float | None = Field(1.4, description="pic des 13 dernières semaines / moyenne sur 26")
    acceleration: float | None = Field(1.1, description="moyenne 4 semaines / moyenne 13 semaines")
    popularite_vs_ancre: float | None = Field(0.2, description="non utilisé par V2 (conservé pour compatibilité)")
    produits_marche: float | None = Field(3.0, description="non utilisé par V2 (conservé pour compatibilité)")


@app.post("/api/v1/simulate", summary="Probabilité V2 qu'une hausse soit durable, pour des variables données",
          tags=["Modèle"],
          description="Calculatrice « et si… » : ne renvoie PAS les données des arômes (pour ça : GET /api/v1/trends). "
                      "V2 n'utilise que pic_ratio, volatilite_26s, acceleration et croissance_13s. "
                      "Verdict : durable si probabilité ≥ 0,6 ; buzz probable si ≤ 0,4 ; sinon incertain.",
          responses={200: {"model": SimulationResponse}, **ERR_503, **ERR_500})
def simulate(req: SimulationRequest):
    m = _model()
    if m is None:
        raise HTTPException(503, "Modèle V2 absent : lancez flavortrends spike2-build")
    prob = predict_proba(m, req.model_dump())
    return {"v2_probability_perenne": round(prob, 3), "verdict": "durable" if prob >= 0.6 else
            "buzz probable" if prob <= 0.4 else "incertain",
            "note": "Estimation statistique (modèle V2) ; la simulation MiroFish n'est pas exécutée par cette route."}


# ---------------------------------------------------------------- jour 5 : prévisions, durabilité, diffusion, scénarios
# Résultats des modèles des jours 2 à 4, servis tels quels (aucun calcul lourd, aucun appel au LLM).

GeoCode = Literal["WORLD", "FR", "GB", "DE", "ES", "IT", "CH", "US", "CA", "BR", "MX", "JP", "KR", "IN", "TH", "AU"]
HorizonName = Literal["3 mois", "6 mois", "12 mois"]
ConfidenceName = Literal["très sûre", "sûre", "incertaine"]


class Range80(BaseModel):
    bas: float | None = Field(None, description="Borne basse (dépassée vers le bas environ 1 fois sur 10)")
    haut: float | None = Field(None, description="Borne haute (dépassée vers le haut environ 1 fois sur 10)")


class HorizonForecast(BaseModel):
    horizon: HorizonName
    evolution: float | None = Field(None, description="Recherches prévues vs les mêmes mois un an avant (0.12 = +12 %)",
                                    examples=[0.12])
    fourchette_80: Range80
    direction: Literal["hausse", "baisse"] | None = Field(None, description="null = direction non tranchée")
    confiance: ConfidenceName
    justesse_mesuree: float | None = Field(
        None, description="Part des directions justes sur 2019-2025 pour ce niveau de confiance (null si incertaine)",
        examples=[0.948])
    sens_juste_tous_cas: float | None = Field(None, description="Part des directions justes, tous cas confondus")
    couverture_fourchette_mesuree: float | None = Field(None, description="Part des cas tombés dans la fourchette")


class Durability(BaseModel):
    hausse_depuis: str = Field(..., examples=["2026-07"])
    avis: str = Field(..., description="Moment du verdict : à l'alerte, à +3 mois ou à +6 mois")
    verdict: Literal["durable", "buzz", "incertain"]
    probabilite_durable: float | None = None
    justesse_mesuree: float | None = Field(None, description="Part des verdicts justes sur 2019-2025 (null : incertain)")


class RadarItem(BaseModel):
    flavor_id: str
    aroma_name: str
    decollage_pays: str = Field(..., description="Pays meneur où l'arôme vient de décoller", examples=["JP"])
    decollage_mois: str = Field(..., examples=["2026-06"])
    a_surveiller_pays: str = Field(..., description="Pays qui suit souvent ce meneur, pas encore décollé")
    avance_typique_mois: int
    suivi_12_mois_mesure: float | None = Field(None, description="Sur 2019-2025 : part des décollages suivis en 12 mois")
    taux_de_base: float | None = Field(None, description="Même chose au hasard (pour comparer)")
    gain: float | None = None


class Curve(BaseModel):
    base_100: str = Field(..., description="Indice propre à chaque série : 100 = moyenne des 12 derniers mois réels")
    debut_historique: str = Field(..., examples=["2023-11"])
    historique: list[float] = Field(..., description="36 mois réels")
    debut_prevision: str = Field(..., examples=["2026-11"])
    prevision: list[float] = Field(..., description="12 mois prévus (combinaison pondérée)")
    bas: list[float] = Field(..., description="Borne basse de la fourchette à 80 %, mois par mois")
    haut: list[float] = Field(..., description="Borne haute de la fourchette à 80 %, mois par mois")


ActionLevelName = Literal["agir", "surveiller", "prudence", "recul", "neutre"]


class ActionLevel(BaseModel):
    niveau: ActionLevelName = Field(..., description="agir = hausse en cours jugée durable ; surveiller = signal court "
                                                     "terme ou pays en avance ; prudence = buzz probable ; recul = "
                                                     "baisse sûre à 3 mois ; neutre = rien de tranché")
    libelle: str = Field(..., examples=["Agir maintenant"])
    raison: str = Field(..., description="Phrase-clé calculée (aucun texte inventé), prête à afficher",
                        examples=["Zaatar (France) : hausse en cours depuis 2026-02, jugée durable (probabilité 75 %)."])
    fiabilite_mesuree: float | None = Field(None, description="Part des signaux de ce type justes sur 2019-2025",
                                            examples=[0.901])
    horizon_fiabilite: str | None = Field(None, examples=["6 mois après l'alerte"])
    preuve: str | None = Field(None, description="Ce que mesure `fiabilite_mesuree`")
    score: float | None = Field(None, description="Ordre dans le niveau (probabilité durable, ampleur prévue…)")


class ProductContext(BaseModel):
    nouveaux_produits_12_mois: int = Field(..., description="Nouveaux produits dont le nom cite l'arôme")
    part_12_mois: float = Field(..., description="Part des nouveaux produits (0.002 = 0,2 %)")
    part_12_mois_avant: float | None = Field(None, description="Même part sur les 12 mois précédents")
    periode: str | None = Field(None, examples=["2025-11 à 2026-10"])
    source: str | None = None
    usage: str | None = Field(None, description="Contexte descriptif uniquement, jamais une prédiction")


SegmentName = Literal["boissons", "laitier", "sucre", "sale", "nutrition"]
RegionName = Literal["europe", "ameriques", "asie_pacifique"]


class SegmentShare(BaseModel):
    id: SegmentName
    libelle: str
    part: float = Field(..., description="Part des produits de l'arôme dans ce segment (Open Food Facts)")


class Segment(BaseModel):
    principal: SegmentName = Field(..., description="Segment du type de produit principal de l'arôme")
    libelle: str = Field(..., examples=["Boissons"])
    tous: list[SegmentShare] = Field(..., description="Tous les segments de l'arôme, le principal en premier")


class ForecastCard(BaseModel):
    flavor_id: str = Field(..., examples=["matcha"])
    aroma_name: str
    geo: GeoCode
    geo_label: str
    donnees_jusqu_a: str = Field(..., description="Dernier mois complet utilisé", examples=["2026-10"])
    reference: str
    methode: str
    horizons: list[HorizonForecast]
    courbe: Curve | None = Field(None, description="Courbe mois par mois (moyenne de chaque fenêtre = `horizons`)")
    durabilite_hausse_en_cours: Durability | None = Field(None, description="Verdict V4 si une hausse est en cours")
    radar_diffusion: list[RadarItem] = Field(..., description="Signaux de diffusion vers ce pays (seulement les paires "
                                                               "de pays meilleures que le hasard sur 2019-2025)")
    niveau_action: ActionLevel = Field(..., description="Que faire de cet arôme dans ce pays (radar d'opportunités)")
    produits_lances: ProductContext | None = Field(None, description="Produits déjà lancés (null : pays trop peu "
                                                                     "couvert par Open Food Facts)")
    segment: Segment | None = Field(None, description="Marché(s) de l'arôme : boissons, laitier, sucré, salé, nutrition")
    region: RegionName | None = Field(None, description="Région du pays (null pour le monde)")


class ForecastItem(BaseModel):
    flavor_id: str
    aroma_name: str
    geo: GeoCode
    horizon: HorizonName
    evolution: float | None
    fourchette_80: Range80
    direction: Literal["hausse", "baisse"] | None
    confiance: ConfidenceName
    justesse_mesuree: float | None


class ScenarioTexts(BaseModel):
    haut: str
    central: str
    bas: str
    a_surveiller: str


class ScenarioCard(BaseModel):
    geo: GeoCode
    flavor_id: str
    aroma_name: str
    horizon: Literal["12 mois"]
    reference: str
    chiffres: dict[str, float | None] = Field(..., description="haut / central / bas (0.12 = +12 %)")
    textes: ScenarioTexts
    signaux: list[str]
    facts: str = Field(..., description="Faits chiffrés donnés à l'IA (seule source du texte)")
    generated_by: Literal["llm", "fallback"] = Field(..., description="llm = rédigé par Ollama (contrôlé) ; "
                                                                      "fallback = texte calculé")
    model: str | None = None
    llm_error: str | None = None
    au_dela_12_mois: str
    a_jour: bool


def _outlook(fn, *args):
    from . import outlook
    try:
        return fn(*args)
    except outlook.Missing as exc:
        raise HTTPException(503, f"Résultats absents ({exc}) : lancez flavortrends forecast / v4 / diffusion") from exc
    except KeyError as exc:
        raise HTTPException(404, f"Pas de prévision pour {exc.args[0] if exc.args else 'cet arôme'} "
                                 "(volume de recherche trop faible dans ce pays)") from exc


@app.get("/api/v1/trends/{trend_id}/forecast", tags=["Prévisions"],
         summary="Prévision d'un arôme à 3, 6 et 12 mois, avec sa fiabilité mesurée",
         description="Évolution des recherches vs les mêmes mois un an avant, fourchette à 80 %, direction et niveau "
                     "de confiance. `justesse_mesuree` = résultat du test 2019-2025 pour ce niveau de confiance. "
                     "Ajoute le verdict de durabilité V4 si une hausse est en cours, et le radar de diffusion.",
         responses={200: {"model": ForecastCard}, **ERR_404, **ERR_503, **ERR_500})
def trend_forecast(trend_id: str, geo: GeoCode = "WORLD"):
    from . import outlook
    return _outlook(outlook.forecast_card, geo, trend_id)


@app.get("/api/v1/forecasts", tags=["Prévisions"],
         summary="Classement des arômes d'un pays par évolution prévue",
         description="`confidence=très sûre` ne garde que les directions les plus fiables (98 % justes à 3 mois sur "
                     "2019-2025, environ 7 % des cas). « très sûre » n'existe qu'à 3 mois ; à 12 mois, aucune "
                     "direction n'est tranchée.",
         responses={200: {"model": list[ForecastItem]}, **ERR_503, **ERR_500})
def forecasts(geo: GeoCode = "WORLD", horizon: HorizonName = "3 mois", confidence: ConfidenceName | None = None):
    from . import outlook
    return _outlook(outlook.forecast_list, geo, horizon, confidence)


@app.get("/api/v1/trends/{trend_id}/scenarios", tags=["Prévisions"],
         summary="Trois scénarios à 12 mois (haut, central, bas), chiffrés par nos prévisions",
         description="Chiffres = fourchette à 80 % et prévision centrale. Texte rédigé à l'avance par un LLM local "
                     "(Ollama, open source) puis contrôlé (aucun chiffre ni cause inventés) ; s'il manque ou n'est "
                     "plus à jour, texte calculé (`generated_by: fallback`). Réponse immédiate, jamais d'appel au LLM.",
         responses={200: {"model": ScenarioCard}, **ERR_404, **ERR_503, **ERR_500})
def trend_scenarios(trend_id: str, geo: GeoCode = "WORLD"):
    from . import outlook
    return _outlook(outlook.scenarios_card, geo, trend_id)


@app.get("/api/v1/diffusion/radar", tags=["Prévisions"],
         summary="Radar : arômes qui viennent de décoller dans un pays meneur, pas encore dans ses suiveurs",
         description="Les paires meneur → suiveur viennent de 2004-2018 ; `suivi_12_mois_mesure` et `taux_de_base` "
                     "montrent leur fiabilité réelle sur 2019-2025 (signal faible : à croiser avec la prévision). "
                     "`geo` filtre sur le pays à surveiller.",
         responses={200: {"model": list[RadarItem]}, **ERR_503, **ERR_500})
def diffusion_radar(geo: GeoCode | None = None):
    from . import outlook
    return _outlook(lambda: outlook.radar_rows(outlook.bundle(), None, geo))


class DurabilityItem(Durability):
    flavor_id: str
    aroma_name: str


class Signals(BaseModel):
    geo: GeoCode
    geo_label: str
    donnees_jusqu_a: str = Field(..., examples=["2026-10"])
    hausses_sures_3_mois: list[ForecastItem] = Field(..., description="Directions « hausse » sûres ou très sûres")
    baisses_sures_3_mois: list[ForecastItem] = Field(..., description="Directions « baisse » sûres ou très sûres")
    hausses_durables: list[DurabilityItem] = Field(..., description="Hausses en cours jugées durables (V4)")
    buzz_probables: list[DurabilityItem] = Field(..., description="Hausses en cours jugées buzz probable (V4, signal "
                                                                  "d'alerte moins fiable que « durable »)")


class CountryForecast(BaseModel):
    geo: GeoCode
    geo_label: str
    aroma_name: str
    horizons: list[HorizonForecast]
    durabilite_hausse_en_cours: Durability | None = None
    niveau_action: ActionLevel


class PriorityItem(ActionLevel):
    flavor_id: str
    aroma_name: str
    evolution_3_mois: float | None = None
    produits_lances: ProductContext | None = None
    segment: Segment | None = None


class PriorityLevel(BaseModel):
    niveau: ActionLevelName
    libelle: str
    definition: str
    nombre: int
    aromes: list[PriorityItem] = Field(..., description="Classés du plus au moins marqué dans ce niveau")


class Priorities(BaseModel):
    geo: GeoCode
    geo_label: str
    donnees_jusqu_a: str = Field(..., examples=["2026-10"])
    segment: SegmentName | None = Field(None, description="Filtre appliqué (null : tous les arômes)")
    segment_libelle: str | None = None
    regle: str
    niveaux: list[PriorityLevel] = Field(..., description="Dans l'ordre : agir, surveiller, prudence, recul, neutre")
    preuves: dict = Field(..., description="Tests qui justifient (ou ont écarté) chaque règle, résultats négatifs "
                                           "compris : une hausse sûre à 3 mois ne dit presque rien à 12 mois ; les "
                                           "hausses durables ne sont presque pas suivies de plus de lancements dans "
                                           "Open Food Facts")


@app.get("/api/v1/priorities", tags=["Prévisions"],
         summary="Radar d'opportunités d'un pays : chaque arôme dans un niveau d'action",
         description="Agir maintenant (hausse en cours jugée durable, ≈ 90 % justes à +6 mois sur 2019-2025, contre "
                     "≈ 76 % au hasard), Surveiller, Prudence (buzz probable), En recul, Rien à signaler. Chaque arôme "
                     "porte une phrase-clé calculée, la fiabilité mesurée de son signal et, si le pays est couvert, le "
                     "nombre de produits déjà lancés (contexte, pas prédiction).",
         responses={200: {"model": Priorities}, **ERR_404, **ERR_503, **ERR_500})
def priorities(geo: GeoCode = "WORLD", segment: SegmentName | None = None):
    from . import outlook
    return _outlook(outlook.priorities, geo, segment)


class RegionCountry(BaseModel):
    geo: GeoCode
    geo_label: str
    raison: str
    fiabilite_mesuree: float | None = None


class RegionAroma(BaseModel):
    flavor_id: str
    aroma_name: str
    segment: Segment | None = None
    pays_suivis: list[GeoCode] = Field(..., description="Pays de la région où l'arôme est assez recherché")
    agir: list[RegionCountry]
    surveiller: list[RegionCountry]
    prudence: list[RegionCountry]
    recul: list[RegionCountry]


class RegionPriorities(BaseModel):
    region: RegionName
    region_libelle: str = Field(..., examples=["Europe"])
    pays: list[GeoCode]
    segment: SegmentName | None = None
    regle: str
    aromes: list[RegionAroma] = Field(..., description="Classés par nombre de pays à « agir », puis à « surveiller » "
                                                       "(les arômes sans aucun signal sont omis)")


@app.get("/api/v1/regions/{region}/priorities", tags=["Prévisions"],
         summary="Une région d'un coup : pour chaque arôme, les pays où agir, surveiller, être prudent",
         description="Europe (FR, GB, DE, ES, IT, CH), Amériques (US, CA, BR, MX), Asie-Pacifique (JP, KR, IN, TH, AU). "
                     "Un arôme à « agir » dans plusieurs pays d'une région est une opportunité plus large. `segment` "
                     "filtre par marché (boissons, laitier, sucre, sale, nutrition).",
         responses={200: {"model": RegionPriorities}, **ERR_503, **ERR_500})
def region_priorities(region: RegionName, segment: SegmentName | None = None):
    from . import outlook
    return _outlook(outlook.region_priorities, region, segment)


@app.get("/api/v1/signals", tags=["Prévisions"],
         summary="Ce mois-ci dans un pays : directions sûres et verdicts durable / buzz",
         description="Résumé prêt à afficher : hausses et baisses sûres à 3 mois (classées par ampleur), hausses en "
                     "cours jugées durables ou buzz probable. Chaque élément porte sa fiabilité mesurée sur 2019-2025.",
         responses={200: {"model": Signals}, **ERR_404, **ERR_503, **ERR_500})
def signals(geo: GeoCode = "WORLD"):
    from . import outlook
    return _outlook(outlook.signals, geo)


@app.get("/api/v1/trends/{trend_id}/countries", tags=["Prévisions"],
         summary="Un arôme dans tous les pays : prévisions 3 / 6 / 12 mois et verdict durable / buzz",
         description="Pays où l'arôme est assez recherché pour être prévu, classés par évolution prévue à 3 mois.",
         responses={200: {"model": list[CountryForecast]}, **ERR_404, **ERR_503, **ERR_500})
def trend_countries(trend_id: str):
    from . import outlook
    return _outlook(outlook.countries, trend_id)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=300, examples=["Quels arômes lancer en boisson en Europe ?"])
    use_llm: bool = Field(True, description="false : réponse calculée seulement (immédiate)")


class AskFact(BaseModel):
    id: int
    texte: str
    flavor_id: str | None = None
    geo: str | None = None


class AskResponse(BaseModel):
    question: str
    interpretation: dict = Field(..., description="arômes, pays, région, marché et intention repérés SANS IA")
    reponse: str
    sources: list[int] = Field(..., description="faits cités par la réponse")
    faits: list[AskFact]
    generated_by: Literal["llm", "calcul"]
    model: str | None = None
    essais: int
    probleme: str | None = Field(None, description="dernier défaut détecté si la réponse de l'IA a été refusée")
    secondes: float


@app.post("/api/v1/ask", tags=["IA"], response_model=AskResponse,
          summary="« Demandez à FlavorTrends » : une question en français, une réponse appuyée sur des faits",
          description="La question est lue sans IA (arômes, pays, régions, marchés), les faits viennent des résultats "
                      "du projet, numérotés [F1]… Le LLM local (Ollama) rédige en citant ses faits ; la réponse est "
                      "refusée si elle contient un chiffre absent des faits, une cause inventée ou une direction non "
                      "annoncée comme sûre. Après 2 refus (ou 22 s), ou si Ollama est absent : réponse calculée. `use_llm=false` : réponse calculée immédiate. Avec l'IA : environ 10 à 25 s sur processeur.",
          responses={**ERR_503, **ERR_500})
def ask(req: AskRequest):
    from . import assistant, outlook
    try:
        return assistant.ask(req.question, outlook.bundle(), use_llm=req.use_llm, cache=True)
    except outlook.Missing as exc:
        raise HTTPException(503, f"Résultats absents ({exc})") from exc


@app.get("/api/v1/reliability", tags=["Prévisions"],
         summary="Fiabilité mesurée de tout ce que l'API affirme (test unique 2019-2025)",
         description="Prévision (gain vs « comme l'an dernier », direction juste, couverture de la fourchette, "
                     "niveaux de confiance), durabilité V4 par moment du verdict, diffusion entre pays.",
         responses={200: {"description": "Clés principales : `prevision` (gain, sens juste, fourchette, confiance par "
                                        "niveau), `durabilite_v4`, `diffusion`, `niveaux_action`, "
                                        "`verification_apres_test` (prévisions faites depuis 2026 comparées à la "
                                        "réalité : `apres_test`, `test_2019_2025`, `mois_verifies`, IC 95 %)"},
                    **ERR_503_FC, **ERR_500})
def reliability():
    from . import outlook
    return _outlook(outlook.reliability_summary)


def _openapi() -> dict:
    """Contrat OpenAPI complété pour l'équipe tech : chaque route annonce ses erreurs réelles avec schéma et exemple
    (422 si elle a des paramètres ; 404 et 503 précis selon qu'elle porte sur un arôme, un pays ou les prévisions).
    Ne change aucune réponse de l'API, seulement sa documentation."""
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi
    o = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes,
                    tags=app.openapi_tags)
    comps = o.setdefault("components", {}).setdefault("schemas", {})
    for m in (ErrorResponse, ValidationErrorResponse):
        sch = m.model_json_schema(ref_template="#/components/schemas/{model}")
        for k, v in sch.pop("$defs", {}).items():
            comps.setdefault(k, v)
        comps[m.__name__] = sch

    def doc(e: dict) -> dict:
        (_, x), = e.items()
        return {"description": x["description"], "content": {"application/json": {
            "schema": {"$ref": f"#/components/schemas/{x['model'].__name__}"},
            "example": x["content"]["application/json"]["example"]}}}

    for path, ops in o["paths"].items():
        for op in ops.values():
            res, params = op["responses"], {q["name"] for q in op.get("parameters", [])}
            if params or "requestBody" in op:
                res["422"] = doc(ERR_422)
            if "404" in res:
                res["404"] = doc(ERR_404_GEO if {"trend_id", "geo"} <= params else ERR_404 if "trend_id" in params
                                 else ERR_404_PAYS if "geo" in params else ERR_404)
            if "503" in res:
                res["503"] = doc(ERR_503_FC if "Prévisions" in op.get("tags", []) or path == "/api/v1/ask"
                                 else ERR_503)
            if "500" in res:
                res["500"] = doc(ERR_500)
    app.openapi_schema = o
    return o


app.openapi = _openapi
