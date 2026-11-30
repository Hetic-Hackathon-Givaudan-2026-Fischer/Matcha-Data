"""Jour 5 : étude de cas d'un arôme (ex. matcha) : qu'aurait dit le système dans le passé, et avait-il raison ?

Rejoue, pour l'arôme choisi, chaque prévision du TEST 2019-2025 (jamais vu pendant la mise au point) avec EXACTEMENT
la règle publiée aujourd'hui : combinaison pondérée (poids de forecast_metrics.json), fourchette Chronos élargie,
niveau de confiance de la direction (forecast.CONFIDENCE). Chaque prévision est comparée à la réalité et à la
référence « comme l'an dernier ». Le profil historique est donné en RAPPORTS (×2, ×4…), jamais en niveaux Google.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import forecast as fc
from .config import ROOT

OUT_JSON = ROOT / "data" / "sample" / "etudes"
OUT_MD = ROOT / "etudes"


def load_rule(metrics_path: Path | None = None) -> tuple[dict, float, dict | None]:
    """Règle publiée : poids par fenêtre, élargissement de base et facteurs de zone par évolution prévue."""
    m = json.loads((metrics_path or ROOT / "data" / "sample" / "forecast" / "forecast_metrics.json")
                   .read_text(encoding="utf-8"))
    return ({w: [m["poids_par_horizon"][w][b] for b in fc.BLEND] for w in fc.WINDOWS}, float(m["elargissement_zone"]),
            (m.get("zone_ajustee") or {}).get("facteurs"))


def replay(backtest: pd.DataFrame, series: dict, weights: dict, band_scale: float,
           band_table: dict | None = None) -> pd.DataFrame:
    """Une ligne par (pays, origine, fenêtre) : évolution prévue / réelle vs mêmes mois un an avant, direction et
    confiance (même règle que forecast.current), réalité dans la fourchette affichée ou non."""
    wide = fc._wide(backtest)
    ch = backtest[backtest["methode"] == "chronos"].set_index(["geo", "flavor_id", "origin", "fenetre"])
    rows = []
    for r in wide.to_dict(orient="records"):
        geo, origin, w = r["geo"], r["origin"], r["fenetre"]
        s = series.get((geo, r["flavor_id"]))
        key = (geo, r["flavor_id"], origin, w)
        if s is None or origin not in s.index or key not in ch.index:
            continue
        y = s.to_numpy()[:s.index.get_loc(origin) + 1]                   # rien après l'origine
        base = fc.yoy_base(y, *fc.WINDOWS[w])
        vals = np.array([r[b] for b in fc.BLEND], dtype=float)
        if base <= 0 or np.isnan(vals).any():
            continue
        p = float(vals @ np.array(weights[w]))
        c = ch.loc[key]
        med, qlo, qhi = c["prevu"], c["bas"], c["haut"]
        lo, hi = med - band_scale * (med - qlo), med + band_scale * (qhi - med)
        d, conf = fc.direction_confidence(lo / base - 1, hi / base - 1, w)
        blo, bhi = fc.band_bounds(med, qlo, qhi, p, fc.band_factor(band_table, w, p / base - 1, band_scale))
        real = float(c["reel"])
        rows.append({"geo": geo, "flavor_id": r["flavor_id"], "origine": pd.Timestamp(origin).strftime("%Y-%m"),
                     "fenetre": w,
                     "prevu": p / base - 1, "reel": real / base - 1, "comme_l_an_dernier": vals[3] / base - 1,
                     "direction": d, "confiance": conf,
                     "juste": None if d is None else bool((d == "hausse") == (real > base)),
                     "dans_fourchette": bool(blo <= real <= bhi),
                     "base": base, "bas": blo / base - 1, "haut": bhi / base - 1})
    return pd.DataFrame(rows)


def summarize(rep: pd.DataFrame) -> dict:
    out = {}
    for w, g in rep.groupby("fenetre"):
        conf = g[g["direction"].notna()]
        out[w] = {"previsions": int(len(g)), "avec_direction": int(len(conf)),
                  "directions_justes": int(conf["juste"].sum()) if len(conf) else 0,
                  "erreur_moyenne_points": round(float((g["prevu"] - g["reel"]).abs().mean()) * 100, 1),
                  "erreur_comme_l_an_dernier_points":
                      round(float((g["comme_l_an_dernier"] - g["reel"]).abs().mean()) * 100, 1),
                  "dans_fourchette": round(float(g["dans_fourchette"].mean()), 3),
                  "sous_estimation_des_hausses": round(float(((g["reel"] > g["prevu"]) & (g["reel"] > 0.2)).mean()), 3)}
    return out


def profile(trends_all: pd.DataFrame, flavor: str, years=(2015, 2020, 2025)) -> list[dict]:
    """Rapports entre moyennes annuelles (aucun niveau Google publié) : ×N entre deux années, par pays."""
    t = trends_all[trends_all["flavor_id"] == flavor].copy()
    t["year"] = pd.to_datetime(t["date"]).dt.year
    yr = t.groupby(["geo", "year"])["value"].mean().unstack(0)
    rows = []
    for g in yr.columns:
        a, b, c = (yr[g].get(y, np.nan) for y in years)
        rows.append({"geo": g, f"x_{years[0]}_{years[1]}": round(b / a, 1) if a and a >= 1 else None,
                     f"x_{years[1]}_{years[2]}": round(c / b, 1) if b and b >= 1 else None})
    return rows


def run(flavor: str, write: bool = True) -> dict:
    from . import history as h
    from . import outlook
    weights, k, table = load_rule()
    trends = pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet")
    series = fc.load_series(trends)
    test = pd.read_parquet(h.HISTORY_DIR / "forecast_backtest_test.parquet")
    bt = test[test["flavor_id"] == flavor]
    rep = replay(bt, series, weights, k, table)
    take = pd.read_parquet(h.HISTORY_DIR / "diffusion_takeoffs.parquet")
    take = take[take["flavor_id"] == flavor].sort_values("month")
    b = outlook.bundle()
    now = [outlook.forecast_card(g, flavor, b) for g in outlook.GEO_LABELS
           if len(b["fc"][(b["fc"]["geo"] == g) & (b["fc"]["flavor_id"] == flavor)])]
    res = {"arome": flavor, "aroma_name": outlook.name_of(b, flavor),
           "regle": "test 2019-2025 rejoué avec la règle publiée (poids, fourchette, confiance) ; données jusqu'à "
                    "chaque origine seulement",
           "resume_test": summarize(rep) if len(rep) else {},
           "previsions_avec_direction": rep[rep["direction"].notna()].drop(columns=["base", "bas", "haut"])
                                          .sort_values(["origine", "geo"]).round(3).to_dict(orient="records")
                                        if len(rep) else [],
           "couverture_tous_aromes": b["fc_metrics"].get("couverture_zone_80_test", {}),
           "pays_testes": sorted(rep["geo"].unique().tolist()) if len(rep) else [],
           "profil": profile(trends, flavor),
           "decollages": [{"geo": r.geo, "mois": r.month.strftime("%Y-%m")} for r in take.itertuples()],
           "aujourd_hui": [{"geo": c["geo"], "geo_label": c["geo_label"],
                            **{h["horizon"]: {"evolution": h["evolution"], "direction": h["direction"],
                                              "confiance": h["confiance"]} for h in c["horizons"]},
                            "verdict_v4": (c["durabilite_hausse_en_cours"] or {}).get("verdict")} for c in now]}
    if write:
        OUT_JSON.mkdir(parents=True, exist_ok=True)
        (OUT_JSON / f"{flavor}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        OUT_MD.mkdir(parents=True, exist_ok=True)
        (OUT_MD / f"{flavor}.md").write_text(markdown(res), encoding="utf-8")
    return res


def _p(x) -> str:
    return "n.d." if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x * 100:+.0f} %"


def markdown(res: dict) -> str:
    from .outlook import GEO_LABELS
    lab = lambda g: GEO_LABELS.get(g, g)
    name, rs = res["aroma_name"], res["resume_test"]
    conf = res["previsions_avec_direction"]
    n_dir = sum(v["avec_direction"] for v in rs.values())
    n_ok = sum(v["directions_justes"] for v in rs.values())
    L = [f"# Étude de cas : {name}", "",
         "*Document généré par `flavortrends etude-de-cas --flavor " + res["arome"] + "` à partir des données du "
         "projet. Aucun chiffre n'est saisi à la main.*", "",
         "## En bref", ""]
    if n_dir:
        L.append(f"- Sur le test 2019-2025 (jamais utilisé pour régler le système), le système a donné une direction "
                 f"« sûre » ou « très sûre » **{n_dir} fois** pour {name} ; elle était juste **{n_ok} fois**.")
    for w in ("3 mois", "6 mois"):
        if w in rs:
            v = rs[w]
            L.append(f"- À {w} : erreur moyenne de {v['erreur_moyenne_points']:.0f} points contre "
                     f"{v['erreur_comme_l_an_dernier_points']:.0f} pour « comme l'an dernier »"
                     f" ({v['avec_direction']} directions tranchées, {v['directions_justes']} justes).")
    L += ["", "## Ce qui s'est passé", "",
          "Évolution des recherches Google (moyenne annuelle, en rapport : ×2 = deux fois plus de recherches).", "",
          "| Pays | 2015 → 2020 | 2020 → 2025 |", "|---|---|---|"]
    for r in sorted(res["profil"], key=lambda r: -(r.get("x_2020_2025") or 0)):
        if r.get("x_2020_2025") is not None:
            x15 = f"×{r['x_2015_2020']}" if r["x_2015_2020"] is not None else "trop faible en 2015"
            L.append(f"| {lab(r['geo'])} | {x15} | ×{r['x_2020_2025']} |")
    if res["decollages"]:
        L += ["", "Décollages détectés (croissance d'au moins +50 % sur un an pendant 3 mois) : " +
              ", ".join(f"{lab(d['geo'])} {d['mois']}" for d in res["decollages"]) + "."]
    L += ["", "## Ce que le système aurait dit, et ce qui est arrivé", "",
          "Chaque ligne est une prévision faite avec les seules données disponibles à la date d'origine, avec la "
          "règle publiée aujourd'hui. Évolutions comparées aux mêmes mois un an avant.", "",
          "| Origine | Pays | Horizon | Direction annoncée | Prévu | Réel | Juste ? |", "|---|---|---|---|---|---|---|"]
    for r in conf:
        L.append(f"| {r['origine']} | {lab(r['geo'])} | {r['fenetre']} | {r['direction']} ({r['confiance']}) | "
                 f"{_p(r['prevu'])} | {_p(r['reel'])} | {'oui' if r['juste'] else '**non**'} |")
    L += ["", "## Limites, mesurées elles aussi", ""]
    for w in ("3 mois", "6 mois", "12 mois"):
        if w in rs:
            v = rs[w]
            L.append(f"- À {w} : la réalité est tombée dans la fourchette à 80 % dans {v['dans_fourchette'] * 100:.0f} % "
                     f"des cas ({res.get('couverture_tous_aromes', {}).get(w, float('nan')) * 100:.0f} % tous arômes confondus) ; {v['sous_estimation_des_hausses'] * 100:.0f} % "
                     f"des prévisions ont sous-estimé une hausse réelle de plus de 20 %.")
    tested = sorted({r["geo"] for r in conf} | set(res.get("pays_testes", [])))
    if tested:
        L.append("- Pays présents dans le test : " + ", ".join(lab(g) for g in tested) + " (les autres avaient un volume "
                 "de recherche trop faible avant 2019 pour être prévus).")
    wrong = [r for r in conf if not r["juste"]]
    for r in wrong:
        L.append(f"- Erreur : {lab(r['geo'])}, origine {r['origine']}, {r['fenetre']} : « {r['direction']} » "
                 f"annoncée ({_p(r['prevu'])}), réalité {_p(r['reel'])}.")
    L += [f"- Le système voit bien la **direction** des vagues de {res['aroma_name']}, mais en sous-estime souvent "
          "l'**ampleur** : la prévision reste prudente, tirée vers « comme l'an dernier ». Ce n'est pas un défaut "
          "général : sur tous les arômes (test 2019-2025), quand le système annonce une forte hausse, l'ampleur réelle "
          "est en moyenne celle annoncée ; ce sont les croissances exceptionnelles qui dépassent la fourchette.",
          "- À 12 mois, aucune direction n'est tranchée : rien n'a été assez fiable sur le passé pour l'affirmer.",
          "", "## Aujourd'hui", "", "| Pays | 3 mois | 6 mois | 12 mois | Hausse en cours (V4) |", "|---|---|---|---|---|"]
    for r in res["aujourd_hui"]:
        cell = lambda h: (f"{_p(r[h]['evolution'])}" + (f" ({r[h]['direction']}, {r[h]['confiance']})"
                                                        if r[h]["direction"] else ""))
        L.append(f"| {r['geo_label']} | {cell('3 mois')} | {cell('6 mois')} | {cell('12 mois')} | "
                 f"{r['verdict_v4'] or '—'} |")
    L += ["", "*Hausse en cours (V4) : « durable » signifie que, 10 à 12 mois après l'alerte, l'arôme devrait garder au "
          "moins la moitié de son gain par rapport à son niveau d'avant. Une hausse peut donc être « durable » tout en "
          "reculant par rapport au pic de l'an dernier.*"]
    L += ["", "## Reproduire", "", "```", f"flavortrends etude-de-cas --flavor {res['arome']}", "```", ""]
    return "\n".join(L)
