"""Jour 5 : « observatoire » = résultats des jours 2 à 4 prêts à servir (API, site public), sans aucun calcul lourd.

Tout est lu dans data/sample (fichiers publiables : évolutions en %, verdicts, métriques ; aucun niveau Google brut) :
- prévisions à 3, 6 et 12 mois avec fourchette à 80 % et niveau de confiance de la direction (jour 3) ;
- verdict de durabilité V4 pour les hausses en cours (jour 2) ;
- radar de diffusion entre pays (jour 4) ;
- scénarios à 12 mois (jour 4) : texte IA en cache s'il correspond aux faits actuels, sinon texte calculé.
Chaque chiffre est accompagné de sa FIABILITÉ MESURÉE sur 2019-2025 (test unique, jamais vu à l'apprentissage).
Aucun appel au LLM ici : une page publique ne doit ni attendre ni dépendre d'Ollama.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .config import ROOT

SAMPLE = ROOT / "data" / "sample"
HORIZONS = ("3 mois", "6 mois", "12 mois")
GEO_LABELS = {"WORLD": "monde", "FR": "France", "GB": "Royaume-Uni", "DE": "Allemagne", "ES": "Espagne",
              "IT": "Italie", "CH": "Suisse", "US": "États-Unis", "CA": "Canada", "BR": "Brésil", "MX": "Mexique",
              "JP": "Japon", "KR": "Corée du Sud", "IN": "Inde", "TH": "Thaïlande", "AU": "Australie"}
V4_HORIZON = {"à l'alerte": "0", "à +3 mois": "3", "à +6 mois": "6"}


class Missing(Exception):
    """Fichier de résultats absent (calcul pas encore lancé)."""


class NoForecast(KeyError):
    """Pas de prévision pour cet arôme ou ce pays (volume trop faible). Une KeyError ordinaire reste un bug."""


def _clean(v):
    """Valeur JSON propre : NaN -> None, flottants arrondis, dates en texte."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, float):
        return round(v, 3)
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d")
    return v


def _json(path: Path):
    if not path.exists():
        raise Missing(path.name)
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def bundle(root: Path = SAMPLE) -> dict:
    """Tous les résultats, chargés une fois (vider avec bundle.cache_clear() après un recalcul)."""
    fc_path = root / "forecast" / "previsions.json"
    if not fc_path.exists():
        raise Missing(fc_path.name)
    from .forecast import coherent
    fc = coherent(pd.read_json(fc_path))      # aussi pour les prévisions calculées avant ce contrôle
    v4p, rp = root / "v4" / "v4_hausses_en_cours.csv", root / "diffusion" / "radar.json"
    from . import taxonomy
    try:
        names = {f.flavor_id: f.name_fr for f in taxonomy.read_csv()}
    except Exception:          # taxonomie illisible : on garde les identifiants
        names = {}
    from .segments import aroma_segments
    ts = root / "trends_scored.json"
    segs = ({t["trend_id"]: aroma_segments(t) for t in _json(ts).get("trends", [])} if ts.exists() else {})
    cp = root / "forecast" / "courbes.json"
    curves = {(c["geo"], c["flavor_id"]): c for c in _json(cp)} if cp.exists() else {}
    v4 = pd.read_csv(v4p) if v4p.exists() else pd.DataFrame()
    radar = pd.read_json(rp) if rp.exists() else pd.DataFrame()
    return {"fc": fc, "fc_idx": _index(fc), "v4_idx": _index(v4),
            "radar_idx": _index(radar, ("flavor_id", "a_surveiller"), first=False), "fc_metrics": _json(root / "forecast" / "forecast_metrics.json"), "curves": curves,
            "v4": v4,
            "v4_metrics": _json(root / "v4" / "v4_metrics.json") if (root / "v4" / "v4_metrics.json").exists() else {},
            "radar": radar,
            "diffusion": _json(root / "diffusion" / "diffusion.json")
            if (root / "diffusion" / "diffusion.json").exists() else {},
            "actions": _json(root / "actions" / "actions.json") if (root / "actions" / "actions.json").exists() else {},
            "verification": _json(root / "forecast" / "verification.json")
            if (root / "forecast" / "verification.json").exists() else None,
            "segments": segs, "names": names, "root": root}


