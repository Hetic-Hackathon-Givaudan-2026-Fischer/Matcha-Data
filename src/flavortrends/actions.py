"""Niveaux d'action : pour chaque arôme dans chaque pays, une seule réponse à « que faire ? ».

Construit UNIQUEMENT avec les briques validées sur le passé (réglées sur 2012-2018, testées une fois sur 2019-2025) :
- agir       : hausse en cours jugée « durable » par V4 (≈ 90 % justes à +6 mois, contre ≈ 76 % au hasard) ;
- surveiller : hausse sûre à 3 mois sans verdict durable (signal COURT TERME : mesuré, une hausse sûre à 3 mois
               ne dit presque rien de la situation à 12 mois), décollage dans un pays qui précède souvent celui-ci,
               ou signaux contradictoires ;
- prudence   : hausse en cours jugée « buzz probable » (≈ 63 % justes : signal d'alerte, moins fiable) ;
- recul      : baisse sûre ou très sûre à 3 mois (95 à 98 % justes) ;
- neutre     : rien de tranché.

Ce qui a été testé et N'EST PAS utilisé pour classer (résultats conservés dans actions.json) :
- « une hausse sûre à 3 mois = une opportunité » : faux à 12 mois (voir preuves.hausse_3_mois_vers_12_mois) ;
- « espace libre » (recherches en hausse, peu de produits) : même les hausses vraiment durables ne sont presque pas
  suivies de plus de lancements dans Open Food Facts (dates d'ajout à la base, pas de lancement) ; signal plus net
  avec l'USDA (vrais lancements, États-Unis) mais sur trop peu de cas. Les produits lancés restent affichés comme
  CONTEXTE descriptif, jamais comme prédiction.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from .config import ROOT
from .outlook import GEO_LABELS

log = logging.getLogger(__name__)

OUT = ROOT / "data" / "sample" / "actions" / "actions.json"
LEVELS = {
    "agir": ("Agir maintenant", "Hausse en cours jugée durable par le modèle V4 : intérêt installé, à proposer."),
    "surveiller": ("Surveiller", "Signal court terme ou venu d'un pays en avance : à suivre, pas encore installé."),
    "prudence": ("Prudence : buzz probable", "Hausse en cours probablement passagère : ne pas investir sur la durée."),
    "recul": ("En recul", "Baisse sûre des recherches dans les 3 prochains mois."),
    "neutre": ("Rien à signaler", "Aucune direction ni aucun verdict tranché."),
}
ORDER = list(LEVELS)
SURE = ("sûre", "très sûre")
# pays couverts par les lancements de produits (Open Food Facts) ; WORLD = toute la base
LAUNCH_GEOS = {"WORLD": "ALL", "FR": "FR", "US": "US", "DE": "DE", "ES": "ES", "GB": "GB", "IT": "IT", "CH": "CH",
               "CA": "CA", "AU": "AU", "JP": "JP", "BR": "BR", "IN": "IN", "MX": "MX", "TH": "TH", "KR": "KR"}
MIN_TOTAL_12M = 2000          # en dessous, trop peu de nouveaux produits dans la base pour parler de contexte


def _pct(x) -> str:
    return "n.d." if x is None else f"{x * 100:+.0f} %"


def _share(x) -> str:
    return "n.d." if x is None else f"{x * 100:.0f} %"


MONTHS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
             "décembre")


def month_label(ym: str | None) -> str:
    """« 2026-03 » -> « mars 2026 » : une date qu'un commercial peut répéter telle quelle."""
    y, _, m = str(ym or "").partition("-")
    return f"{MONTHS_FR[int(m[:2]) - 1]} {y}" if m[:2].isdigit() and 1 <= int(m[:2]) <= 12 else str(ym)


def level(card: dict) -> dict:
    """Niveau d'action d'une fiche (forecast_card) : niveau, libellé, phrase-clé calculée, fiabilité mesurée."""
    hz = {h["horizon"]: h for h in card.get("horizons", [])}
    h3 = hz.get("3 mois", {})
    d3, c3, e3 = h3.get("direction"), h3.get("confiance"), h3.get("evolution")
    sure3 = c3 in SURE
    du = card.get("durabilite_hausse_en_cours") or {}
    v, p = du.get("verdict"), du.get("probabilite_durable")
    radar = card.get("radar_diffusion") or []
    name, where = card.get("aroma_name", card.get("flavor_id")), card.get("geo_label", card.get("geo"))

    def out(niv, raison, fiab, horizon, score, preuve):
        return {"niveau": niv, "libelle": LEVELS[niv][0], "raison": raison, "fiabilite_mesuree": fiab,
                "horizon_fiabilite": horizon, "preuve": preuve, "score": None if score is None else round(score, 4)}

    if v == "durable" and not (d3 == "baisse" and sure3):
        return out("agir", f"{name} ({where}) : en hausse depuis {month_label(du.get('hausse_depuis'))}, une hausse "
                           f"qui devrait durer.", du.get("justesse_mesuree"), "6 mois après l'alerte",
                   p, "verdicts « durable » justes sur 2019-2025")
    if v == "durable":
        return out("surveiller", f"{name} ({where}) : signaux contradictoires, hausse qui devrait durer mais baisse "
                                 f"nette annoncée à 3 mois ({_pct(e3)}).", None, None, p, None)
    if v == "buzz" and not (d3 == "hausse" and sure3):
        if d3 == "baisse" and sure3:
            return out("recul", f"{name} ({where}) : hausse récente probablement passagère, baisse nette annoncée "
                                f"à 3 mois ({_pct(e3)}).", h3.get("justesse_mesuree"), "3 mois",
                       -(e3 or 0), "directions de ce niveau justes sur 2019-2025")
        return out("prudence", f"{name} ({where}) : en hausse depuis {month_label(du.get('hausse_depuis'))}, mais "
                               f"probablement passagère.", du.get("justesse_mesuree"),
                   "6 mois après l'alerte", None if p is None else 1 - p, "verdicts « buzz » justes sur 2019-2025")
    if d3 == "baisse" and sure3:
        return out("recul", f"{name} ({where}) : baisse nette des recherches annoncée à 3 mois ({_pct(e3)}).",
                   h3.get("justesse_mesuree"), "3 mois", -(e3 or 0), "directions de ce niveau justes sur 2019-2025")
    if d3 == "hausse" and sure3:
        extra = ", probablement passagère" if v == "buzz" else ", pas encore installée dans la durée"
        return out("surveiller", f"{name} ({where}) : hausse nette annoncée à 3 mois ({_pct(e3)}){extra}.",
                   h3.get("justesse_mesuree"), "3 mois", e3, "directions de ce niveau justes sur 2019-2025 "
                                                             "(signal court terme)")
    if radar:
        r = max(radar, key=lambda x: x.get("gain") or 0)
        return out("surveiller", f"{name} ({where}) : a décollé en {GEO_LABELS.get(r['decollage_pays'], r['decollage_pays'])} "
                                 f"({month_label(r['decollage_mois'])}), "
                                 f"un pays souvent en avance d'environ {r['avance_typique_mois']} mois.",
                   r.get("suivi_12_mois_mesure"), "12 mois", r.get("gain"),
                   f"décollages suivis sur 2019-2025 (au hasard : {_share(r.get('taux_de_base'))})")
    return out("neutre", f"{name} ({where}) : rien de tranché ce mois-ci.", None, None, None, None)


def sort_key(item: dict):
    s = item.get("score")
    return (ORDER.index(item["niveau"]), -(s if s is not None else -9))


# --------------------------------------------------------------------------- preuves (calculées sur l'historique)
def evidence_12_months(replay: pd.DataFrame) -> dict:
    """Une hausse sûre à 3 mois annonce-t-elle une situation meilleure à 12 mois ? (même origine, test 2019-2025)."""
    k = ["geo", "flavor_id", "origine"]
    r3 = replay[replay["fenetre"] == "3 mois"].set_index(k)[["direction", "confiance"]]
    r12 = replay[replay["fenetre"] == "12 mois"].set_index(k)["reel"]
    d = r3.join(r12, how="inner").dropna(subset=["reel"])
    up = d["reel"] > 0
    out = {"cas": int(len(d)), "plus_haut_a_12_mois_au_hasard": round(float(up.mean()), 3)}
    for conf in SURE:
        m = (d["direction"] == "hausse") & (d["confiance"] == conf)
        out[f"apres_hausse_{conf.replace(' ', '_')}_3_mois"] = {"cas": int(m.sum()),
                                                                 "plus_haut_a_12_mois": round(float(up[m].mean()), 3)}
    return out


def launch_share_growth(monthly: pd.DataFrame, totals: pd.DataFrame, source: str, country: str, flavor: str,
                        t0: pd.Timestamp, last: pd.Timestamp) -> float | None:
    """log(part des nouveaux produits citant l'arôme, mois t0+3..t0+14) / (part sur les 12 mois avant t0)."""
    a = monthly.get((source, country, flavor))
    tt = totals.get((source, country))
    if a is None or tt is None:
        return None
    pre = pd.date_range(t0 - pd.DateOffset(months=12), periods=12, freq="MS")
    post = pd.date_range(t0 + pd.DateOffset(months=3), periods=12, freq="MS")
    if post[-1] > last:
        return None
    n0, n1 = a.reindex(pre).fillna(0).sum(), a.reindex(post).fillna(0).sum()
    t0n, t1n = tt.reindex(pre).sum(), tt.reindex(post).sum()
    if t0n < 1000 or t1n < 1000 or n0 + n1 < 20:
        return None
    return float(np.log(((n1 + 0.5) / t1n) / ((n0 + 0.5) / t0n)))


def evidence_launches(cases: pd.DataFrame, launches: pd.DataFrame, totals: pd.DataFrame, last: pd.Timestamp,
                      seed: int = 0) -> dict:
    """Une hausse des recherches VRAIMENT durable (étiquette réelle) est-elle suivie de plus de lancements ?
    Témoin : même arôme, même pays, mois tiré au hasard."""
    mon = {k: g.set_index("month")["n"] for k, g in launches.groupby(["source", "country", "flavor_id"])}
    tot = {k: g.set_index("month")["n_total"] for k, g in totals.groupby(["source", "country"])}
    rng = np.random.default_rng(seed)
    out = {}
    for source, geos in (("off", ["WORLD", "FR", "US", "DE", "ES", "GB", "CA", "IT", "CH", "AU"]), ("usda", ["US"])):
        rows = []
        c = cases[cases["geo"].isin(geos) & (cases["alert_month"] >= pd.Timestamp("2013-01-01"))]
        for r in c.itertuples():
            country = "ALL" if (source == "off" and r.geo == "WORLD") else r.geo
            g = launch_share_growth(mon, tot, source, country, r.flavor_id, pd.Timestamp(r.alert_month), last)
            rand = pd.Timestamp("2013-01-01") + pd.DateOffset(months=int(rng.integers(0, 150)))
            rows.append((r.label, g, launch_share_growth(mon, tot, source, country, r.flavor_id, rand, last)))
        d = pd.DataFrame(rows, columns=["label", "g", "g_rand"])
        res = {}
        for lab in ("durable", "buzz"):
            x = d.loc[(d["label"] == lab), "g"].dropna()
            res[f"hausses_{lab}" + ("s" if lab == "durable" else "")] ={"cas": int(len(x)), "plus_de_lancements": round(float((x > 0).mean()), 3)
                                     if len(x) else None}
        x = d["g_rand"].dropna()
        res["temoin_hasard"] = {"cas": int(len(x)), "plus_de_lancements": round(float((x > 0).mean()), 3)
                                if len(x) else None}
        out[source] = res
    return out


def product_context(launches: pd.DataFrame, totals: pd.DataFrame, last: pd.Timestamp) -> dict:
    """Nouveaux produits (Open Food Facts) dont le nom cite l'arôme, sur les 12 derniers mois et les 12 d'avant."""
    off, tot = launches[launches["source"] == "off"], totals[totals["source"] == "off"]
    cur = pd.date_range(last - pd.DateOffset(months=11), periods=12, freq="MS")
    prev = cur - pd.DateOffset(months=12)
    out = {}
    for geo, country in LAUNCH_GEOS.items():
        t = tot[tot["country"] == country].set_index("month")["n_total"]
        t1, t0 = float(t.reindex(cur).sum()), float(t.reindex(prev).sum())
        if t1 < MIN_TOTAL_12M:
            continue
        sub = off[off["country"] == country]
        for fid, g in sub.groupby("flavor_id"):
            s = g.set_index("month")["n"]
            n1, n0 = int(s.reindex(cur).fillna(0).sum()), int(s.reindex(prev).fillna(0).sum())
            out[f"{geo}|{fid}"] = {"nouveaux_produits_12_mois": n1, "part_12_mois": round(n1 / t1, 5),
                                   "part_12_mois_avant": round(n0 / t0, 5) if t0 >= MIN_TOTAL_12M else None}
    return {"periode": f"{cur[0]:%Y-%m} à {cur[-1]:%Y-%m}", "par_pays_arome": out}


def run(write: bool = True) -> dict:
    from . import casestudy as cs
    from . import forecast as fc
    from . import history as h
    hd = h.HISTORY_DIR
    weights, k, table = cs.load_rule()
    trends = pd.read_parquet(hd / "trends_all.parquet")
    series = fc.load_series(trends)
    test = cs.replay(pd.read_parquet(hd / "forecast_backtest_test.parquet"), series, weights, k, table)
    launches, totals = pd.read_parquet(hd / "launches_monthly.parquet"), pd.read_parquet(hd / "launches_totals.parquet")
    data_month = pd.Timestamp(trends["date"].max()).to_period("M").to_timestamp()
    last = min(data_month, pd.Timestamp(totals["month"].max()) - pd.DateOffset(months=1))
    cases = pd.read_parquet(hd / "v3_cases_h0.parquet")
    res = {"regle": "niveaux construits avec les seules briques validées (choix sur 2012-2018, test unique "
                    "2019-2025) ; les idées testées sans succès sont gardées ici, pas utilisées",
           "niveaux": {n: {"libelle": lab, "definition": d} for n, (lab, d) in LEVELS.items()},
           "preuves": {"hausse_3_mois_vers_12_mois": evidence_12_months(test),
                       "hausses_durables_vers_lancements": evidence_launches(cases, launches, totals, last)},
           "produits_lances": {"source": "Open Food Facts : date d'ajout du produit à la base (pas sa date de "
                                         "lancement) ; part des nouveaux produits dont le nom cite l'arôme",
                               "usage": "contexte descriptif uniquement, jamais une prédiction",
                               **product_context(launches, totals, last)}}
    if write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def load(path: Path = OUT) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
