"""Contrat v2 : réponses validées (`response_model`), clés anglaises, ID entiers (ADR 0017 de hackathon-app).

Règles : un arôme a un `id` entier ; tout objet qui le désigne porte `flavor_id` (entier) et `flavor_name`.
Évolutions et probabilités en ratio (0.12 = +12 %), mois au format `YYYY-MM` (suffixe `_month`).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .vocab import (
    Confidence, Direction, GeoCode, HorizonMonths, Level, Momentum, RegionCode, SegmentCode, Status, Verdict,
)


# ---------------------------------------------------------------- système, arômes, modèle
class Health(BaseModel):
    status: Literal["ok"]
    generated_at: str = Field(..., description="Date de calcul des données (ISO 8601, UTC)")
    flavor_count: int


class ProductType(BaseModel):
    code: str = Field(..., examples=["boissons"])
    label: str
    products: int = Field(..., description="Produits Open Food Facts de ce type qui citent l'arôme")
    share: float | None = Field(None, description="Part des produits de l'arôme ; null si basis = family")
    basis: Literal["products", "family"]


class Scores(BaseModel):
    v1_verdict: Literal["durable", "buzz"] | None = Field(None, description="Règle V1 « gros pic = buzz »")
    v2_durable_probability: float | None = Field(None, ge=0, le=1, description="Modèle V2 ; null hors hausse")
    confidence: Confidence


class Metrics(BaseModel):
    search_growth_13w: float | None = Field(None, description="Google Trends, 13 semaines (ratio)")
    search_growth_52w: float | None = Field(None, description="Vs la même période l'an dernier (ratio)")
    search_volatility_26w: float | None = None
    search_spike_ratio: float | None = None
    wikipedia_growth_12m_relative_pts: float | None = Field(None, description="Points au-dessus de la médiane")
    openfoodfacts_products_count: int | None = None
    openfoodfacts_brands: int | None = None
    openfoodfacts_countries: int | None = None
    press_mentions_30d: int | None = None
    social_mentions_30d: int | None = None
    youtube_views_30d: int | None = None
    sponsored_share_30d: float | None = None
    efsa_regulatory_status: str | None = None


class Evidence(BaseModel):
    source: str
    date: str | None = None
    title: str | None = None
    url: str | None = None


class Flavor(BaseModel):
    id: int = Field(..., examples=[57])
    slug: str = Field(..., examples=["matcha"], description="Lisible, jamais utilisé comme identifiant")
    name_fr: str
    name_en: str
    family: str
    main_product_type: str
    product_types: list[ProductType]
    status: Status
    status_label: str
    scores: Scores
    metrics: Metrics
    evidence: list[Evidence]
    watch_points: list[str]


class WeekPoint(BaseModel):
    week: str
    value: float | None = None


class FlavorDetail(Flavor):
    weekly_search_index: list[WeekPoint] = Field(..., description="Google Trends monde, 104 semaines (0-100)")


class FlavorList(BaseModel):
    count: int
    generated_at: str
    flavors: list[Flavor]


class ProductTypeCount(BaseModel):
    code: str
    label: str
    flavors_main: int
    flavors_any: int


class ConfusionMatrix(BaseModel):
    durable_predicted_durable: int
    durable_predicted_buzz: int
    buzz_predicted_durable: int
    buzz_predicted_buzz: int


class BaselineScore(BaseModel):
    description: str | None = None
    accuracy: float | None = None
    balanced_accuracy: float | None = None
    buzz_recall: float | None = None


class ModelMetrics(BaseModel):
    model_version: str
    model_description: str | None = None
    validation: str
    label_rule: str | None = None
    interpretation: str | None = None
    n_cases: int
    n_flavors: int
    n_durable: int
    n_buzz: int
    accuracy: float
    balanced_accuracy: float
    buzz_recall: float
    buzz_precision: float
    durable_f1: float | None = None
    roc_auc: float | None = None
    confusion_matrix: ConfusionMatrix
    baselines: dict[Literal["v1_spike_rule", "always_durable"], BaselineScore]
    features: list[str]
    coefficients: dict[str, float]


class SimulationRequest(BaseModel):
    """Variables d'un arôme EN HAUSSE : les quatre seules utilisées par le modèle V2."""
    growth_13w: float = Field(0.45, description="Croissance sur 13 semaines (ratio)")
    volatility_26w: float | None = Field(0.25, description="Écart-type / moyenne sur 26 semaines")
    spike_ratio: float | None = Field(1.4, description="Pic des 13 dernières semaines / moyenne sur 26")
    acceleration: float | None = Field(1.1, description="Moyenne 4 semaines / moyenne 13 semaines")


