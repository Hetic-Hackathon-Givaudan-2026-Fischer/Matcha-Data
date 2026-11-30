"""Lancements de produits : nombre de nouveaux produits dont le NOM cite un arôme, par mois et par pays.

Deux sources gratuites, lues une fois en flux (rien n'est stocké en base, seulement des comptages) :
- Open Food Facts (export complet, ~4 millions de produits, monde) : date = ajout du produit dans la base
  (created_t). Ce n'est pas la date de lancement exacte : la base grossit avec ses contributeurs. On mesure
  donc la PART des nouveaux produits qui citent l'arôme, pas leur nombre brut.
- USDA FoodData Central « Branded Foods » (États-Unis, données fournies par les industriels, domaine public) :
  date = available_date (mise à disposition du produit), plus proche d'un vrai lancement.

Seul le nom (et le nom générique) est utilisé : « vanille » dans la liste des ingrédients d'un biscuit au
chocolat ne fait pas de ce biscuit un produit « vanille ».

Sortie : data/history/launches_monthly.parquet (source, country, month, flavor_id, n)
         et launches_totals.parquet (source, country, month, n_total) pour calculer les parts.
"""
from __future__ import annotations

import csv
import io
import logging
import sys
import zipfile
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

import pandas as pd

from .config import ROOT
from .taxonomy import AliasMatcher, Flavor, FlavorFinder

log = logging.getLogger(__name__)

OUT_COUNTS = ROOT / "data" / "history" / "launches_monthly.parquet"
OUT_TOTALS = ROOT / "data" / "history" / "launches_totals.parquet"
OFF_COUNTRIES = {"en:france": "FR", "en:united-kingdom": "GB", "en:germany": "DE", "en:spain": "ES",
                 "en:italy": "IT", "en:switzerland": "CH", "en:united-states": "US", "en:canada": "CA",
                 "en:brazil": "BR", "en:mexico": "MX", "en:japan": "JP", "en:south-korea": "KR",
                 "en:india": "IN", "en:thailand": "TH", "en:australia": "AU"}
NAME_FIELDS = ("product_name", "product_name_fr", "product_name_en", "generic_name", "generic_name_fr")


class Counts:
    """Accumule les comptages (source, pays, mois, arôme) et les totaux (source, pays, mois)."""

    def __init__(self):
        self.n: Counter = Counter()
        self.total: Counter = Counter()

    def add(self, source: str, countries: Iterable[str], month: str, flavors: Iterable[str]) -> None:
        countries = list(dict.fromkeys(list(countries) + ["ALL"]))
        flavors = list(flavors)
        for c in countries:
            self.total[(source, c, month)] += 1
            for f in flavors:
                self.n[(source, c, month, f)] += 1

    def frames(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        n = pd.DataFrame([(*k, v) for k, v in self.n.items()], columns=["source", "country", "month", "flavor_id", "n"])
        t = pd.DataFrame([(*k, v) for k, v in self.total.items()], columns=["source", "country", "month", "n_total"])
        for d in (n, t):
            d["month"] = pd.to_datetime(d["month"])
        return n.sort_values(["source", "country", "flavor_id", "month"]), t.sort_values(["source", "country", "month"])


def _month(ts: int | str | None) -> str | None:
    try:
        return datetime.fromtimestamp(int(float(ts)), tz=timezone.utc).strftime("%Y-%m-01")
    except (TypeError, ValueError, OSError):
        return None


def count_off(lines: Iterator[str], flavors: list[Flavor], counts: Counts,
              on_progress: Callable[[int, int], None] | None = None) -> None:
    """Lignes de l'export CSV Open Food Facts (tabulations) -> comptages."""
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    pre, finder = AliasMatcher(flavors), FlavorFinder(flavors)
    reader = csv.reader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    header = next(reader)
    idx = {k: header.index(k) for k in ("created_t", "countries_tags", *NAME_FIELDS) if k in header}
    n = kept = 0

    def field(row: list[str], k: str) -> str:
        i = idx.get(k)
        return row[i] if i is not None and i < len(row) else ""     # ligne plus courte que l'en-tête : vide

    for row in reader:
        n += 1
        if on_progress and n % 500_000 == 0:
            on_progress(n, kept)
        month = _month(field(row, "created_t"))
        if not month:
            continue
        countries = [OFF_COUNTRIES[c] for c in field(row, "countries_tags").split(",") if c in OFF_COUNTRIES]
        name = " ".join(dict.fromkeys(field(row, k) for k in NAME_FIELDS if field(row, k)))
        fl = finder.find(name) if name and pre.matches(name) else []
        kept += bool(fl)
        counts.add("off", countries, month, fl)


USDA_RELIABLE_FROM = "2020-01-01"   # avant : les produits déjà en rayon apparaissent tous à l'ouverture de la base


def count_usda(zip_path: Path, flavors: list[Flavor], counts: Counts,
               on_progress: Callable[[int, int], None] | None = None) -> None:
    """Archive « branded_food_csv » de FoodData Central -> comptages (États-Unis).

    La base republie chaque produit à chaque mise à jour (≈ 2 millions de lignes pour ≈ 470 000 codes-barres) :
    on ne garde que la PREMIÈRE apparition de chaque code-barres (= lancement, ou entrée dans la base).
    Les produits déjà vendus en 2019 apparaissent tous à l'ouverture de la base : série fiable à partir de 2020.
    """
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    pre, finder = AliasMatcher(flavors), FlavorFinder(flavors)
    with zipfile.ZipFile(zip_path) as z:
        names = {Path(n).name: n for n in z.namelist()}
        first: dict[str, tuple[str, str]] = {}          # code-barres -> (date, fdc_id) de la 1re apparition
        n = 0
        with z.open(names["branded_food.csv"]) as fh:
            for r in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace")):
                n += 1
                if on_progress and n % 500_000 == 0:
                    on_progress(n, len(first))
                d = (r.get("available_date") or "").strip()
                if len(d) < 7 or (r.get("market_country") or "United States").strip() not in ("United States", ""):
                    continue
                key = (r.get("gtin_upc") or "").strip() or r["fdc_id"]
                if key not in first or d < first[key][0]:
                    first[key] = (d, r["fdc_id"])
        wanted = {fdc for _, fdc in first.values()}
        desc = {}
        with z.open(names["food.csv"]) as fh:
            for r in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace")):
                if r["fdc_id"] in wanted:
                    desc[r["fdc_id"]] = r.get("description") or ""
    kept = 0
    for d, fdc in first.values():
        name = desc.get(fdc, "")
        fl = finder.find(name) if name and pre.matches(name) else []
        kept += bool(fl)
        counts.add("usda", ["US"], d[:7] + "-01", fl)
    if on_progress:
        on_progress(n, kept)


def download(url: str, path: Path, user_agent: str, attempts: int = 20,
             on_progress: Callable[[int, int], None] | None = None) -> Path:
    """Téléchargement avec REPRISE (en-tête Range) et délai d'expiration : une coupure ne fait pas tout recommencer,
    et une connexion figée est détectée au bout de 2 minutes sans données."""
    import time

    import httpx
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    timeout = httpx.Timeout(30.0, read=120.0)
    for attempt in range(1, attempts + 1):
        done = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": user_agent, **({"Range": f"bytes={done}-"} if done else {})}
        try:
            with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=timeout) as r:
                if r.status_code == 416:            # déjà complet
                    break
                r.raise_for_status()
                if done and r.status_code != 206:   # le serveur ne gère pas la reprise : on repart de zéro
                    done = 0
                    part.unlink(missing_ok=True)
                total = done + int(r.headers.get("Content-Length", 0))
                last = time.monotonic()
                with open(part, "ab") as fh:
                    for chunk in r.iter_bytes(1 << 20):
                        fh.write(chunk)
                        done += len(chunk)
                        if on_progress and time.monotonic() - last > 30:
                            on_progress(done, total)
                            last = time.monotonic()
            break
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            log.warning("[download] %s, tentative %s/%s : %s", path.name, attempt, attempts, type(exc).__name__)
            time.sleep(min(60, 5 * attempt))
    else:
        raise RuntimeError(f"téléchargement de {url} impossible après {attempts} tentatives")
    part.replace(path)
    return path


