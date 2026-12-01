"""Fiches internes (trends_scored.json) → contrat v2 : arômes et métriques du modèle."""
from __future__ import annotations

from ...core.vocab import BASIS, CONFIDENCE, STATUS, VERDICT, ratio
from ..ports import D, FlavorIds

METRICS_KEPT = ("search_volatility_26w", "search_spike_ratio", "wikipedia_growth_12m_relative_pts",
                "openfoodfacts_products_count", "openfoodfacts_brands", "openfoodfacts_countries",
                "press_mentions_30d", "social_mentions_30d", "youtube_views_30d", "sponsored_share_30d",
                "efsa_regulatory_status")
MODEL_KEPT = ("model_version", "model_description", "validation", "label_rule", "n_cases", "n_flavors", "n_buzz",
              "accuracy", "balanced_accuracy", "roc_auc", "features", "coefficients")
# Références comparées au modèle : clé interne → (clé du contrat, clé de description)
BASELINES = {"v1_regle_gros_pic": ("v1_spike_rule", "v1_description"),
             "reference_toujours_perenne": ("always_durable", None)}


def probability(score: int | None) -> float | None:
    """Score interne 0-100 → probabilité 0-1."""
    return None if score is None else score / 100


def _metrics(m: D) -> D:
    return {**{k: m.get(k) for k in METRICS_KEPT}, "search_growth_13w": ratio(m.get("search_growth_13w_pct")),
            "search_growth_52w": ratio(m.get("search_growth_52w_pct"))}


def _product_type(p: D) -> D:
    return {"code": p["id"], "label": p["label"], "products": p["products"], "share": p.get("share"),
            "basis": BASIS[p["basis"]]}


def _scores(s: D) -> D:
    return {"v1_verdict": VERDICT.get(s.get("v1_rule_verdict")), "confidence": CONFIDENCE[s["confidence_level"]],
            "v2_durable_probability": probability(s.get("v2_perennity_score"))}


def _confusion(c: D) -> D:
    return {"durable_predicted_durable": c["vrai_perenne_predit_perenne"],
            "durable_predicted_buzz": c["vrai_perenne_predit_buzz"],
            "buzz_predicted_durable": c["vrai_buzz_predit_perenne"], "buzz_predicted_buzz": c["vrai_buzz_predit_buzz"]}


def _baselines(m: D) -> D:
    b = m.get("baselines", {})
    return {new: {"description": m.get(desc) if desc else None, "accuracy": b[old].get("accuracy"),
                  "balanced_accuracy": b[old].get("balanced_accuracy"), "buzz_recall": b[old].get("buzz_detectes")}
            for old, (new, desc) in BASELINES.items() if old in b}


def model_metrics(m: D) -> D:
    return {**{k: m.get(k) for k in MODEL_KEPT}, "interpretation": m.get("lecture"), "n_durable": m["n_perenne"],
            "buzz_recall": m["buzz_detectes"], "buzz_precision": m["precision_buzz"],
            "durable_f1": m.get("f1_perenne"), "confusion_matrix": _confusion(m["confusion_matrix"]),
            "baselines": _baselines(m)}


class FlavorMapper:
    def __init__(self, ids: FlavorIds) -> None:
        self._ids = ids

    def flavor(self, t: D) -> D:
        return {"id": self._ids.id_of(t["trend_id"]), "slug": t["trend_id"], "name_fr": t["aroma_name"],
                "name_en": t["aroma_name_en"], "family": t["family"], "main_product_type": t["main_product_type"],
                "product_types": [_product_type(p) for p in t.get("product_types") or []],
                "status": STATUS[t["status_label"]], "status_label": t["status_label"],
                "scores": _scores(t["scores"]), "metrics": _metrics(t["metrics"]),
                "evidence": t.get("evidence") or [], "watch_points": t.get("watch_points") or []}

    def detail(self, t: D) -> D:
        series = (t.get("series") or {}).get("google_trends_world_weekly") or []
        return {**self.flavor(t), "weekly_search_index": series}
