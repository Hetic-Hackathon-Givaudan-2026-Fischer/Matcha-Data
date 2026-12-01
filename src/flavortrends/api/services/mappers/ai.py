"""Indicateurs, explications et réponses de l'assistant (format interne) → contrat v2."""
from __future__ import annotations

from ...core.vocab import ASK_GENERATED_BY, CONFIDENCE, INTENT, ratio
from ..ports import D, FlavorIds
from .flavors import probability

DEFINITION_KEYS = {"trend_status": "momentum", "growth_rate": "growth_13w", "buzz_score": "buzz_score",
                   "trend_score": "trend_score", "perennity_score_v2": "v2_durable_probability",
                   "confidence_level": "confidence"}
# Unités du contrat (ratio, 0-1) : les définitions internes parlent de % et de 0-100
DEFINITION_TEXT = {
    "growth_13w": "Évolution des recherches Google (monde) sur les 13 dernières semaines, en ratio (0.12 = +12 %).",
    "v2_durable_probability": "Probabilité (0-1) que la hausse tienne encore dans 1 an. N'existe que pour un "
                              "arôme en vraie hausse.",
}
INSIGHT_KEPT = ("evolution_explanation", "key_drivers", "business_opportunity", "recommendation",
                "data_limitations", "focus", "generated_by", "model", "llm_error", "llm_seconds", "llm_attempts",
                "warnings", "data_generated_at", "cached")


def _definitions(defs: D) -> D:
    out = {DEFINITION_KEYS.get(k, k): dict(v) for k, v in defs.items()}
    for key, text in DEFINITION_TEXT.items():
        if key in out:
            out[key]["definition"] = text
    return out


class AiMapper:
    def __init__(self, ids: FlavorIds, names: dict[str, str]) -> None:
        self._ids, self._names = ids, names            # names : slug → nom français

    def indicators(self, slug: str, ind: D) -> D:
        return {"flavor_id": self._ids.id_of(slug), "flavor_name": self._names.get(slug, slug),
                "momentum": ind["trend_status"], "momentum_reason": ind["trend_status_reason"],
                "growth_13w": ratio(ind.get("growth_rate")), "buzz_score": ind.get("buzz_score"),
                "trend_score": ind.get("trend_score"),
                "v2_durable_probability": probability(ind.get("perennity_score_v2")),
                "confidence": CONFIDENCE[ind["confidence_level"]]}

    def insight(self, r: D) -> D:
        return {**self.indicators(r["trend_id"], r), **{k: r.get(k) for k in INSIGHT_KEPT},
                "summary": r["trend_summary"], "indicator_definitions": _definitions(r["indicator_definitions"])}

    def _ref(self, slug: str) -> D:
        return {"flavor_id": self._ids.id_of(slug), "flavor_slug": slug, "flavor_name": self._names.get(slug, slug)}

    def _fact(self, f: D) -> D:
        slug = f.get("flavor_id")
        return {"id": f["id"], "text": f["texte"], "flavor_id": self._ids.id_or_none(slug), "flavor_slug": slug,
                "geo": f.get("geo")}

    def _interpretation(self, it: D) -> D:
        return {"flavors": [self._ref(s) for s in it.get("aromes") or []], "geos": it.get("pays") or [],
                "region": it.get("region"), "segment": it.get("segment"), "intent": INTENT[it["intention"]],
                "horizon": it.get("horizon")}

    def answer(self, r: D) -> D:
        return {"question": r["question"], "answer": r["reponse"] or "", "sources": r.get("sources") or [],
                "interpretation": self._interpretation(r["interpretation"]),
                "facts": [self._fact(f) for f in r.get("faits") or []],
                "generated_by": ASK_GENERATED_BY[r["generated_by"]], "model": r.get("model"),
                "attempts": r.get("essais", 0), "problem": r.get("probleme"), "seconds": r.get("secondes", 0.0)}
