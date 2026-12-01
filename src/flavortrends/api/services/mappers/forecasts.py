"""Prévisions (format interne d'outlook) → contrat v2 : clés anglaises, ID entiers, un vocabulaire par concept."""
from __future__ import annotations

from ...core.vocab import ACCURACY_HORIZON, CONFIDENCE, DIRECTION, HORIZON, LEVEL, MONTHS_AFTER_ALERT, VERDICT, geo_label
from ..ports import D, FlavorIds

SIGNAL_LEVELS = ("agir", "surveiller", "prudence", "recul")


def horizon(h: D) -> D:
    return {"horizon_months": HORIZON[h["horizon"]], "change": h["evolution"],
            "range_80": {"low": h["fourchette_80"]["bas"], "high": h["fourchette_80"]["haut"]},
            "direction": DIRECTION.get(h["direction"]), "confidence": CONFIDENCE[h["confiance"]],
            "measured_accuracy": h.get("justesse_mesuree"), "direction_accuracy_all": h.get("sens_juste_tous_cas"),
            "range_80_coverage": h.get("couverture_fourchette_mesuree")}


def durability(d: D | None) -> D | None:
    if d is None:
        return None
    return {"rise_since_month": d["hausse_depuis"], "months_after_alert": MONTHS_AFTER_ALERT[d["avis"]],
            "verdict": VERDICT[d["verdict"]], "durable_probability": d.get("probabilite_durable"),
            "measured_accuracy": d.get("justesse_mesuree")}


def action(a: D) -> D:
    return {"level": LEVEL[a["niveau"]], "label": a["libelle"], "reason": a["raison"],
            "measured_accuracy": a.get("fiabilite_mesuree"),
            "accuracy_horizon_months": ACCURACY_HORIZON.get(a.get("horizon_fiabilite")),
            "evidence_note": a.get("preuve"), "score": a.get("score")}


def _curve(c: D | None) -> D | None:
    if c is None:
        return None
    return {"index_base": c["base_100"], "history_start_month": c["debut_historique"], "history": c["historique"],
            "forecast_start_month": c["debut_prevision"], "forecast": c["prevision"], "low": c["bas"],
            "high": c["haut"]}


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


def _region_country(x: D) -> D:
    return {"geo": x["geo"], "geo_label": geo_label(x["geo"]), "reason": x["raison"],
            "measured_accuracy": x.get("fiabilite_mesuree")}


def _verdict_reliability(v: D | None) -> D | None:
    if not v:
        return None
    return {"coverage": v.get("couverture"), "cases": v.get("cas"), "accuracy": v.get("justes"),
            "accuracy_ci95": v.get("justes_ic95")}


def _forecast_reliability(fc: D) -> D:
    per = {key: fc.get(key) or {} for key in ("gain_vs_comme_l_an_dernier", "sens_juste_tous_cas",
                                              "couverture_fourchette_80")}
    return {"method": fc.get("methode"),
            "horizons": [{"horizon_months": months, "gain_vs_last_year": per["gain_vs_comme_l_an_dernier"].get(h),
                          "direction_accuracy": per["sens_juste_tous_cas"].get(h),
                          "range_80_coverage": per["couverture_fourchette_80"].get(h)}
                         for h, months in HORIZON.items()],
            "confidence_levels": [{"horizon_months": HORIZON[h], "confidence": CONFIDENCE[lv["niveau"]],
                                   "margin": lv.get("marge"), "accuracy": lv.get("justesse_test_2019_2025")}
                                  for h, levels in (fc.get("confiance_direction") or {}).items() for lv in levels]}


def _durability_reliability(months: str, x: D) -> D:
    return {"months_after_alert": int(months), "auc": x.get("auc"), "durable": _verdict_reliability(x.get("durable")),
            "buzz": _verdict_reliability(x.get("buzz")), "base_durable_rate": x.get("taux_durables_reference")}


def reliability(r: D) -> D:
    dif = r["diffusion"]
    test = dif.get("test_2019_2025") or {}
    return {"rule": r["regle"], "forecast": _forecast_reliability(r["prevision"]),
            "durability": [_durability_reliability(m, x) for m, x in r["durabilite_v4"].items()],
            "diffusion": {"lead_months_by_geo": dif.get("pays_en_avance_mois") or {},
                          "followed_12m_rate": test.get("suivi_12_mois"), "base_rate": test.get("taux_de_base")},
            "action_level_evidence": r.get("niveaux_action") or {},
            "post_test_verification": r.get("verification_apres_test")}


