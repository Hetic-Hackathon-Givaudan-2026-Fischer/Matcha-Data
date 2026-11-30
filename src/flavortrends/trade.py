"""Commerce international (UN Comtrade) : importations et exportations mensuelles par pays depuis 2010.

Pourquoi : les recherches et les vues mesurent l'ATTENTION. Le commerce mesure l'ÉCONOMIE réelle : quand les
importations de thé vert du Royaume-Uni ou de vanille des États-Unis montent pendant des années, des industriels
achètent vraiment la matière. C'est un signal de durabilité.

Limites (à dire) :
- seuls les arômes qui ont un code douanier précis sont couverts (≈ 45 sur 102) ;
- certains codes regroupent plusieurs produits : 0902.10/20 = TOUT le thé vert (pas seulement le matcha),
  0805.50 = citrons ET citrons verts, 0804.50 = mangues ET goyaves ; l'arôme hérite alors du signal commun ;
- valeurs en dollars courants (inflation, change) : on utilise surtout le poids (kg) et des croissances.

Licence : données UN Comtrade, redistribution brute non autorisée -> data/history/comtrade* dans .gitignore ;
on publie uniquement nos indicateurs calculés.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Callable, Iterable

import pandas as pd

from .config import ROOT
from .http import HttpClient

log = logging.getLogger(__name__)

API = "https://comtradeapi.un.org/data/v1/get/C/M/HS"
OUT = ROOT / "data" / "history" / "comtrade_monthly.parquet"
# Pays déclarants (codes M49 de Comtrade) = les 15 pays suivis dans Google Trends
REPORTERS = {"FR": 251, "GB": 826, "DE": 276, "ES": 724, "IT": 380, "CH": 757, "US": 842, "CA": 124, "BR": 76,
             "MX": 484, "JP": 392, "KR": 410, "IN": 699, "TH": 764, "AU": 36}
# Arôme -> codes SH à 6 chiffres (nomenclature 2012 et suivantes)
HS_CODES: dict[str, list[str]] = {
    "matcha": ["090210", "090220"], "coffee": ["090111", "090112", "090121", "090122"],
    "vanilla": ["090510", "090520"], "cinnamon": ["090611", "090619", "090620"],
    "cardamom": ["090831", "090832"], "saffron": ["091020"], "turmeric": ["091030"],
    "ginger": ["091011", "091012"], "black_pepper": ["090411", "090412"], "chili": ["090421", "090422"],
    "coriander": ["090921", "090922"], "chocolate": ["180631", "180632", "180690"],
    "honey": ["040900"], "maple": ["170220"], "coconut": ["080111", "080112", "080119"],
    "almond": ["080211", "080212"], "hazelnut": ["080221", "080222"], "pistachio": ["080251", "080252"],
    "mango": ["080450"], "guava": ["080450"], "lemon": ["080550"], "lime": ["080550"],
    "grapefruit": ["080540"], "pineapple": ["080430"], "banana": ["080390"], "kiwi": ["081050"],
    "strawberry": ["081010"], "raspberry": ["081020"], "blackcurrant": ["081030"],
    "blueberry": ["081040"], "cranberry": ["081040"], "cherry": ["080921", "080929"],
    "peach": ["080930"], "apricot": ["080910"], "pear": ["080830"], "green_apple": ["080810"],
    "watermelon": ["080711"], "melon": ["080719"], "fig": ["080420"], "cucumber": ["070700"],
    "black_sesame": ["120740"], "nori": ["121221"], "peanut_butter": ["200811"],
    "mint": ["330124", "330125"], "orange_blossom": ["330112"], "sriracha": ["210390"],
}
SHARED = {"080450": "mangues et goyaves", "080550": "citrons et citrons verts", "081040": "myrtilles et canneberges",
          "090210": "tout le thé vert", "210390": "toutes les sauces et condiments", "330112": "huile essentielle d'orange",
          "120740": "tout le sésame", "080810": "toutes les pommes"}
FLOWS = ("M", "X")      # importations (demande du pays) et exportations


def all_codes() -> list[str]:
    return sorted({c for codes in HS_CODES.values() for c in codes})


def collect(http: HttpClient, key: str, years: Iterable[int], reporters: dict[str, int] = REPORTERS,
            on_progress: Callable[[str], None] | None = None) -> pd.DataFrame:
    """Une requête par année : 12 mois x 15 pays x ~70 codes x 2 flux (< 100 000 lignes, limite gratuite)."""
    frames = []
    codes = ",".join(all_codes())
    iso = {v: k for k, v in reporters.items()}
    for y in years:
        periods = ",".join(f"{y}{m:02d}" for m in range(1, 13))
        resp = http.get(API, headers={"Ocp-Apim-Subscription-Key": key}, params={
            "reporterCode": ",".join(str(c) for c in reporters.values()), "period": periods, "cmdCode": codes,
            "flowCode": ",".join(FLOWS), "partnerCode": "0", "partner2Code": "0", "customsCode": "C00",
            "motCode": "0", "includeDesc": "false"})
        j = resp.json()
        if j.get("error"):
            raise RuntimeError(f"Comtrade {y} : {j['error']}")
        rows = j.get("data") or []
        if len(rows) >= 100_000:
            log.warning("[comtrade] %s : limite de 100 000 lignes atteinte, données tronquées", y)
        if rows:
            d = pd.DataFrame(rows)
            d = pd.DataFrame({
                "country": d["reporterCode"].map(iso), "month": pd.to_datetime(d["period"].astype(str), format="%Y%m"),
                "hs": d["cmdCode"].astype(str), "flow": d["flowCode"],
                "kg": pd.to_numeric(d["netWgt"], errors="coerce"),
                "usd": pd.to_numeric(d["primaryValue"], errors="coerce")})
            frames.append(d)
        if on_progress:
            on_progress(f"{y} : {len(rows)} lignes")
    if not frames:
        return pd.DataFrame(columns=["country", "month", "hs", "flow", "kg", "usd"])
    df = pd.concat(frames, ignore_index=True)
    return df.drop_duplicates(["country", "month", "hs", "flow"]).sort_values(["country", "hs", "flow", "month"])


def flavor_series(df: pd.DataFrame, flow: str = "M", measure: str = "usd") -> pd.DataFrame:
    """Série mensuelle par (pays, arôme) : somme des codes de l'arôme. Colonnes : country, flavor_id, month, value."""
    sub = df[df["flow"] == flow]
    out = []
    for fid, codes in HS_CODES.items():
        part = sub[sub["hs"].isin(codes)]
        if part.empty:
            continue
        g = part.groupby(["country", "month"], as_index=False)[measure].sum(min_count=1)
        g["flavor_id"] = fid
        out.append(g.rename(columns={measure: "value"}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["country", "month", "value", "flavor_id"])


def growth_table(series: pd.DataFrame, ref: date | None = None) -> pd.DataFrame:
    """Croissance sur 12 mois glissants (12 derniers mois connus vs les 12 d'avant), par pays et arôme."""
    rows = []
    for (c, fid), g in series.groupby(["country", "flavor_id"]):
        s = g.set_index("month")["value"].sort_index()
        last = s.index.max() if ref is None else pd.Timestamp(ref)
        cur = s[(s.index > last - pd.DateOffset(months=12)) & (s.index <= last)]
        prev = s[(s.index > last - pd.DateOffset(months=24)) & (s.index <= last - pd.DateOffset(months=12))]
        if len(cur) >= 10 and len(prev) >= 10 and prev.sum() > 0:
            rows.append({"country": c, "flavor_id": fid, "last_month": last, "growth_12m": cur.sum() / prev.sum() - 1})
    return pd.DataFrame(rows)
