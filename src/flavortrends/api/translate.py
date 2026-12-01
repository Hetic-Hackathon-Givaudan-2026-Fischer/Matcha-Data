"""Dictionnaires internes (outlook, analyst, assistant, spike2) → contrat v2. Seul endroit qui connaît les deux."""
from __future__ import annotations

from typing import Any

from . import store
from .vocab import (
    ACCURACY_HORIZON, ASK_GENERATED_BY, BASIS, CONFIDENCE, DIRECTION, HORIZON, INTENT, LEVEL, MONTHS_AFTER_ALERT,
    STATUS, VERDICT, geo_label, ratio,
)

D = dict[str, Any]


# ---------------------------------------------------------------- arômes
def _metrics(m: D) -> D:
    return {**{k: m.get(k) for k in (
        "search_volatility_26w", "search_spike_ratio", "wikipedia_growth_12m_relative_pts",
        "openfoodfacts_products_count", "openfoodfacts_brands", "openfoodfacts_countries", "press_mentions_30d",
        "social_mentions_30d", "youtube_views_30d", "sponsored_share_30d", "efsa_regulatory_status")},
        "search_growth_13w": ratio(m.get("search_growth_13w_pct")),
        "search_growth_52w": ratio(m.get("search_growth_52w_pct"))}


def _product_type(p: D) -> D:
    return {"code": p["id"], "label": p["label"], "products": p["products"], "share": p.get("share"),
            "basis": BASIS[p["basis"]]}


def _scores(s: D) -> D:
    v2 = s.get("v2_perennity_score")
    return {"v1_verdict": VERDICT.get(s.get("v1_rule_verdict")), "confidence": CONFIDENCE[s["confidence_level"]],
            "v2_durable_probability": None if v2 is None else v2 / 100}


def flavor(t: D) -> D:
    return {"id": store.id_of(t["trend_id"]), "slug": t["trend_id"], "name_fr": t["aroma_name"],
            "name_en": t["aroma_name_en"], "family": t["family"], "main_product_type": t["main_product_type"],
            "product_types": [_product_type(p) for p in t.get("product_types") or []],
            "status": STATUS[t["status_label"]], "status_label": t["status_label"], "scores": _scores(t["scores"]),
            "metrics": _metrics(t["metrics"]), "evidence": t.get("evidence") or [],
            "watch_points": t.get("watch_points") or []}


def flavor_detail(t: D) -> D:
    return {**flavor(t), "weekly_search_index": (t.get("series") or {}).get("google_trends_world_weekly") or []}


def model_metrics(m: D) -> D:
    c, b = m["confusion_matrix"], m.get("baselines", {})
    baseline = {"v1_regle_gros_pic": ("v1_spike_rule", m.get("v1_description")),
                "reference_toujours_perenne": ("always_durable", None)}
    return {
        **{k: m.get(k) for k in ("model_version", "model_description", "validation", "label_rule", "n_cases",
                                 "n_flavors", "n_buzz", "accuracy", "balanced_accuracy", "roc_auc", "features",
                                 "coefficients")},
        "interpretation": m.get("lecture"), "n_durable": m["n_perenne"], "buzz_recall": m["buzz_detectes"],
        "buzz_precision": m["precision_buzz"], "durable_f1": m.get("f1_perenne"),
        "confusion_matrix": {"durable_predicted_durable": c["vrai_perenne_predit_perenne"],
                             "durable_predicted_buzz": c["vrai_perenne_predit_buzz"],
                             "buzz_predicted_durable": c["vrai_buzz_predit_perenne"],
                             "buzz_predicted_buzz": c["vrai_buzz_predit_buzz"]},
        "baselines": {new: {"description": desc, "accuracy": b[old].get("accuracy"),
                            "balanced_accuracy": b[old].get("balanced_accuracy"),
                            "buzz_recall": b[old].get("buzz_detectes")}
                      for old, (new, desc) in baseline.items() if old in b}}


# ---------------------------------------------------------------- IA
DEFINITION_KEYS = {"trend_status": "momentum", "growth_rate": "growth_13w", "buzz_score": "buzz_score",
                   "trend_score": "trend_score", "perennity_score_v2": "v2_durable_probability",
                   "confidence_level": "confidence"}
