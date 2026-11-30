"""Qualité des données historiques : contrôles de cohérence, table unique « arôme x pays x mois », fiche qualité.

1. Contrôles automatiques (chiffres réels, recalculés à chaque lancement) :
   - Google Trends : la série hebdomadaire (5 ans) et la série mensuelle (depuis 2004) d'un même arôme et d'un
     même pays viennent de deux requêtes différentes ; sur leurs 5 années communes, elles doivent se ressembler ;
   - Google Trends vs Wikipédia : deux sources indépendantes de l'attention ; on mesure leur accord.
2. Table unique (data/history/panel_monthly.parquet) : une ligne par (pays, arôme, mois), une colonne par signal.
   C'est l'entrée du modèle V3 et des exports Orange.
3. Fiche qualité (data/history/FICHE_QUALITE.md) : couverture, contrôles, biais connus, licences.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from . import history as h
from . import launches as la
from . import trade

PANEL = h.HISTORY_DIR / "panel_monthly.parquet"
CARD = h.HISTORY_DIR / "FICHE_QUALITE.md"
# Pays -> langue Wikipédia la plus représentative (approximation : une langue n'est pas un pays)
WIKI_LANG = {"WORLD": "en", "FR": "fr", "GB": "en", "DE": "de", "ES": "es", "IT": "it", "CH": "de", "US": "en",
             "CA": "en", "BR": "pt", "MX": "es", "JP": "ja", "KR": "ko", "IN": "hi", "TH": "th", "AU": "en"}


def _monthly(df: pd.DataFrame, date_col: str, value_col: str, keys: list[str], how: str = "mean") -> pd.DataFrame:
    d = df[keys + [date_col, value_col]].copy()
    d["month"] = pd.to_datetime(d[date_col]).dt.to_period("M").dt.to_timestamp()
    return d.groupby(keys + ["month"], as_index=False)[value_col].agg(how)


def trends_consistency(t5: pd.DataFrame, tall: pd.DataFrame, min_level: float = 2.0) -> pd.DataFrame:
    """Corrélation, par (pays, arôme), entre la série mensuelle « 5 ans » (moyenne des semaines) et la série
    « depuis 2004 » sur leur période commune."""
    m5 = _monthly(t5, "date", "value", ["geo", "flavor_id"]).rename(columns={"value": "v5"})
    ma = tall[["geo", "flavor_id", "date", "value"]].rename(columns={"date": "month", "value": "va"})
    j = m5.merge(ma, on=["geo", "flavor_id", "month"])
    rows = []
    for (g, f), sub in j.groupby(["geo", "flavor_id"]):
        if len(sub) < 24 or sub["v5"].mean() < min_level or sub["v5"].std() == 0 or sub["va"].std() == 0:
            continue
        rows.append({"geo": g, "flavor_id": f, "months": len(sub), "r": float(np.corrcoef(sub["v5"], sub["va"])[0, 1])})
    return pd.DataFrame(rows)


def suspicious_batches(raw_dir: Path | None = None, threshold: float = 0.5) -> pd.DataFrame:
    """Requêtes Google Trends dont la série « depuis 2004 » ne ressemble pas à la série « 5 ans » des mêmes arômes
    (corrélation médiane < threshold). Cas réel du 17/11/2026 : 14 requêtes « monde » avaient reçu un profil
    australien (pic de la fraise en septembre). À supprimer puis recollecter."""
    raw_dir = raw_dir or h.HISTORY_DIR / "trends_raw"
    rows = []
    for p5 in raw_dir.glob("*/5y_*.parquet"):
        pa = p5.with_name(p5.name.replace("5y_", "all_"))
        if not pa.exists():
            continue
        a, b = pd.read_parquet(p5), pd.read_parquet(pa)
        if a.empty or b.empty:
            continue
        a = a.assign(month=a["date"].dt.to_period("M").dt.to_timestamp()).groupby(["flavor_id", "month"])["value"].mean()
        j = a.reset_index().merge(b.rename(columns={"date": "month"})[["flavor_id", "month", "value"]],
                                  on=["flavor_id", "month"], suffixes=("_5", "_a"))
        rs = [np.corrcoef(g["value_5"], g["value_a"])[0, 1] for _, g in j.groupby("flavor_id")
              if g["value_5"].std() > 0 and g["value_a"].std() > 0 and g["value_5"].mean() >= 2]
        if rs:
            rows.append({"geo": p5.parent.name, "batch": p5.name.replace("5y_", "").replace(".parquet", ""),
                         "r_median": float(np.median(rs)), "aromes": len(rs)})
    df = pd.DataFrame(rows, columns=["geo", "batch", "r_median", "aromes"])
    return df[df["r_median"] < threshold].sort_values("r_median")


def wiki_share_monthly(wiki: pd.DataFrame) -> pd.DataFrame:
    """Part mensuelle de chaque arôme dans les vues de nos arômes, par langue (corrige la baisse générale de Wikipédia)."""
    m = _monthly(wiki[wiki["days"] == 7], "week", "views", ["lang", "flavor_id"], how="sum")
    tot = m.groupby(["lang", "month"])["views"].transform("sum")
    m["wiki_share"] = m["views"] / tot * 1000
    return m.drop(columns="views")


def trends_vs_wiki(t5: pd.DataFrame, wiki_m: pd.DataFrame, min_level: float = 5.0) -> pd.DataFrame:
    """Accord entre Google Trends (pays) et Wikipédia (langue du pays) : corrélation des croissances sur 12 mois."""
    m5 = _monthly(t5, "date", "value", ["geo", "flavor_id"])
    rows = []
    for (g, f), sub in m5.groupby(["geo", "flavor_id"]):
        lang = WIKI_LANG.get(g)
        w = wiki_m[(wiki_m["lang"] == lang) & (wiki_m["flavor_id"] == f)].set_index("month")["wiki_share"]
        s = sub.set_index("month")["value"]
        if s.mean() < min_level or w.empty:
            continue
        gs = np.log((s.rolling(3).mean() + 1) / (s.rolling(3).mean().shift(12) + 1))
        gw = np.log((w.rolling(3).mean() + 1e-3) / (w.rolling(3).mean().shift(12) + 1e-3))
        x = pd.concat([gs, gw], axis=1, join="inner").dropna()
        if len(x) >= 24 and x.iloc[:, 0].std() > 0 and x.iloc[:, 1].std() > 0:
            rows.append({"geo": g, "lang": lang, "flavor_id": f, "r": float(np.corrcoef(x.iloc[:, 0], x.iloc[:, 1])[0, 1])})
    return pd.DataFrame(rows)


def build_panel(t5: pd.DataFrame, tall: pd.DataFrame, wiki: pd.DataFrame, counts: pd.DataFrame | None,
                totals: pd.DataFrame | None, comtrade: pd.DataFrame | None) -> pd.DataFrame:
    """Table unique : une ligne par (pays, arôme, mois), colonnes = signaux (NaN = pas de donnée)."""
    p = tall[["geo", "flavor_id", "date", "value"]].rename(columns={"date": "month", "value": "search_monthly"})
    m5 = _monthly(t5, "date", "value", ["geo", "flavor_id"]).rename(columns={"value": "search_weekly_avg"})
    p = p.merge(m5, on=["geo", "flavor_id", "month"], how="outer")
    wm = wiki_share_monthly(wiki)
    lang_map = pd.DataFrame({"geo": list(WIKI_LANG), "lang": list(WIKI_LANG.values())})
    p = p.merge(lang_map, on="geo", how="left").merge(wm, on=["lang", "flavor_id", "month"], how="left")
    if counts is not None and totals is not None:
        rows = []
        off = counts[counts["source"] == "off"]
        for (c, f), _ in off.groupby(["country", "flavor_id"]):
            s = la.share_series(counts, totals, "off", c, f).rename("launch_share").reset_index()
            s["geo"], s["flavor_id"] = ("WORLD" if c == "ALL" else c), f
            rows.append(s)
        if rows:
            p = p.merge(pd.concat(rows, ignore_index=True), on=["geo", "flavor_id", "month"], how="left")
    if comtrade is not None:
        tr = trade.flavor_series(comtrade, flow="M", measure="kg").rename(columns={"country": "geo", "value": "imports_kg"})
        # Total « monde » seulement pour les mois où TOUS les pays ont déclaré (Comtrade publie avec retard :
        # sinon les derniers mois chutent artificiellement, ex. 2 pays sur 15 en septembre 2026)
        n_rep = comtrade.groupby("month")["country"].nunique()
        complete = n_rep.index[n_rep == comtrade["country"].nunique()]
        world = (tr[tr["month"].isin(complete)].groupby(["flavor_id", "month"], as_index=False)["imports_kg"].sum()
                 .assign(geo="WORLD"))
        p = p.merge(pd.concat([tr, world], ignore_index=True), on=["geo", "flavor_id", "month"], how="left")
    return p.sort_values(["geo", "flavor_id", "month"]).reset_index(drop=True)


def load_all() -> dict:
    d = {"t5": pd.read_parquet(h.HISTORY_DIR / "trends_5y.parquet"),
         "tall": pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet"),
         "wiki": pd.read_parquet(h.HISTORY_DIR / "wikipedia_weekly.parquet"),
         "counts": pd.read_parquet(la.OUT_COUNTS) if la.OUT_COUNTS.exists() else None,
         "totals": pd.read_parquet(la.OUT_TOTALS) if la.OUT_TOTALS.exists() else None,
         "comtrade": pd.read_parquet(trade.OUT) if trade.OUT.exists() else None}
    return d


def _n(x) -> str:
    """1234567 -> « 1 234 567 »."""
    return f"{int(x):,}".replace(",", " ")


def _pct(x: float) -> str:
    return f"{x * 100:.0f} %"


def data_card(d: dict, cons: pd.DataFrame, agree: pd.DataFrame, panel: pd.DataFrame, extra: dict | None = None) -> str:
    """Fiche qualité en Markdown, avec les chiffres réels du moment."""
    t5, tall, wiki = d["t5"], d["tall"], d["wiki"]
    cov5 = h.coverage(t5)
    lines = [
        "# Fiche qualité des données historiques",
        "",
        f"Générée automatiquement le {date.today().isoformat()} par `flavortrends history report` : tous les chiffres "
        "ci-dessous sont recalculés à partir des fichiers de `data/history/`.",
        "",
        "## 1. Sources et couverture",
        "",
        "| Source | Ce qui est mesuré | Couverture | Période | Licence / publication |",
        "|---|---|---|---|---|",
        f"| Google Trends (pytrends, non officiel) | intérêt de recherche 0-100, relatif à chaque requête de 5 arômes | "
        f"{t5['geo'].nunique()} zones, {t5['flavor_id'].nunique()} arômes | hebdo {t5['date'].min():%Y-%m} → "
        f"{t5['date'].max():%Y-%m} ; mensuel {tall['date'].min():%Y-%m} → {tall['date'].max():%Y-%m} | "
        "conditions Google : valeurs brutes NON publiées, seulement nos indicateurs |",
        f"| Wikipédia (API Pageviews) | vues hebdomadaires des articles (robots exclus, pics isolés plafonnés) | "
        f"{wiki['lang'].nunique()} langues, {wiki['flavor_id'].nunique()} arômes, {wiki.groupby(['lang', 'flavor_id']).ngroups} articles | "
        f"{wiki['week'].min():%Y-%m} → {wiki['week'].max():%Y-%m} | CC0, publiable |",
    ]
    if d["counts"] is not None:
        t = d["totals"]
        tot = t[t["country"] == "ALL"].groupby("source")["n_total"].sum()
        lines.append(f"| Open Food Facts (export complet) | nouveaux produits dont le NOM cite l'arôme, part pour 1 000 | "
                     f"{_n(tot.get('off', 0))} produits, 15 pays + monde | 2012 → aujourd'hui (fiable dès 2014) | "
                     "ODbL : publiable en citant Open Food Facts |")
        lines.append(f"| USDA FoodData Central (Branded Foods) | idem, États-Unis, 1re apparition de chaque code-barres | "
                     f"{_n(tot.get('usda', 0))} produits | fiable 2020 → 2023 seulement | domaine public |")
    if d["comtrade"] is not None:
        ct = d["comtrade"]
        lines.append(f"| UN Comtrade | importations / exportations mensuelles (kg, USD) | {ct['country'].nunique()} pays, "
                     f"{len(trade.HS_CODES)} arômes avec code douanier | {ct['month'].min():%Y-%m} → {ct['month'].max():%Y-%m} | "
                     "redistribution brute interdite : non publié |")
    lines += ["", "Couverture Google Trends 5 ans (arômes exploitables = niveau moyen ≥ 5/100 sur la dernière année) :", "",
              "| Zone | " + " | ".join(cov5["geo"]) + " |", "|---|" + "---|" * len(cov5),
              "| Exploitables | " + " | ".join(str(x) for x in cov5["exploitables"]) + " |", ""]
    lines += [
        "## 2. Contrôles automatiques",
        "",
        f"- **Google Trends, deux requêtes pour la même série** (hebdo 5 ans vs mensuel depuis 2004, sur {len(cons)} "
        f"couples pays x arôme) : corrélation médiane **{cons['r'].median():.2f}** ; {_pct((cons['r'] >= 0.7).mean())} "
        f"des couples ≥ 0,7 ; {_pct((cons['r'] < 0.3).mean())} < 0,3 (séries peu recherchées, bruit d'arrondi de Google).",
        f"- **Google Trends vs Wikipédia** (deux sources indépendantes, croissances sur 12 mois, {len(agree)} couples) : "
        f"corrélation médiane **{agree['r'].median():.2f}** ; {_pct((agree['r'] > 0).mean())} des couples vont dans le même sens. "
        "Accord faible à modéré : les deux mesurent l'attention, mais pas la même (recherche d'achat vs curiosité).",
        f"- **Pics artificiels Wikipédia** : {_pct(wiki['clipped'].sum() / (wiki['views'].sum() + wiki['clipped'].sum()))} "
        f"des vues retirées (jours > 5 x la médiane des 29 jours autour).",
    ]
    if d["totals"] is not None:
        nb = {c: len(la.bulk_months(d["totals"], "off", c)) for c in ("ALL", "FR", "US", "DE")}
        lines.append("- **Imports massifs Open Food Facts** (mois > 3 x la médiane des 12 mois précédents, exclus) : "
                     + ", ".join(f"{k} {v} mois" for k, v in nb.items()) + ".")
    sus = suspicious_batches()
    lines.append("- **Requêtes suspectes** (série depuis 2004 ≠ série 5 ans pour les mêmes arômes, r médian < 0,5) : "
                 + (", ".join(f"{r.geo}/{r.batch} ({r.r_median:.2f})" for r in sus.itertuples()) if len(sus) else
                    "aucune") + ". Le 17/11/2026, 14 requêtes « monde » avaient reçu des données australiennes : "
                 "détectées par ce contrôle, supprimées et recollectées.")
    worst = cons.sort_values("r").head(5)
    lines += ["", "Couples les moins cohérents (à surveiller) : " +
              ", ".join(f"{r.geo}/{r.flavor_id} ({r.r:.2f})" for r in worst.itertuples()) + ".", ""]
    lines += [
        "## 3. Table unique `panel_monthly.parquet`",
        "",
        f"{_n(len(panel))} lignes (pays x arôme x mois), {panel['geo'].nunique()} zones, {panel['flavor_id'].nunique()} arômes. "
        "Colonnes : `search_monthly` (Google Trends mensuel), `search_weekly_avg` (moyenne mensuelle de l'hebdo), "
        "`wiki_share` (part des vues, pour 1 000, langue du pays), `launch_share` (part des nouveaux produits Open Food "
        "Facts, 12 mois glissants, pour 1 000), `imports_kg` (Comtrade). Non publiée (contient Google Trends et Comtrade).",
        "",
        "Remplissage des colonnes (part des lignes non vides) : " + ", ".join(
            f"`{c}` {_pct(panel[c].notna().mean())}" for c in
            ("search_monthly", "search_weekly_avg", "wiki_share", "launch_share", "imports_kg") if c in panel) + ".",
        "",
        "## 4. Biais et limites connus",
        "",
        "| Limite | Effet | Ce qu'on fait |",
        "|---|---|---|",
        "| Google Trends compare 5 arômes par requête (0-100 relatif) | niveaux non comparables entre groupes | "
        "on n'utilise que la FORME (croissances, ratios), groupes d'arômes de popularité voisine |",
        "| Google Trends arrondit à l'entier | arômes peu recherchés = beaucoup de 0 et de 1 | seuil « exploitable » ≥ 5/100 |",
        "| pytrends n'est pas officiel | Google bloque parfois (429) | reprise automatique, une requête toutes les 12 s |",
        "| Wikipédia : une langue n'est pas un pays (l'espagnol couvre l'Espagne et le Mexique) | signal approximatif par pays | "
        "Wikipédia sert de 2e source d'attention, pas de mesure par pays |",
        "| Wikipédia baisse partout (résumés IA des moteurs) | fausses baisses | part de chaque arôme dans nos 102 arômes |",
        "| Liens Wikidata approximatifs (pomme verte = pomme, sésame noir = sésame…) | signal plus large que l'arôme | "
        "documenté ; sujets Google corrigés à la main dans `taxonomy/entity_overrides.csv` |",
        "| Open Food Facts : date d'ajout dans la base, pas date de lancement ; contributions inégales selon les pays | "
        "à-coups | imports massifs exclus, part sur 12 mois glissants |",
        "| USDA : chaque produit republié à chaque mise à jour ; presque plus d'ajouts après 2023 | doublons, série courte | "
        "1re apparition du code-barres ; utilisé seulement 2020-2023 |",
        "| Comtrade : codes douaniers partagés (citron + citron vert, tout le thé vert pour le matcha) | signal mélangé | "
        "documenté dans `trade.py` |",
        "| Pas d'historique des réseaux sociaux (TikTok, Instagram) | le moteur de nombreux buzz manque | "
        "Reddit testé (archive Arctic Shift) : recherches trop lentes (délai dépassé dès 2024), abandonné |",
        "",
    ]
    for k, v in (extra or {}).items():
        lines.append(f"- {k} : {v}")
    return "\n".join(lines) + "\n"


def report(write: bool = True) -> dict:
    d = load_all()
    cons = trends_consistency(d["t5"], d["tall"])
    wm = wiki_share_monthly(d["wiki"])
    agree = trends_vs_wiki(d["t5"], wm)
    panel = build_panel(d["t5"], d["tall"], d["wiki"], d["counts"], d["totals"], d["comtrade"])
    card = data_card(d, cons, agree, panel)
    if write:
        panel.to_parquet(PANEL, index=False)
        CARD.write_text(card, encoding="utf-8")
    return {"consistency": cons, "agreement": agree, "panel": panel, "card": card}
