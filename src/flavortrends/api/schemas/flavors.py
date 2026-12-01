"""Contrat v2 : système, arômes, modèle V2. Un arôme a un `id` entier ; le `slug` n'est qu'un champ."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..core.vocab import Confidence, Status, Verdict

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
