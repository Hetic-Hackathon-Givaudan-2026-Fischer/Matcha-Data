"""Prévisions : résultats pré-calculés, traduits au contrat v2. Aucun calcul lourd, aucun LLM."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..core.errors import NoForecastError, no_forecast
from ..core.vocab import FORECAST_CONFIDENCE, horizon_label
from .mappers.forecasts import ForecastMapper, country, reliability
from .ports import D, FlavorIds, ForecastResults


def _or_no_forecast(call: Callable[[], Any], what: str) -> Any:
    """Pas de prévision → 404 `no_forecast` ; un identifiant inconnu a déjà levé `flavor_not_found`."""
    try:
        return call()
    except NoForecastError as exc:
        raise no_forecast(what) from exc


class ForecastService:
    def __init__(self, results: ForecastResults, ids: FlavorIds) -> None:
        self._results, self._ids, self._map = results, ids, ForecastMapper(ids)

    def _slug(self, flavor_id: int) -> str:
        return self._ids.slug_of(flavor_id)

    def forecast(self, flavor_id: int, geo: str) -> D:
        slug = self._slug(flavor_id)
        card = _or_no_forecast(lambda: self._results.card(geo, slug), f"l'arôme {flavor_id} / {geo}")
        return self._map.card(card)

    def ranking(self, geo: str, horizon_months: int, confidence: str | None) -> list[D]:
        if geo not in self._results.geos():          # même règle que /priorities et /signals : pays sans données → 404
            raise no_forecast(geo)
        internal = FORECAST_CONFIDENCE[confidence] if confidence else None
        return [self._map.item(x) for x in self._results.ranking(geo, horizon_label(horizon_months), internal)]

    def scenarios(self, flavor_id: int, geo: str) -> D:
        slug = self._slug(flavor_id)
        raw = _or_no_forecast(lambda: self._results.scenarios(geo, slug), f"l'arôme {flavor_id} / {geo}")
        return self._map.scenarios(raw)

    def radar(self, geo: str | None) -> list[D]:
        return [self._map.radar_item(r) for r in self._results.radar(geo)]

    def priorities(self, geo: str, segment: str | None) -> D:
        return self._map.priorities(_or_no_forecast(lambda: self._results.priorities(geo, segment), geo))

    def region_priorities(self, region: str, segment: str | None) -> D:
        raw = _or_no_forecast(lambda: self._results.region_priorities(region, segment), region)
        return self._map.region_priorities(raw)

    def signals(self, geo: str) -> D:
        return self._map.signals(_or_no_forecast(lambda: self._results.signals(geo), geo))

    def countries(self, flavor_id: int) -> list[D]:
        slug = self._slug(flavor_id)
        return [country(x) for x in _or_no_forecast(lambda: self._results.countries(slug), f"l'arôme {flavor_id}")]

    def reliability(self) -> D:
        return reliability(self._results.reliability())