def file_lines(path: Path) -> Iterator[str]:
    """Lignes d'un fichier .gz lu morceau par morceau (sans tout décompresser en mémoire)."""
    from .collectors.openfoodfacts import iter_gzip_lines

    def chunks():
        with open(path, "rb") as fh:
            while block := fh.read(1 << 20):
                yield block
    return (ln.decode("utf-8", errors="replace") for ln in iter_gzip_lines(chunks()))


BULK_FACTOR = 3.0      # un mois avec > 3 x la médiane des 12 mois précédents = import massif


def _totals(totals: pd.DataFrame, source: str, country: str) -> pd.Series:
    """Totaux mensuels sur une période CONTINUE : un mois sans nouveau produit vaut 0 (sinon les fenêtres
    « 12 mois glissants » couvriraient en réalité plus de 12 mois dans les pays peu contribués, ex. la Corée)."""
    t = totals[(totals["source"] == source) & (totals["country"] == country)].set_index("month")["n_total"].sort_index()
    t = t[t.index < pd.Timestamp(date.today().replace(day=1))]      # mois en cours : incomplet, exclu
    if t.empty:
        return t
    return t.reindex(pd.date_range(t.index.min(), t.index.max(), freq="MS", name="month"), fill_value=0)


def bulk_months(totals: pd.DataFrame, source: str, country: str, factor: float = BULK_FACTOR) -> pd.DatetimeIndex:
    """Mois d'IMPORT MASSIF : un distributeur ou une autre base ajoute d'un coup des milliers de produits
    (ex. +2 389 x aux États-Unis en mars 2017). Ces produits ne sont pas des lancements du mois."""
    t = _totals(totals, source, country)
    med = t.rolling(12, min_periods=6).median().shift(1)
    return t.index[(t > factor * med).to_numpy()]


def share_series(counts: pd.DataFrame, totals: pd.DataFrame, source: str, country: str,
                 flavor_id: str, robust: bool = True) -> pd.Series:
    """Part (pour 1 000 nouveaux produits) des nouveaux produits qui citent l'arôme.

    robust=True (défaut) : mois d'import massif exclus, puis part calculée sur 12 mois glissants
    (somme des produits de l'arôme / somme de tous les produits) : beaucoup moins sensible aux à-coups de la base.
    robust=False : part brute de chaque mois.
    """
    t = _totals(totals, source, country)
    c = counts[(counts["source"] == source) & (counts["country"] == country) & (counts["flavor_id"] == flavor_id)]
    c = c.set_index("month")["n"].reindex(t.index, fill_value=0)
    if not robust:
        return (c / t.where(t > 0) * 1000).rename(flavor_id)
    keep = ~t.index.isin(bulk_months(totals, source, country))
    c, t = c.where(keep, 0), t.where(keep, 0)
    num, den = c.rolling(12, min_periods=6).sum(), t.rolling(12, min_periods=6).sum()
    return (num / den.where(den >= 100) * 1000).rename(flavor_id)     # < 100 produits sur 12 mois : trop peu
