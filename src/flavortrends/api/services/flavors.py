"""Arômes, types de produits, modèle V2 et simulation."""
from __future__ import annotations

from ...product_types import PRODUCT_TYPES
from ...spike2 import predict_proba
from ..core.errors import ApiError, data_missing, flavor_not_found
from ..core.vocab import STATUS
from .mappers.flavors import FlavorMapper, model_metrics
from .ports import D, FlavorIds, PublishedData

STATUS_LABEL = {code: label for label, code in STATUS.items()}
SIMULATION_NOTE = "Estimation statistique (modèle V2) ; la simulation MiroFish n'est pas exécutée par cette route."


def verdict(probability: float) -> str:
    return "durable" if probability >= 0.6 else "buzz" if probability <= 0.4 else "uncertain"


def _has_type(trend: D, code: str) -> bool:
    return any(p["id"] == code for p in trend.get("product_types") or [])


class FlavorService:
    def __init__(self, data: PublishedData, ids: FlavorIds) -> None:
        self._data, self._ids, self._map = data, ids, FlavorMapper(ids)

    def trend(self, flavor_id: int) -> D:
        """La fiche interne ; flavor_not_found si l'identifiant n'existe pas."""
        slug = self._ids.slug_of(flavor_id)
        found = next((t for t in self._data.trends()["trends"] if t["trend_id"] == slug), None)
        if found is None:
            raise flavor_not_found(flavor_id)
        return found

    def list(self, product_type: str | None, status: str | None) -> D:
        """Filtres en égalité stricte sur des codes (plus de recherche de sous-chaîne)."""
        data = self._data.trends()
        items = [t for t in data["trends"] if not product_type or _has_type(t, product_type)]
        items = [t for t in items if not status or t["status_label"] == STATUS_LABEL[status]]
        return {"count": len(items), "generated_at": data["generated_at"],
                "flavors": [self._map.flavor(t) for t in items]}

    def get(self, flavor_id: int) -> D:
        return self._map.detail(self.trend(flavor_id))

    def packet(self, flavor_id: int) -> str:
        text = self._data.packet(self._ids.slug_of(flavor_id))      # l'arôme d'abord, le fichier ensuite
        if text is None:
            raise ApiError(404, "flavor_not_found", f"Fiche MiroFish absente pour l'arôme {flavor_id}")
        return text

    def product_types(self) -> list[D]:
        trends = self._data.trends()["trends"]
        return [{"code": code, "label": label, "flavors_main": sum(t.get("main_product_type") == code for t in trends),
                 "flavors_any": sum(_has_type(t, code) for t in trends)} for code, label, _, _ in PRODUCT_TYPES]

    def model_metrics(self) -> D:
        return model_metrics(self._data.trends()["model"])

    def simulate(self, growth_13w: float, volatility_26w: float | None, spike_ratio: float | None,
                 acceleration: float | None) -> D:
        model = self._data.model_v2()
        if model is None:
            raise data_missing("Modèle V2 absent : lancez flavortrends spike2-build")
        prob = predict_proba(model, {"croissance_13s": growth_13w, "volatilite_26s": volatility_26w,
                                     "pic_ratio": spike_ratio, "acceleration": acceleration})
        return {"durable_probability": round(prob, 3), "verdict": verdict(prob), "note": SIMULATION_NOTE}
