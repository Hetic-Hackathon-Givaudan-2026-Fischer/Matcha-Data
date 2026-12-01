"""Contrat v2 : prévisions, durabilité, diffusion, niveaux d'action, fiabilité.

Tout objet qui désigne un arôme porte `flavor_id` (entier) et `flavor_name`. Évolutions en ratio, mois `YYYY-MM`.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..core.vocab import Confidence, Direction, GeoCode, HorizonMonths, Level, RegionCode, SegmentCode, Verdict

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