class SimulationResponse(BaseModel):
    durable_probability: float = Field(..., ge=0, le=1)
    verdict: Verdict
    note: str


# ---------------------------------------------------------------- IA
class AiHealth(BaseModel):
    reachable: bool
    host: str
    model: str
    model_installed: bool
    installed_models: list[str] | None = None
    error: str | None = None


class AiWarmup(BaseModel):
    warmed: bool = Field(..., description="false : Ollama injoignable ou modèle absent")


class Indicators(BaseModel):
    flavor_id: int
    flavor_name: str
    momentum: Momentum
    momentum_reason: str
    growth_13w: float | None = Field(None, description="Recherches Google sur 13 semaines (ratio)")
    buzz_score: int | None = Field(None, ge=0, le=100, description="Rang relatif de l'attention médiatique")
    trend_score: int | None = Field(None, ge=0, le=100, description="Rang relatif de la dynamique de recherche")
    v2_durable_probability: float | None = Field(None, ge=0, le=1)
    confidence: Confidence


class IndicatorDefinition(BaseModel):
    type: str
    definition: str


class Insight(Indicators):
    summary: str
    evolution_explanation: str
    key_drivers: list[str]
    business_opportunity: str
    recommendation: str
    data_limitations: list[str]
    indicator_definitions: dict[str, IndicatorDefinition]
    focus: Literal["complete", "trend", "buzz", "emerging", "business"]
    generated_by: Literal["llm", "fallback"]
    model: str | None = None
    llm_error: str | None = None
    llm_seconds: float | None = None
    llm_attempts: int
    warnings: list[str]
    data_generated_at: str
    cached: bool


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=300, examples=["Quels arômes lancer en boisson en Europe ?"])
    use_llm: bool = Field(True, description="false : réponse calculée seulement (immédiate)")


class FlavorRef(BaseModel):
    flavor_id: int
    flavor_slug: str
    flavor_name: str


class AskInterpretation(BaseModel):
    flavors: list[FlavorRef]
    geos: list[GeoCode]
    region: RegionCode | None = None
    segment: SegmentCode | None = None
    intent: Literal["opportunity", "risk"]


class AskFact(BaseModel):
    id: int = Field(..., description="Numéro du fait, cité [F1]… dans `answer`")
    text: str
    flavor_id: int | None = None
    flavor_slug: str | None = None
    geo: str | None = None


class AskResponse(BaseModel):
    question: str
    interpretation: AskInterpretation
    answer: str
    sources: list[int]
    facts: list[AskFact]
    generated_by: Literal["llm", "computed"]
    model: str | None = None
    attempts: int
    problem: str | None = None
    seconds: float


# ---------------------------------------------------------------- prévisions
class Range80(BaseModel):
    low: float | None = None
    high: float | None = None


class HorizonForecast(BaseModel):
    horizon_months: HorizonMonths
    change: float | None = Field(None, description="Vs les mêmes mois un an avant (ratio)")
    range_80: Range80
    direction: Direction | None = Field(None, description="null : non tranchée")
    confidence: Confidence
    measured_accuracy: float | None = Field(None, description="Directions justes 2019-2025 à ce niveau")
    direction_accuracy_all: float | None = None
    range_80_coverage: float | None = None


class Durability(BaseModel):
    rise_since_month: str
    months_after_alert: Literal[0, 3, 6]
    verdict: Verdict
    durable_probability: float | None = None
    measured_accuracy: float | None = None


class RadarItem(BaseModel):
    flavor_id: int
    flavor_name: str
    leader_geo: str
    takeoff_month: str
    follower_geo: str
    typical_lead_months: int
    followed_12m_rate: float | None = None
    base_rate: float | None = None
    lift: float | None = None


class Curve(BaseModel):
    index_base: str
    history_start_month: str
    history: list[float]
    forecast_start_month: str
    forecast: list[float]
    low: list[float]
    high: list[float]


class Action(BaseModel):
    level: Level
    label: str
    reason: str
    measured_accuracy: float | None = None
    accuracy_horizon_months: int | None = None
    evidence_note: str | None = None
    score: float | None = None


class ProductLaunches(BaseModel):
    new_products_12m: int
    share_12m: float
    share_prev_12m: float | None = None
    period: str | None = None
    source: str | None = None
    usage: str | None = None


class SegmentShare(BaseModel):
    code: SegmentCode
    label: str
    share: float | None = None


class Segment(BaseModel):
    main: SegmentCode
    label: str
    all: list[SegmentShare]


class ForecastCard(BaseModel):
    flavor_id: int
    flavor_name: str
    geo: GeoCode
    geo_label: str
    data_until_month: str
    baseline: str
    method: str | None = None
    horizons: list[HorizonForecast]
    curve: Curve | None = None
    current_rise_durability: Durability | None = None
    diffusion_radar: list[RadarItem]
    action: Action
    product_launches: ProductLaunches | None = None
    segment: Segment | None = None
    region: RegionCode | None = None