def _index(df: pd.DataFrame, keys: tuple[str, str] = ("geo", "flavor_id"), first: bool = True) -> dict:
    """Lignes par clé, calculé une fois : évite un filtre pandas par arôme et par pays (/priorities, /regions)."""
    if not len(df):
        return {}
    out: dict = {}
    for _, r in df.iterrows():
        out.setdefault((r[keys[0]], r[keys[1]]), []).append(r)
    return {k: v[0] for k, v in out.items()} if first else out


def name_of(b: dict, flavor_id: str) -> str:
    return b["names"].get(flavor_id, flavor_id)


def direction_reliability(metrics: dict, horizon: str, confidence: str | None) -> float | None:
    """Part des directions justes sur 2019-2025 pour ce niveau de confiance (None si « incertaine »)."""
    for lvl in metrics.get("confiance_direction", {}).get(horizon, []):
        if lvl["niveau"] == confidence:
            return lvl["justesse_test_2019_2025"]
    return None


def v4_reliability(metrics: dict, avis: str, verdict: str) -> float | None:
    h = metrics.get("horizons", {}).get(V4_HORIZON.get(avis, ""), {})
    return (h.get("test_2019_2025", {}).get(verdict) or {}).get("justes")


def _row(b: dict, geo: str, flavor_id: str) -> pd.Series:
    row = b["fc_idx"].get((geo, flavor_id))
    if row is None:
        raise NoForecast(f"{flavor_id} / {geo}")
    return row


def horizons(b: dict, row: pd.Series) -> list[dict]:
    m = b["fc_metrics"]
    out = []
    for h in HORIZONS:
        conf = _clean(row.get(f"confiance_{h}")) or "incertaine"
        out.append({"horizon": h, "evolution": _clean(row.get(f"evol_{h}")),
                    "fourchette_80": {"bas": _clean(row.get(f"bas_{h}")), "haut": _clean(row.get(f"haut_{h}"))},
                    "direction": _clean(row.get(f"direction_{h}")), "confiance": conf,
                    "justesse_mesuree": direction_reliability(m, h, conf),
                    "sens_juste_tous_cas": m.get("sens_annee_sur_annee_test", {}).get(h),
                    "couverture_fourchette_mesuree": m.get("couverture_zone_80_test", {}).get(h)})
    return out


def durability(b: dict, geo: str, flavor_id: str) -> dict | None:
    r = b["v4_idx"].get((geo, flavor_id))
    if r is None:
        return None
    return {"hausse_depuis": str(r["alert_month"])[:7], "avis": r["avis"], "verdict": r["verdict"],
            "probabilite_durable": _clean(float(r["p_durable"])),
            "justesse_mesuree": v4_reliability(b["v4_metrics"], r["avis"], r["verdict"])}


def radar_rows(b: dict, flavor_id: str | None = None, geo: str | None = None, useful_only: bool = False) -> list[dict]:
    """Radar de diffusion ; useful_only : seulement les paires qui ont fait mieux que le hasard sur 2019-2025."""
    if flavor_id and geo:                    # fiche d'un arôme dans un pays : index, sans filtre pandas
        rows = [r for r in b["radar_idx"].get((flavor_id, geo), [])
                if not useful_only or r["suivi_12_mois_mesure"] > r["taux_de_base"]]
        return [_radar_row(b, r) for r in rows]
    rd = b["radar"]
    if not len(rd):
        return []
    if useful_only:
        rd = rd[rd["suivi_12_mois_mesure"] > rd["taux_de_base"]]
    if flavor_id:
        rd = rd[rd["flavor_id"] == flavor_id]
    if geo:
        rd = rd[rd["a_surveiller"] == geo]
    return [_radar_row(b, r) for _, r in rd.iterrows()]


def _radar_row(b: dict, r: pd.Series) -> dict:
    return {"flavor_id": r["flavor_id"], "aroma_name": name_of(b, r["flavor_id"]),
            "decollage_pays": r["decollage"], "decollage_mois": str(r["date_decollage"])[:7],
            "a_surveiller_pays": r["a_surveiller"], "avance_typique_mois": int(r["avance_typique_mois"]),
            "suivi_12_mois_mesure": _clean(r["suivi_12_mois_mesure"]), "taux_de_base": _clean(r["taux_de_base"]),
            "gain": _clean(r.get("gain"))}


