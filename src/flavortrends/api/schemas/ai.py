"""Contrat v2 : IA générative (LLM local) et indicateurs métier."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..core.vocab import Confidence, GeoCode, Momentum, RegionCode, SegmentCode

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
    horizon: Literal["3 mois", "6 mois", "12 mois"] | None = Field(
        None, description="Prévision retenue d'après la date de la question (« début 2027 » -> « 3 mois »)")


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
