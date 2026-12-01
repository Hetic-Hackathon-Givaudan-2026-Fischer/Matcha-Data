"""Analyst sur Ollama (LLM local) : modules `analyst` (indicateurs, explications) et `assistant` (questions)."""
from __future__ import annotations

from ... import analyst, assistant, outlook
from .outlook_results import call_outlook


class LocalAnalyst:
    def status(self) -> dict:
        return analyst.ollama_status()

    def warm(self) -> None:
        analyst.warm()

    def indicators(self, trend: dict, population: list[dict]) -> dict:
        return analyst.compute_indicators(trend, population)

    def insight(self, trend: dict, population: list[dict], generated_at: str, focus: str, use_llm: bool) -> dict:
        return analyst.insight(trend, population, generated_at, focus=focus, use_llm=use_llm)

    def ask(self, question: str, use_llm: bool) -> dict:
        return call_outlook(lambda: assistant.ask(question, outlook.bundle(), use_llm=use_llm, cache=True))