def curve(b: dict, geo: str, flavor_id: str) -> dict | None:
    """36 mois réels + 12 mois prévus avec fourchette à 80 %, indice base 100 = moyenne des 12 derniers mois."""
    c = b.get("curves", {}).get((geo, flavor_id))
    if c is None:
        return None
    return {"base_100": "moyenne des 12 derniers mois réels (Google Trends)",
            **{k: c[k] for k in ("debut_historique", "historique", "debut_prevision", "prevision", "bas", "haut")}}


def observed_growth(b: dict, geo: str, flavor_id: str) -> float | None:
    """Recherches des 6 derniers mois réels par rapport aux mêmes 6 mois un an avant (déjà observé, pas prévu)."""
    h = (b.get("curves", {}).get((geo, flavor_id)) or {}).get("historique") or []
    before = sum(h[-18:-12]) if len(h) >= 18 else 0
    return sum(h[-6:]) / before - 1 if before else None


def products(b: dict, geo: str, flavor_id: str) -> dict | None:
    """Contexte « produits déjà lancés » (descriptif, jamais une prédiction) : None si le pays est trop peu couvert."""
    pl = (b.get("actions") or {}).get("produits_lances") or {}
    x = (pl.get("par_pays_arome") or {}).get(f"{geo}|{flavor_id}")
    if x is None:
        return None
    return {**x, "periode": pl.get("periode"), "source": pl.get("source"), "usage": pl.get("usage")}


def forecast_card(geo: str, flavor_id: str, b: dict | None = None) -> dict:
    from . import actions
    b = b or bundle()
    row = _row(b, geo, flavor_id)
    card = {"flavor_id": flavor_id, "aroma_name": name_of(b, flavor_id), "geo": geo,
            "geo_label": GEO_LABELS.get(geo, geo), "donnees_jusqu_a": str(row["last_month"])[:7],
            "reference": "mêmes mois un an avant", "methode": row["methode"],
            "horizons": horizons(b, row), "courbe": curve(b, geo, flavor_id),
            "durabilite_hausse_en_cours": durability(b, geo, flavor_id),
            "radar_diffusion": radar_rows(b, flavor_id, geo, useful_only=True)}
    from .segments import GEO_TO_REGION
    return {**card, "niveau_action": actions.level(card), "produits_lances": products(b, geo, flavor_id),
            "segment": (b.get("segments") or {}).get(flavor_id), "region": GEO_TO_REGION.get(geo)}


def priorities(geo: str = "WORLD", segment: str | None = None, b: dict | None = None) -> dict:
    """Radar d'opportunités d'un pays : chaque arôme rangé dans UN niveau d'action, classé dans son niveau.
    segment : ne garder que les arômes de ce marché (boissons, laitier, sucre, sale, nutrition)."""
    from . import actions, segments
    b = b or bundle()
    if geo not in set(b["fc"]["geo"]):
        raise NoForecast(geo)
    if segment and segment not in segments.SEGMENTS:
        raise ValueError(segment)
    items = []
    for fid in b["fc"][b["fc"]["geo"] == geo]["flavor_id"]:
        if not segments.in_segment((b.get("segments") or {}).get(fid), segment):
            continue
        c = forecast_card(geo, fid, b)
        h3 = c["horizons"][0]
        items.append({"flavor_id": fid, "aroma_name": c["aroma_name"], **c["niveau_action"],
                      "evolution_3_mois": h3["evolution"], "produits_lances": c["produits_lances"],
                      "segment": c["segment"]})
    items.sort(key=actions.sort_key)
    act = b.get("actions") or {}
    levels = []
    for n, (lab, definition) in actions.LEVELS.items():
        sub = [x for x in items if x["niveau"] == n]
        levels.append({"niveau": n, "libelle": lab, "definition": definition, "nombre": len(sub), "aromes": sub})
    last = b["fc"].loc[b["fc"]["geo"] == geo, "last_month"].max()
    return {"geo": geo, "geo_label": GEO_LABELS.get(geo, geo), "donnees_jusqu_a": str(last)[:7],
            "segment": segment, "segment_libelle": segments.SEGMENTS[segment][0] if segment else None,
            "regle": act.get("regle", "niveaux construits avec les seules briques validées sur 2019-2025"),
            "niveaux": levels, "preuves": act.get("preuves", {})}


