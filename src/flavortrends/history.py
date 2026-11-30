"""Historique long multi-pays, stocké en fichiers Parquet locaux (data/history/), pas dans Supabase.

Pourquoi des fichiers : la base Supabase gratuite est limitée à 500 Mo (déjà ~300 Mo utilisés). Dix ans
de Wikipédia sur 10 langues et Google Trends sur 16 zones ne tiendraient pas. En Parquet, ça pèse quelques Mo
et les calculs (backtest, prévision) sont plus rapides.

Trois étapes, toutes gratuites :
1. entités : chaque arôme est relié à son élément Wikidata, qui donne
   - le titre de l'article dans chaque langue (抹茶, 말차, Matcha…) ;
   - l'identifiant « sujet » Google (/m/…), le même dans tous les pays : Google Trends compte alors toutes
     les recherches liées au sujet, quelle que soit la langue tapée ;
2. Wikipédia : vues quotidiennes depuis juillet 2015 (début de l'API), agrégées par semaine ;
3. Google Trends (pytrends, non officiel) : 16 zones, deux périodes
   - « 5y »  : 5 ans, une valeur par semaine ;
   - « all » : depuis 2004, une valeur par mois (pour tester les prévisions sur le passé, ex. le matcha).
   Arômes groupés par 5 de popularité voisine (d'après Wikipédia dans la langue du pays), pour que les arômes
   de niche ne soient pas écrasés à 0 par un arôme très recherché. Chaque requête est enregistrée dans son
   propre fichier : si Google bloque (erreur 429), on relance plus tard et la collecte reprend où elle s'était
   arrêtée.

Licences : Wikipédia/Wikidata sont publiables (CC0). Les valeurs brutes de Google Trends ne sont PAS publiées
(data/history/trends* est dans .gitignore) ; on publie seulement nos indicateurs calculés.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import quote

import pandas as pd

from .config import ROOT
from .http import HttpClient
from .taxonomy import Flavor

log = logging.getLogger(__name__)

HISTORY_DIR = ROOT / "data" / "history"
WIKI_START = date(2015, 7, 1)          # premier jour disponible dans l'API Pageviews
WIKI_LANGS = ["en", "fr", "de", "es", "it", "pt", "ja", "ko", "th", "hi",
              "zh", "id", "vi", "tr", "nl", "pl", "ar"]   # + Chine/Taïwan, Asie du Sud-Est, Turquie, Benelux, Pologne, monde arabe
SPIKE_FACTOR = 5.0     # un jour > 5 × la médiane des 29 jours autour est ramené à ce plafond (robots, liens du jour)
# Zone Google Trends -> langue Wikipédia utilisée pour estimer la popularité (groupement des requêtes)
COUNTRIES = {
    "WORLD": "en", "FR": "fr", "GB": "en", "DE": "de", "ES": "es", "IT": "it", "CH": "de",
    "US": "en", "CA": "en", "BR": "pt", "MX": "es",
    "JP": "ja", "KR": "ko", "IN": "en", "TH": "th", "AU": "en",
}
TIMEFRAMES = {"5y": "today 5-y", "all": "all"}
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
PAGEVIEWS = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
             "{lang}.wikipedia/all-access/user/{title}/daily/{start}/{end}")


def week_start(d: pd.Series) -> pd.Series:
    """Dimanche de la semaine (même convention que les semaines Google Trends)."""
    d = pd.to_datetime(d)
    return (d - pd.to_timedelta((d.dt.day_of_week + 1) % 7, unit="D")).dt.normalize()


# --------------------------------------------------------------------------- 1. entités Wikidata
def resolve_entities(http: HttpClient, flavors: list[Flavor], langs: Iterable[str] = WIKI_LANGS) -> dict[str, dict]:
    """flavor_id -> {qid, mid, titles: {langue: titre}} via Wikidata (titre anglais, sinon français)."""
    langs = list(langs)
    out: dict[str, dict] = {}
    for site, attr in (("enwiki", "wiki_en"), ("frwiki", "wiki_fr")):
        todo = [f for f in flavors if f.flavor_id not in out and getattr(f, attr)]
        for i in range(0, len(todo), 50):
            batch = todo[i:i + 50]
            data = http.get(WIKIDATA_API, params={
                "action": "wbgetentities", "sites": site, "titles": "|".join(getattr(f, attr) for f in batch),
                "props": "sitelinks|claims", "format": "json"}).json()
            by_title = {}
            for qid, e in data.get("entities", {}).items():
                if qid.startswith("-") or "missing" in e:
                    continue
                t = e.get("sitelinks", {}).get(site, {}).get("title")
                if t:
                    by_title[t] = (qid, e)
            for f in batch:
                hit = by_title.get(getattr(f, attr)) or by_title.get(getattr(f, attr).replace("_", " "))
                if not hit:
                    continue
                qid, e = hit
                sl = e.get("sitelinks", {})
                mids = [c["mainsnak"]["datavalue"]["value"] for c in e.get("claims", {}).get("P646", [])
                        if c.get("mainsnak", {}).get("datavalue")]
                titles = {lg: sl[f"{lg}wiki"]["title"] for lg in langs if f"{lg}wiki" in sl}
                # titres déjà vérifiés dans la taxonomie : prioritaires
                if f.wiki_en:
                    titles["en"] = f.wiki_en
                if f.wiki_fr:
                    titles["fr"] = f.wiki_fr
                out[f.flavor_id] = {"qid": qid, "mid": mids[0] if mids else None, "titles": titles}
    for f in flavors:   # sans élément Wikidata : on garde au moins les titres de la taxonomie
        out.setdefault(f.flavor_id, {"qid": None, "mid": None,
                                     "titles": {k: v for k, v in (("en", f.wiki_en), ("fr", f.wiki_fr)) if v}})
    for fid, mid in load_overrides().items():     # corrections vérifiées à la main
        if fid in out:
            out[fid]["mid"] = mid or None
    return out


def load_overrides(path: Path | None = None) -> dict[str, str]:
    """taxonomy/entity_overrides.csv : sujet Google choisi à la main (vide = garder le mot-clé anglais)."""
    import csv
    path = path or ROOT / "taxonomy" / "entity_overrides.csv"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as fh:
        return {r["flavor_id"]: (r.get("mid") or "").strip() for r in csv.DictReader(fh)}


def load_entities(path: Path | None = None) -> dict[str, dict]:
    path = path or HISTORY_DIR / "entities.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_entities(entities: dict, path: Path | None = None) -> Path:
    path = path or HISTORY_DIR / "entities.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entities, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- 2. Wikipédia
def clip_spikes(daily: pd.DataFrame, factor: float = SPIKE_FACTOR) -> pd.DataFrame:
    """Plafonne les jours anormaux (> factor × médiane des 29 jours autour). Colonne « clipped » = vues retirées.

    Un robot non détecté ou un lien en page d'accueil peut multiplier les vues d'un jour par 50 : sans ce
    filtre, ce jour isolé crée une fausse « hausse » hebdomadaire.
    """
    d = daily.set_index("day").sort_index()
    full = d["views"].reindex(pd.date_range(d.index.min(), d.index.max(), freq="D"), fill_value=0)
    med = full.rolling(29, center=True, min_periods=7).median()
    cap = (med * factor).clip(lower=50)        # sous 50 vues/jour, pas de plafond (bruit normal)
    clipped = full.clip(upper=cap.fillna(full))
    return pd.DataFrame({"day": full.index, "views": clipped.to_numpy(), "clipped": (full - clipped).to_numpy()})


def collect_wikipedia(http: HttpClient, entities: dict[str, dict], langs: Iterable[str] = WIKI_LANGS,
                      start: date = WIKI_START, end: date | None = None,
                      on_progress: Callable[[int, int], None] | None = None) -> pd.DataFrame:
    """Vues hebdomadaires par (arôme, langue). Une requête couvre toute la période. Semaines complètes uniquement."""
    end = end or date.today() - timedelta(days=1)
    jobs = [(fid, lg, e["titles"][lg]) for fid, e in sorted(entities.items()) for lg in langs if lg in e["titles"]]
    frames = []
    for n, (fid, lg, title) in enumerate(jobs, 1):
        url = PAGEVIEWS.format(lang=lg, title=quote(title.replace(" ", "_"), safe=""),
                               start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
        try:
            resp = http.get(url, allow_status=(404,))
        except Exception as exc:   # une page en échec n'arrête pas la collecte
            log.error("[wikipedia-history] %s/%s : %s", lg, title, exc)
            continue
        items = resp.json().get("items", []) if resp.status_code == 200 else []
        if items:
            d = pd.DataFrame({"day": pd.to_datetime([it["timestamp"][:8] for it in items], format="%Y%m%d"),
                              "views": [it["views"] for it in items]})
            d = clip_spikes(d)
            d["flavor_id"], d["lang"], d["article"] = fid, lg, title
            frames.append(d)
        if on_progress and (n % 50 == 0 or n == len(jobs)):
            on_progress(n, len(jobs))
    if not frames:
        return pd.DataFrame(columns=["flavor_id", "lang", "article", "week", "views", "days", "clipped"])
    daily = pd.concat(frames, ignore_index=True)
    daily["week"] = week_start(daily["day"])
    weekly = (daily.groupby(["flavor_id", "lang", "article", "week"], as_index=False)
              .agg(views=("views", "sum"), days=("views", "size"), clipped=("clipped", "sum")))
    # L'API omet les jours à 0 vue : une semaine est « complète » si elle est entièrement dans la période.
    last_full = pd.Timestamp(end) - pd.Timedelta(days=6)
    weekly = weekly[(weekly["week"] >= pd.Timestamp(start)) & (weekly["week"] <= last_full)]
    weekly["days"] = weekly["days"].astype("int16")
    return weekly.sort_values(["flavor_id", "lang", "week"]).reset_index(drop=True)


def wiki_popularity(weekly: pd.DataFrame, lang: str, weeks: int = 104) -> dict[str, float]:
    """Vues moyennes par semaine sur les 2 dernières années, dans une langue (pour grouper les requêtes)."""
    if weekly.empty:
        return {}
    sub = weekly[(weekly["lang"] == lang) & (weekly["week"] >= weekly["week"].max() - pd.Timedelta(weeks=weeks))]
    return sub.groupby("flavor_id")["views"].mean().to_dict()


# --------------------------------------------------------------------------- 3. Google Trends
def keyword_for(fid: str, entity: dict | None, flavor: Flavor) -> tuple[str, str]:
    """(mot-clé, type) : le sujet Google /m/… s'il existe, sinon le nom anglais de l'arôme."""
    if entity and entity.get("mid"):
        return entity["mid"], "topic"
    return flavor.term("en"), "term"


def build_groups(flavor_ids: list[str], popularity: dict[str, float], size: int = 5) -> list[list[str]]:
    """Arômes triés par popularité décroissante, découpés en groupes de 5 (à égalité : ordre alphabétique)."""
    ordered = sorted(flavor_ids, key=lambda f: (-popularity.get(f, 0.0), f))
    return [ordered[i:i + size] for i in range(0, len(ordered), size)]


def _blocked(exc: Exception) -> bool:
    return "429" in str(exc) or type(exc).__name__ == "TooManyRequestsError"


@dataclass
class TrendsReport:
    done: int = 0
    skipped: int = 0
    failed: int = 0
    stopped: str | None = None


class TrendsHistory:
    """Collecte Google Trends multi-pays avec reprise : un fichier Parquet par requête réussie."""

    def __init__(self, flavors: list[Flavor], entities: dict[str, dict], wiki_weekly: pd.DataFrame,
                 out_dir: Path | None = None, min_interval: float = 12.0, trend_req=None,
                 sleep: Callable[[float], None] = time.sleep, max_blocks: int = 3, gprop: str = ""):
        """gprop : propriété Google ("" = recherche web, "youtube" = recherches sur YouTube)."""
        self.flavors = {f.flavor_id: f for f in flavors}
        self.entities = entities
        self.wiki = wiki_weekly
        self.gprop = gprop
        self.dir = out_dir or HISTORY_DIR / ("trends_raw" + (f"_{gprop}" if gprop else ""))
        self.min_interval = min_interval
        self.sleep = sleep
        self.max_blocks = max_blocks
        self._req = trend_req
        self._last = 0.0

    @property
    def req(self):
        if self._req is None:
            from pytrends.request import TrendReq
            self._req = TrendReq(hl="en-US", tz=0, timeout=(10, 30), retries=0)
        return self._req

    def plan(self, geo: str, only: list[str] | None = None) -> list[list[str]]:
        """Groupes d'arômes pour une zone, figés dans plan.json au premier passage (reprise cohérente).
        only : recollecte d'une partie des arômes (ex. sujet Google corrigé), plan séparé plan_x.json."""
        path = self.dir / geo / ("plan_x.json" if only else "plan.json")
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        groups = build_groups(sorted(only or self.flavors), wiki_popularity(self.wiki, COUNTRIES.get(geo, "en")))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(groups), encoding="utf-8")
        return groups

    def batch_path(self, geo: str, tf: str, i: int, prefix: str = "b") -> Path:
        return self.dir / geo / f"{tf}_{prefix}{i:02d}.parquet"

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.monotonic()

    def fetch_batch(self, geo: str, tf: str, fids: list[str]) -> pd.DataFrame:
        kws = [keyword_for(f, self.entities.get(f), self.flavors[f]) for f in fids]
        self._throttle()
        self.req.build_payload([k for k, _ in kws], timeframe=TIMEFRAMES[tf], geo="" if geo == "WORLD" else geo,
                               gprop=self.gprop)
        df = self.req.interest_over_time()
        cols = ["geo", "timeframe", "batch", "flavor_id", "keyword", "kind", "date", "value", "partial"]
        if df is None or df.empty:            # aucun des 5 arômes n'a assez de recherches dans ce pays
            return pd.DataFrame(columns=cols)
        partial = df["isPartial"].astype(bool) if "isPartial" in df else pd.Series(False, index=df.index)
        rows = []
        for fid, (kw, kind) in zip(fids, kws):
            if kw not in df:
                continue
            rows.append(pd.DataFrame({"geo": geo, "timeframe": tf, "batch": ",".join(fids), "flavor_id": fid,
                                      "keyword": kw, "kind": kind, "date": pd.to_datetime(df.index),
                                      "value": df[kw].astype("float32").to_numpy(), "partial": partial.to_numpy()}))
        return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=cols)

    def run(self, geos: Iterable[str], timeframes: Iterable[str] = ("5y", "all"),
            on_progress: Callable[[str], None] | None = None, only: list[str] | None = None) -> TrendsReport:
        """only : ne recollecter que ces arômes (fichiers « x », prioritaires sur les lots d'origine)."""
        rep = TrendsReport()
        blocks = 0
        prefix = "x" if only else "b"
        jobs = [(g, tf, i, grp) for tf in timeframes for g in geos for i, grp in enumerate(self.plan(g, only))]
        for n, (geo, tf, i, grp) in enumerate(jobs, 1):
            path = self.batch_path(geo, tf, i, prefix)
            if path.exists():
                rep.skipped += 1
                continue
            try:
                df = self.fetch_batch(geo, tf, grp)
            except Exception as exc:
                rep.failed += 1
                if _blocked(exc):
                    blocks += 1
                    if blocks >= self.max_blocks:
                        rep.stopped = (f"Google limite les requêtes (429 x{blocks}) : arrêt après {rep.done} requêtes. "
                                       "Relancez plus tard, la collecte reprendra où elle s'est arrêtée.")
                        log.warning("[trends-history] %s", rep.stopped)
                        return rep
                    pause = 60 * 2 ** blocks   # 2 min, puis 4 min
                    log.warning("[trends-history] 429 sur %s/%s, pause de %.0f s", geo, tf, pause)
                    self.sleep(pause)
                else:
                    log.error("[trends-history] %s/%s lot %s : %s", geo, tf, i, str(exc)[:200])
                continue
            blocks = 0
            twin = self.duplicate_of(geo, path.name, df)
            if twin:      # Google a renvoyé les données d'une autre zone (vu le 17/11 : « monde » = Australie)
                rep.failed += 1
                log.error("[trends-history] %s/%s lot %s identique à la zone %s : rejeté, à recollecter", geo, tf, i, twin)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(path, index=False)
            rep.done += 1
            if on_progress:
                on_progress(f"{n}/{len(jobs)} {geo} {tf} lot {i:02d} : {df['flavor_id'].nunique() if len(df) else 0} arômes")
        return rep

    def duplicate_of(self, geo: str, filename: str, df: pd.DataFrame) -> str | None:
        """Zone dont le fichier de même nom a exactement les mêmes arômes et les mêmes valeurs (sinon None)."""
        if df.empty or df["value"].sum() == 0:
            return None
        mine = df.sort_values(["flavor_id", "date"])[["flavor_id", "date", "value"]].reset_index(drop=True)
        for other in self.dir.glob(f"*/{filename}"):
            if other.parent.name == geo:
                continue
            o = pd.read_parquet(other)
            if len(o) != len(mine) or set(o["flavor_id"]) != set(mine["flavor_id"]):
                continue
            o = o.sort_values(["flavor_id", "date"])[["flavor_id", "date", "value"]].reset_index(drop=True)
            if o["date"].equals(mine["date"]) and (o["value"].to_numpy() == mine["value"].to_numpy()).all():
                return other.parent.name
        return None

    def combine(self) -> dict[str, pd.DataFrame]:
        """Assemble les requêtes : {'5y': hebdomadaire, 'all': mensuel}, sans la période en cours (partielle)."""
        out = {}
        for tf in TIMEFRAMES:
            files = sorted(self.dir.glob(f"*/{tf}_b*.parquet")) + sorted(self.dir.glob(f"*/{tf}_x*.parquet"))
            frames = [pd.read_parquet(p).assign(_fix=p.name.startswith(f"{tf}_x")) for p in files]
            frames = [f for f in frames if len(f)]
            if not frames:
                continue
            df = pd.concat(frames, ignore_index=True)
            # un arôme recollecté (sujet Google corrigé) remplace sa version d'origine
            fixed = set(map(tuple, df.loc[df["_fix"], ["geo", "flavor_id"]].drop_duplicates().to_numpy()))
            if fixed:
                key = list(zip(df["geo"], df["flavor_id"]))
                df = df[[f or (k not in fixed) for f, k in zip(df["_fix"], key)]]
            df = df.drop(columns="_fix")
            out[tf] = df[~df["partial"]].drop(columns="partial").sort_values(["geo", "flavor_id", "date"]).reset_index(drop=True)
        return out


def coverage(df: pd.DataFrame, min_level: float = 5.0) -> pd.DataFrame:
    """Par zone : arômes collectés, et arômes dont le niveau moyen sur la dernière année est exploitable (≥ 5/100)."""
    if df.empty:
        return pd.DataFrame()
    last = df[df["date"] >= df["date"].max() - pd.Timedelta(days=365)]
    lvl = last.groupby(["geo", "flavor_id"])["value"].mean().reset_index()
    return (lvl.groupby("geo").agg(aromes=("flavor_id", "nunique"),
                                   exploitables=("value", lambda v: int((v >= min_level).sum())))
            .reset_index())