class ForecastItem(BaseModel):
    flavor_id: int
    flavor_name: str
    geo: GeoCode
    horizon_months: HorizonMonths
    change: float | None = None
    range_80: Range80
    direction: Direction | None = None
    confidence: Confidence
    measured_accuracy: float | None = None


class ScenarioFigures(BaseModel):
    high: float | None = None
    central: float | None = None
    low: float | None = None


class ScenarioTexts(BaseModel):
    high: str
    central: str
    low: str
    watch: str


class ScenarioCard(BaseModel):
    geo: GeoCode
    flavor_id: int
    flavor_name: str
    horizon_months: Literal[12]
    baseline: str
    figures: ScenarioFigures
    texts: ScenarioTexts
    signals: list[str] = []
    facts: str | None = Field(None, description="Faits chiffrés donnés à l'IA (seule source du texte)")
    generated_by: Literal["llm", "fallback"]
    model: str | None = None
    llm_error: str | None = None
    beyond_12_months: str
    up_to_date: bool | None = None


class DurabilityItem(Durability):
    flavor_id: int
    flavor_name: str


class Signals(BaseModel):
    geo: GeoCode
    geo_label: str
    data_until_month: str
    sure_rises_3m: list[ForecastItem]
    sure_declines_3m: list[ForecastItem]
    durable_rises: list[DurabilityItem]
    likely_buzz: list[DurabilityItem]


class CountryForecast(BaseModel):
    geo: GeoCode
    geo_label: str
    flavor_name: str
    horizons: list[HorizonForecast]
    current_rise_durability: Durability | None = None
    action: Action


class PriorityItem(Action):
    flavor_id: int
    flavor_name: str
    change_3m: float | None = None
    product_launches: ProductLaunches | None = None
    segment: Segment | None = None


class PriorityLevel(BaseModel):
    level: Level
    label: str
    definition: str
    count: int
    flavors: list[PriorityItem]


class Priorities(BaseModel):
    geo: GeoCode
    geo_label: str
    data_until_month: str
    segment: SegmentCode | None = None
    segment_label: str | None = None
    rule: str
    levels: list[PriorityLevel] = Field(..., description="Dans l'ordre : act, watch, caution, decline, neutral")
    evidence: dict[str, Any] = Field({}, description="Tests de recherche qui justifient les règles (forme libre)")


class RegionCountry(BaseModel):
    geo: GeoCode
    geo_label: str
    reason: str
    measured_accuracy: float | None = None


class RegionFlavor(BaseModel):
    flavor_id: int
    flavor_name: str
    segment: Segment | None = None
    tracked_geos: list[GeoCode]
    act: list[RegionCountry]
    watch: list[RegionCountry]
    caution: list[RegionCountry]
    decline: list[RegionCountry]


class RegionPriorities(BaseModel):
    region: RegionCode
    region_label: str
    geos: list[GeoCode]
    segment: SegmentCode | None = None
    rule: str
    flavors: list[RegionFlavor]


class HorizonReliability(BaseModel):
    horizon_months: HorizonMonths
    gain_vs_last_year: float | None = Field(None, description="Erreur en moins que « comme l'an dernier »")
    direction_accuracy: float | None = None
    range_80_coverage: float | None = None


class ConfidenceReliability(BaseModel):
    horizon_months: HorizonMonths
    confidence: Confidence
    margin: float | None = None
    accuracy: float | None = None


class ForecastReliability(BaseModel):
    method: str | None = None
    horizons: list[HorizonReliability]
    confidence_levels: list[ConfidenceReliability]


class VerdictReliability(BaseModel):
    coverage: float | None = None
    cases: int | None = None
    accuracy: float | None = None
    accuracy_ci95: list[float] | None = None


class DurabilityReliability(BaseModel):
    months_after_alert: Literal[0, 3, 6]
    auc: float | None = None
    durable: VerdictReliability | None = None
    buzz: VerdictReliability | None = None
    base_durable_rate: float | None = None


class DiffusionReliability(BaseModel):
    lead_months_by_geo: dict[str, int] = {}
    followed_12m_rate: float | None = None
    base_rate: float | None = None


class Reliability(BaseModel):
    rule: str
    forecast: ForecastReliability
    durability: list[DurabilityReliability]
    diffusion: DiffusionReliability
    # shortcut: résultats de recherche détaillés, en forme libre ; à typer si un écran les affiche
    action_level_evidence: dict[str, Any] = {}
    post_test_verification: dict[str, Any] | None = None