def region_priorities(region: str, segment: str | None = None, b: dict | None = None) -> dict:
    """Une région (Europe, Amériques, Asie-Pacifique) : pour chaque arôme, les pays où il faut agir, surveiller…
    Un arôme à « agir » dans plusieurs pays d'une même région est une opportunité plus large qu'un seul pays."""
    from . import actions, segments
    b = b or bundle()
    if region not in segments.REGIONS:
        raise NoForecast(region)
    if segment and segment not in segments.SEGMENTS:
        raise ValueError(segment)
    label, geos = segments.REGIONS[region]
    geos = [g for g in geos if g in set(b["fc"]["geo"])]
    by: dict[str, dict] = {}
    for g in geos:
        for fid in b["fc"][b["fc"]["geo"] == g]["flavor_id"]:
            if not segments.in_segment((b.get("segments") or {}).get(fid), segment):
                continue
            lv = forecast_card(g, fid, b)["niveau_action"]
            x = by.setdefault(fid, {"flavor_id": fid, "aroma_name": name_of(b, fid),
                                    "segment": (b.get("segments") or {}).get(fid),
                                    "pays_suivis": [], **{n: [] for n in actions.LEVELS}})
            x["pays_suivis"].append(g)
            x[lv["niveau"]].append({"geo": g, "geo_label": GEO_LABELS.get(g, g), "raison": lv["raison"],
                                    "fiabilite_mesuree": lv["fiabilite_mesuree"]})
    rows = [x for x in by.values() if any(x[n] for n in ("agir", "surveiller", "prudence", "recul"))]
    rows.sort(key=lambda x: (-len(x["agir"]), -len(x["surveiller"]), len(x["prudence"]) + len(x["recul"]),
                             x["aroma_name"]))
    for x in rows:
        x.pop("neutre", None)
    return {"region": region, "region_libelle": label, "pays": geos, "segment": segment,
            "regle": "un arôme est compté dans chaque pays où il est assez recherché pour être prévu ; classement : "
                     "nombre de pays à « agir », puis à « surveiller »",
            "aromes": rows}


def forecast_list(geo: str = "WORLD", horizon: str = "3 mois", confidence: str | None = None,
                  b: dict | None = None) -> list[dict]:
    """Arômes d'un pays triés par évolution prévue ; filtre optionnel sur la confiance (« sûre », « très sûre »)."""
    b = b or bundle()
    if horizon not in HORIZONS:
        raise ValueError(horizon)
    fc = b["fc"][b["fc"]["geo"] == geo]
    out = []
    for _, r in fc.iterrows():
        conf = _clean(r.get(f"confiance_{horizon}")) or "incertaine"
        if confidence and conf != confidence:
            continue
        out.append({"flavor_id": r["flavor_id"], "aroma_name": name_of(b, r["flavor_id"]), "geo": geo,
                    "horizon": horizon, "evolution": _clean(r.get(f"evol_{horizon}")),
                    "fourchette_80": {"bas": _clean(r.get(f"bas_{horizon}")), "haut": _clean(r.get(f"haut_{horizon}"))},
                    "direction": _clean(r.get(f"direction_{horizon}")), "confiance": conf,
                    "justesse_mesuree": direction_reliability(b["fc_metrics"], horizon, conf)})
    return sorted(out, key=lambda x: -(x["evolution"] if x["evolution"] is not None else -9))


