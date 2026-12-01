"""ForecastResults sur le moteur `outlook` (résultats pré-calculés, pandas) ; ses erreurs → erreurs de l'API."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ... import outlook
from ..core.errors import NoForecastError, data_missing


def call_outlook(fn: Callable[..., Any], *args: Any) -> Any:
    """Résultats absents → 503 data_missing ; pas de prévision → NoForecastError. Toute autre KeyError reste un bug."""
    try:
        return fn(*args)
    except outlook.Missing as exc:
        raise data_missing(f"Résultats absents ({exc}) : lancez flavortrends forecast / v4 / diffusion") from exc
    except outlook.NoForecast as exc:
        raise NoForecastError(str(exc)) from exc


class OutlookResults:
    # Les fonctions d'outlook sont lues à chaque appel (outlook.xxx) : les tests peuvent les remplacer
    def geos(self) -> set[str]:
        return call_outlook(lambda: set(outlook.bundle()["fc"]["geo"]))

    def card(self, geo: str, slug: str) -> dict:
        return call_outlook(outlook.forecast_card, geo, slug)

    def ranking(self, geo: str, horizon: str, confidence: str | None) -> list[dict]:
        return call_outlook(outlook.forecast_list, geo, horizon, confidence)

    def scenarios(self, geo: str, slug: str) -> dict:
        return call_outlook(outlook.scenarios_card, geo, slug)

    def radar(self, geo: str | None) -> list[dict]:
        return call_outlook(lambda: outlook.radar_rows(outlook.bundle(), None, geo))

    def priorities(self, geo: str, segment: str | None) -> dict:
        return call_outlook(outlook.priorities, geo, segment)

    def region_priorities(self, region: str, segment: str | None) -> dict:
        return call_outlook(outlook.region_priorities, region, segment)

    def signals(self, geo: str) -> dict:
        return call_outlook(outlook.signals, geo)

    def countries(self, slug: str) -> list[dict]:
        return call_outlook(outlook.countries, slug)

    def reliability(self) -> dict:
        return call_outlook(outlook.reliability_summary)