# Unités du contrat v2 (ratio, 0-1) : les définitions internes parlent de % et de 0-100
DEFINITION_TEXT = {
    "growth_13w": "Évolution des recherches Google (monde) sur les 13 dernières semaines, en ratio (0.12 = +12 %).",
    "v2_durable_probability": "Probabilité (0-1) que la hausse tienne encore dans 1 an. N'existe que pour un "
                              "arôme en vraie hausse.",
}


def indicators(slug: str, name: str, ind: D) -> D:
    v2 = ind.get("perennity_score_v2")
    return {"flavor_id": store.id_of(slug), "flavor_name": name, "momentum": ind["trend_status"],
            "momentum_reason": ind["trend_status_reason"], "growth_13w": ratio(ind.get("growth_rate")),
            "buzz_score": ind.get("buzz_score"), "trend_score": ind.get("trend_score"),
            "v2_durable_probability": None if v2 is None else v2 / 100,
            "confidence": CONFIDENCE[ind["confidence_level"]]}


def _definitions(defs: D) -> D:
    out = {DEFINITION_KEYS.get(k, k): dict(v) for k, v in defs.items()}
    for key, text in DEFINITION_TEXT.items():
        if key in out:
            out[key]["definition"] = text
    return out


def insight(r: D) -> D:
    keep = ("evolution_explanation", "key_drivers", "business_opportunity", "recommendation", "data_limitations",
            "focus", "generated_by", "model", "llm_error", "llm_seconds", "llm_attempts", "warnings",
            "data_generated_at", "cached")
    return {**indicators(r["trend_id"], r["aroma_name"], r), **{k: r.get(k) for k in keep},
            "summary": r["trend_summary"], "indicator_definitions": _definitions(r["indicator_definitions"])}


def _ref(slug: str) -> D:
    return {"flavor_id": store.id_of(slug), "flavor_slug": slug, "flavor_name": _name(slug)}


def _name(slug: str) -> str:
    return next((t["aroma_name"] for t in store.trends_data()["trends"] if t["trend_id"] == slug), slug)


def _fact(f: D) -> D:
    slug = f.get("flavor_id")
    return {"id": f["id"], "text": f["texte"], "flavor_id": store.id_or_none(slug), "flavor_slug": slug,
            "geo": f.get("geo")}


def ask(r: D) -> D:
    it = r["interpretation"]
    return {"question": r["question"], "answer": r["reponse"] or "", "sources": r.get("sources") or [],
            "interpretation": {"flavors": [_ref(s) for s in it.get("aromes") or []], "geos": it.get("pays") or [],
                               "region": it.get("region"), "segment": it.get("segment"),
                               "intent": INTENT[it["intention"]]},
            "facts": [_fact(f) for f in r.get("faits") or []], "generated_by": ASK_GENERATED_BY[r["generated_by"]],
            "model": r.get("model"), "attempts": r.get("essais", 0), "problem": r.get("probleme"),
            "seconds": r.get("secondes", 0.0)}


# ---------------------------------------------------------------- prévisions
def horizon(h: D) -> D:
    return {"horizon_months": HORIZON[h["horizon"]], "change": h["evolution"],
            "range_80": {"low": h["fourchette_80"]["bas"], "high": h["fourchette_80"]["haut"]},
            "direction": DIRECTION.get(h["direction"]), "confidence": CONFIDENCE[h["confiance"]],
            "measured_accuracy": h.get("justesse_mesuree"), "direction_accuracy_all": h.get("sens_juste_tous_cas"),
            "range_80_coverage": h.get("couverture_fourchette_mesuree")}


def forecast_item(x: D) -> D:
    return {"flavor_id": store.id_of(x["flavor_id"]), "flavor_name": x["aroma_name"], "geo": x["geo"], **horizon(x)}


def durability(d: D | None) -> D | None:
    if d is None:
        return None
    return {"rise_since_month": d["hausse_depuis"], "months_after_alert": MONTHS_AFTER_ALERT[d["avis"]],
            "verdict": VERDICT[d["verdict"]], "durable_probability": d.get("probabilite_durable"),
            "measured_accuracy": d.get("justesse_mesuree")}