def signals(geo: str = "WORLD", b: dict | None = None) -> dict:
    """« Ce mois-ci » pour un pays : directions sûres à 3 mois et verdicts V4 des hausses en cours."""
    b = b or bundle()
    if geo not in set(b["fc"]["geo"]):
        raise NoForecast(geo)
    items = forecast_list(geo, "3 mois", None, b)
    ups = [x for x in items if x["direction"] == "hausse"]
    downs = sorted((x for x in items if x["direction"] == "baisse"), key=lambda x: x["evolution"] or 0)
    verdicts = {"durable": [], "buzz": []}
    for fid in b["fc"][b["fc"]["geo"] == geo]["flavor_id"]:
        d = durability(b, geo, fid)
        if d and d["verdict"] in verdicts:
            verdicts[d["verdict"]].append({"flavor_id": fid, "aroma_name": name_of(b, fid), **d})
    verdicts["durable"].sort(key=lambda x: -(x["probabilite_durable"] or 0))
    verdicts["buzz"].sort(key=lambda x: x["probabilite_durable"] or 0)
    last = b["fc"].loc[b["fc"]["geo"] == geo, "last_month"].max()
    return {"geo": geo, "geo_label": GEO_LABELS.get(geo, geo), "donnees_jusqu_a": str(last)[:7],
            "hausses_sures_3_mois": ups, "baisses_sures_3_mois": downs,
            "hausses_durables": verdicts["durable"], "buzz_probables": verdicts["buzz"]}


def countries(flavor_id: str, b: dict | None = None) -> list[dict]:
    """Un arôme dans tous les pays où il est assez recherché : prévisions 3 / 6 / 12 mois et verdict V4."""
    b = b or bundle()
    geos = [g for g in GEO_LABELS if (g, flavor_id) in b["fc_idx"]]
    if not geos:
        raise NoForecast(flavor_id)
    out = []
    for g in geos:
        c = forecast_card(g, flavor_id, b)
        out.append({"geo": g, "geo_label": GEO_LABELS[g], "aroma_name": c["aroma_name"], "horizons": c["horizons"],
                    "durabilite_hausse_en_cours": c["durabilite_hausse_en_cours"],
                    "niveau_action": c["niveau_action"]})
    return sorted(out, key=lambda x: -(x["horizons"][0]["evolution"] if x["horizons"][0]["evolution"] is not None else -9))


def scenarios_card(geo: str, flavor_id: str, b: dict | None = None) -> dict:
    """Scénarios à 12 mois : texte IA en cache s'il porte sur les faits ACTUELS, sinon texte calculé (immédiat)."""
    from . import scenarios as scn
    b = b or bundle()
    row = _row(b, geo, flavor_id)
    name = name_of(b, flavor_id)
    facts, calc = scn.facts_for(row, name, GEO_LABELS.get(geo, geo), b["v4"], b["radar"])
    cache = b["root"] / "scenarios" / f"{geo}__{flavor_id}.json"
    if cache.exists():
        old = json.loads(cache.read_text(encoding="utf-8"))
        if (old.get("facts") == facts and old.get("generated_by") == "llm"
                and not scn.problems(old["textes"], facts, name, calc["scenarios"])):   # contrôles actuels
            return {**{k: v for k, v in old.items() if k not in ("cached", "secondes")}, "a_jour": True}
    res = scn.scenario(row, name, GEO_LABELS.get(geo, geo), b["v4"], b["radar"], use_llm=False)
    return {**{k: v for k, v in res.items() if k not in ("cached", "secondes")}, "a_jour": True}


def reliability_summary(b: dict | None = None) -> dict:
    """Panneau « fiabilité mesurée » : tout ce qu'on affirme, avec le résultat du test 2019-2025."""
    b = b or bundle()
    m, v4m, dif = b["fc_metrics"], b["v4_metrics"], b["diffusion"]
    return {
        "regle": "choix des méthodes et des seuils sur 2012-2018, test unique sur 2019-2025 (jamais vu avant)",
        "prevision": {"methode": m.get("methode_choisie"), "gain_vs_comme_l_an_dernier":
                      {h: v.get("gain") for h, v in m.get("combinaison_ponderee_test", {}).items()},
                      "sens_juste_tous_cas": m.get("sens_annee_sur_annee_test"),
                      "couverture_fourchette_80": m.get("couverture_zone_80_test"),
                      "confiance_direction": m.get("confiance_direction")},
        "durabilite_v4": {h: {"auc": x.get("test_2019_2025", {}).get("auc"),
                              "durable": x.get("test_2019_2025", {}).get("durable"),
                              "buzz": x.get("test_2019_2025", {}).get("buzz"),
                              "taux_durables_reference": x.get("test_2019_2025", {}).get("taux_durables")}
                          for h, x in v4m.get("horizons", {}).items()},
        "diffusion": {"pays_en_avance_mois": dif.get("pays_en_avance"), "test_2019_2025": dif.get("test_2019_2025")},
        "niveaux_action": (b.get("actions") or {}).get("preuves", {}),
        # prévisions faites après le test (depuis 2026), vérifiées sur la réalité : flavortrends verification
        "verification_apres_test": b.get("verification"),
    }