class ForecastMapper:
    """Les objets qui désignent un arôme : ils ont besoin des identifiants entiers."""

    def __init__(self, ids: FlavorIds) -> None:
        self._ids = ids

    def _flavor(self, x: D) -> D:
        return {"flavor_id": self._ids.id_of(x["flavor_id"]), "flavor_name": x["aroma_name"]}

    def item(self, x: D) -> D:
        return {**self._flavor(x), "geo": x["geo"], **horizon(x)}

    def radar_item(self, r: D) -> D:
        return {**self._flavor(r), "leader_geo": r["decollage_pays"], "takeoff_month": r["decollage_mois"],
                "follower_geo": r["a_surveiller_pays"], "typical_lead_months": r["avance_typique_mois"],
                "followed_12m_rate": r.get("suivi_12_mois_mesure"), "base_rate": r.get("taux_de_base"),
                "lift": r.get("gain")}

    def card(self, c: D) -> D:
        return {**self._flavor(c), "geo": c["geo"], "geo_label": geo_label(c["geo"]),
                "data_until_month": c["donnees_jusqu_a"], "baseline": c["reference"], "method": c.get("methode"),
                "horizons": [horizon(h) for h in c["horizons"]], "curve": _curve(c.get("courbe")),
                "current_rise_durability": durability(c["durabilite_hausse_en_cours"]),
                "diffusion_radar": [self.radar_item(r) for r in c["radar_diffusion"]],
                "action": action(c["niveau_action"]), "product_launches": _launches(c.get("produits_lances")),
                "segment": _segment(c.get("segment")), "region": c.get("region")}

    def _priority_item(self, x: D) -> D:
        return {**self._flavor(x), **action(x), "change_3m": x.get("evolution_3_mois"),
                "product_launches": _launches(x.get("produits_lances")), "segment": _segment(x.get("segment"))}

    def priorities(self, p: D) -> D:
        levels = [{"level": LEVEL[lv["niveau"]], "label": lv["libelle"], "definition": lv["definition"],
                   "count": lv["nombre"], "flavors": [self._priority_item(x) for x in lv["aromes"]]}
                  for lv in p["niveaux"]]
        return {"geo": p["geo"], "geo_label": geo_label(p["geo"]), "data_until_month": p["donnees_jusqu_a"],
                "segment": p["segment"], "segment_label": p["segment_libelle"], "rule": p["regle"],
                "levels": levels, "evidence": p.get("preuves") or {}}

    def _region_flavor(self, x: D) -> D:
        return {**self._flavor(x), "segment": _segment(x.get("segment")), "tracked_geos": x["pays_suivis"],
                **{LEVEL[k]: [_region_country(c) for c in x[k]] for k in SIGNAL_LEVELS}}

    def region_priorities(self, r: D) -> D:
        return {"region": r["region"], "region_label": r["region_libelle"], "geos": r["pays"],
                "segment": r["segment"], "rule": r["regle"],
                "flavors": [self._region_flavor(x) for x in r["aromes"]]}

    def _durability_item(self, x: D) -> D:
        return {**self._flavor(x), **durability(x)}

    def signals(self, s: D) -> D:
        return {"geo": s["geo"], "geo_label": geo_label(s["geo"]), "data_until_month": s["donnees_jusqu_a"],
                "sure_rises_3m": [self.item(x) for x in s["hausses_sures_3_mois"]],
                "sure_declines_3m": [self.item(x) for x in s["baisses_sures_3_mois"]],
                "durable_rises": [self._durability_item(x) for x in s["hausses_durables"]],
                "likely_buzz": [self._durability_item(x) for x in s["buzz_probables"]]}

    def scenarios(self, s: D) -> D:
        figures, texts = s["chiffres"], s["textes"]
        return {**self._flavor(s), "geo": s["geo"], "horizon_months": HORIZON[s["horizon"]],
                "baseline": s["reference"],
                "figures": {"high": figures.get("haut"), "central": figures.get("central"), "low": figures.get("bas")},
                "texts": {"high": texts["haut"], "central": texts["central"], "low": texts["bas"],
                          "watch": texts["a_surveiller"]},
                "signals": s.get("signaux") or [], "facts": s.get("facts"), "generated_by": s["generated_by"],
                "model": s.get("model"), "llm_error": s.get("llm_error"), "beyond_12_months": s["au_dela_12_mois"],
                "up_to_date": s.get("a_jour")}


def country(x: D) -> D:
    return {"geo": x["geo"], "geo_label": geo_label(x["geo"]), "flavor_name": x["aroma_name"],
            "horizons": [horizon(h) for h in x["horizons"]],
            "current_rise_durability": durability(x["durabilite_hausse_en_cours"]), "action": action(x["niveau_action"])}