def radar_item(r: D) -> D:
    return {"flavor_id": store.id_of(r["flavor_id"]), "flavor_name": r["aroma_name"],
            "leader_geo": r["decollage_pays"], "takeoff_month": r["decollage_mois"],
            "follower_geo": r["a_surveiller_pays"], "typical_lead_months": r["avance_typique_mois"],
            "followed_12m_rate": r.get("suivi_12_mois_mesure"), "base_rate": r.get("taux_de_base"),
            "lift": r.get("gain")}


def _curve(c: D | None) -> D | None:
    if c is None:
        return None
    return {"index_base": c["base_100"], "history_start_month": c["debut_historique"], "history": c["historique"],
            "forecast_start_month": c["debut_prevision"], "forecast": c["prevision"], "low": c["bas"],
            "high": c["haut"]}


def action(a: D) -> D:
    return {"level": LEVEL[a["niveau"]], "label": a["libelle"], "reason": a["raison"],
            "measured_accuracy": a.get("fiabilite_mesuree"),
            "accuracy_horizon_months": ACCURACY_HORIZON.get(a.get("horizon_fiabilite")),
            "evidence_note": a.get("preuve"), "score": a.get("score")}


def _launches(p: D | None) -> D | None:
    if p is None:
        return None
    return {"new_products_12m": p["nouveaux_produits_12_mois"], "share_12m": p["part_12_mois"],
            "share_prev_12m": p.get("part_12_mois_avant"), "period": p.get("periode"), "source": p.get("source"),
            "usage": p.get("usage")}


def _segment(s: D | None) -> D | None:
    if s is None:
        return None
    return {"main": s["principal"], "label": s["libelle"],
            "all": [{"code": x["id"], "label": x["libelle"], "share": x.get("part")} for x in s["tous"]]}


def card(c: D) -> D:
    return {"flavor_id": store.id_of(c["flavor_id"]), "flavor_name": c["aroma_name"], "geo": c["geo"],
            "geo_label": geo_label(c["geo"]), "data_until_month": c["donnees_jusqu_a"], "baseline": c["reference"],
            "method": c.get("methode"), "horizons": [horizon(h) for h in c["horizons"]],
            "curve": _curve(c.get("courbe")), "current_rise_durability": durability(c["durabilite_hausse_en_cours"]),
            "diffusion_radar": [radar_item(r) for r in c["radar_diffusion"]], "action": action(c["niveau_action"]),
            "product_launches": _launches(c.get("produits_lances")), "segment": _segment(c.get("segment")),
            "region": c.get("region")}


def _priority_item(x: D) -> D:
    return {"flavor_id": store.id_of(x["flavor_id"]), "flavor_name": x["aroma_name"], **action(x),
            "change_3m": x.get("evolution_3_mois"), "product_launches": _launches(x.get("produits_lances")),
            "segment": _segment(x.get("segment"))}


def priorities(p: D) -> D:
    return {"geo": p["geo"], "geo_label": geo_label(p["geo"]), "data_until_month": p["donnees_jusqu_a"],
            "segment": p["segment"], "segment_label": p["segment_libelle"], "rule": p["regle"],
            "evidence": p.get("preuves") or {},
            "levels": [{"level": LEVEL[lv["niveau"]], "label": lv["libelle"], "definition": lv["definition"],
                        "count": lv["nombre"], "flavors": [_priority_item(x) for x in lv["aromes"]]}
                       for lv in p["niveaux"]]}


def _region_country(x: D) -> D:
    return {"geo": x["geo"], "geo_label": geo_label(x["geo"]), "reason": x["raison"],
            "measured_accuracy": x.get("fiabilite_mesuree")}