def export_site(out_dir: Path, b: dict | None = None) -> dict:
    """Fichiers JSON statiques de l'observatoire public (un par pays) : aucun serveur nécessaire."""
    from datetime import datetime, timezone

    from . import segments
    b = b or bundle()
    out_dir.mkdir(parents=True, exist_ok=True)
    geos, last, by_flavor = [], None, {}
    for geo in [g for g in GEO_LABELS if g in set(b["fc"]["geo"])]:
        cards = []
        for fid in b["fc"][b["fc"]["geo"] == geo]["flavor_id"]:
            c = forecast_card(geo, fid, b)
            sc = scenarios_card(geo, fid, b)
            c["scenarios"] = {k: sc[k] for k in ("chiffres", "textes", "signaux", "generated_by", "model")}
            cards.append(c)
            last = max(last or c["donnees_jusqu_a"], c["donnees_jusqu_a"])
        cards.sort(key=lambda c: -(c["horizons"][0]["evolution"] if c["horizons"][0]["evolution"] is not None else -9))
        (out_dir / f"{geo}.json").write_text(json.dumps(cards, ensure_ascii=False, separators=(",", ":")),
                                             encoding="utf-8")
        geos.append({"code": geo, "label": GEO_LABELS[geo], "aromes": len(cards),
                     "textes_ia": sum(c["scenarios"]["generated_by"] == "llm" for c in cards)})
        for c in cards:                   # comparaison entre pays : l'essentiel de chaque fiche, tous pays réunis
            hz = {h["horizon"]: h for h in c["horizons"]}
            d = c.get("durabilite_hausse_en_cours") or {}
            by_flavor.setdefault(c["flavor_id"], {"nom": c["aroma_name"], "segment": c.get("segment"),
                                                  "pays": []})["pays"].append(
                {"geo": geo, "e3": hz["3 mois"]["evolution"], "d3": hz["3 mois"]["direction"],
                 "c3": hz["3 mois"]["confiance"], "e6": hz["6 mois"]["evolution"], "d6": hz["6 mois"]["direction"],
                 "e12": hz["12 mois"]["evolution"], "verdict": d.get("verdict"), "avis": d.get("avis"),
                 "niv": c["niveau_action"]["niveau"]})
    (out_dir / "aromes.json").write_text(json.dumps(by_flavor, ensure_ascii=False, separators=(",", ":")),
                                         encoding="utf-8")
    (out_dir / "radar.json").write_text(json.dumps(radar_rows(b), ensure_ascii=False), encoding="utf-8")
    etudes = sorted((b["root"] / "etudes").glob("*.json")) if (b["root"] / "etudes").exists() else []
    for e in etudes:                      # études de cas (flavortrends etude-de-cas) copiées telles quelles
        (out_dir / f"etude_{e.stem}.json").write_text(e.read_text(encoding="utf-8"), encoding="utf-8")
    meta = {"genere_le": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "donnees_jusqu_a": last, "pays": geos,
            "etudes": [e.stem for e in etudes],
            "machine": (out_dir / "machine" / "index.json").exists(),
            "cycle": (out_dir / "cycle.json").exists(),
            "calendrier": (out_dir / "calendrier.json").exists(),
            "assistant_exemples": (out_dir / "assistant_exemples.json").exists(),
            "segments": {k: v[0] for k, v in segments.SEGMENTS.items()},
            "regions": {k: {"libelle": v[0], "pays": list(v[1])} for k, v in segments.REGIONS.items()},
            "fiabilite": reliability_summary(b)}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta
