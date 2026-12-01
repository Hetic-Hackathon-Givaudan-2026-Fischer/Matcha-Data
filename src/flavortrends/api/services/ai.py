"""IA : état d'Ollama, indicateurs métier, explications et assistant (le LLM ne fournit que du texte)."""
from __future__ import annotations

from .flavors import FlavorService
from .mappers.ai import AiMapper
from .ports import Analyst, D, FlavorIds, PublishedData


class AiService:
    def __init__(self, data: PublishedData, ids: FlavorIds, analyst: Analyst, flavors: FlavorService) -> None:
        self._data, self._ids, self._analyst, self._flavors = data, ids, analyst, flavors

    def _mapper(self) -> AiMapper:
        names = {t["trend_id"]: t["aroma_name"] for t in self._data.trends()["trends"]}
        return AiMapper(self._ids, names)

    def health(self) -> D:
        return self._analyst.status()

    def warmup(self) -> D:
        status = self._analyst.status()
        ready = bool(status["reachable"] and status["model_installed"])
        if ready:
            self._analyst.warm()
        return {"warmed": ready}

    def indicators(self) -> list[D]:
        trends, mapper = self._data.trends()["trends"], self._mapper()
        return [mapper.indicators(t["trend_id"], self._analyst.indicators(t, trends)) for t in trends]

    def insight(self, flavor_id: int, focus: str, use_llm: bool) -> D:
        trend, data = self._flavors.trend(flavor_id), self._data.trends()
        raw = self._analyst.insight(trend, data["trends"], data["generated_at"], focus, use_llm)
        return self._mapper().insight(raw)

    def ask(self, question: str, use_llm: bool) -> D:
        return self._mapper().answer(self._analyst.ask(question, use_llm))