def region_priorities(r: D) -> D:
    def flavor_row(x: D) -> D:
        return {"flavor_id": store.id_of(x["flavor_id"]), "flavor_name": x["aroma_name"],
                "segment": _segment(x.get("segment")), "tracked_geos": x["pays_suivis"],
                **{LEVEL[k]: [_region_country(c) for c in x[k]] for k in ("agir", "surveiller", "prudence", "recul")}}
    return {"region": r["region"], "region_label": r["region_libelle"], "geos": r["pays"], "segment": r["segment"],
            "rule": r["regle"], "flavors": [flavor_row(x) for x in r["aromes"]]}


def _durability_item(x: D) -> D:
    return {"flavor_id": store.id_of(x["flavor_id"]), "flavor_name": x["aroma_name"], **durability(x)}


def signals(s: D) -> D:
    return {"geo": s["geo"], "geo_label": geo_label(s["geo"]), "data_until_month": s["donnees_jusqu_a"],
            "sure_rises_3m": [forecast_item(x) for x in s["hausses_sures_3_mois"]],
            "sure_declines_3m": [forecast_item(x) for x in s["baisses_sures_3_mois"]],
            "durable_rises": [_durability_item(x) for x in s["hausses_durables"]],
            "likely_buzz": [_durability_item(x) for x in s["buzz_probables"]]}


def country(x: D) -> D:
    return {"geo": x["geo"], "geo_label": geo_label(x["geo"]), "flavor_name": x["aroma_name"],
            "horizons": [horizon(h) for h in x["horizons"]],
            "current_rise_durability": durability(x["durabilite_hausse_en_cours"]), "action": action(x["niveau_action"])}


def scenarios(s: D) -> D:
    figures, texts = s["chiffres"], s["textes"]
    return {"geo": s["geo"], "flavor_id": store.id_of(s["flavor_id"]), "flavor_name": s["aroma_name"],
            "horizon_months": HORIZON[s["horizon"]], "baseline": s["reference"],
            "figures": {"high": figures.get("haut"), "central": figures.get("central"), "low": figures.get("bas")},
            "texts": {"high": texts["haut"], "central": texts["central"], "low": texts["bas"],
                      "watch": texts["a_surveiller"]},
            "signals": s.get("signaux") or [], "facts": s.get("facts"), "generated_by": s["generated_by"],
            "model": s.get("model"), "llm_error": s.get("llm_error"), "beyond_12_months": s["au_dela_12_mois"],
            "up_to_date": s.get("a_jour")}


def _verdict_reliability(v: D | None) -> D | None:
    if not v:
        return None
    return {"coverage": v.get("couverture"), "cases": v.get("cas"), "accuracy": v.get("justes"),
            "accuracy_ci95": v.get("justes_ic95")}


def reliability(r: D) -> D:
    fc, dif = r["prevision"], r["diffusion"]
    test = dif.get("test_2019_2025") or {}
    return {
        "rule": r["regle"],
        "forecast": {
            "method": fc.get("methode"),
            "horizons": [{"horizon_months": months, "gain_vs_last_year": (fc.get("gain_vs_comme_l_an_dernier") or {}).get(h),
                          "direction_accuracy": (fc.get("sens_juste_tous_cas") or {}).get(h),
                          "range_80_coverage": (fc.get("couverture_fourchette_80") or {}).get(h)}
                         for h, months in HORIZON.items()],
            "confidence_levels": [{"horizon_months": HORIZON[h], "confidence": CONFIDENCE[lv["niveau"]],
                                   "margin": lv.get("marge"), "accuracy": lv.get("justesse_test_2019_2025")}
                                  for h, levels in (fc.get("confiance_direction") or {}).items() for lv in levels]},
        "durability": [{"months_after_alert": int(months), "auc": x.get("auc"),
                        "durable": _verdict_reliability(x.get("durable")), "buzz": _verdict_reliability(x.get("buzz")),
                        "base_durable_rate": x.get("taux_durables_reference")}
                       for months, x in r["durabilite_v4"].items()],
        "diffusion": {"lead_months_by_geo": dif.get("pays_en_avance_mois") or {},
                      "followed_12m_rate": test.get("suivi_12_mois"), "base_rate": test.get("taux_de_base")},
        "action_level_evidence": r.get("niveaux_action") or {},
        "post_test_verification": r.get("verification_apres_test")}
