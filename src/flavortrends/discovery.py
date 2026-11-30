"""Découverte de nouveaux arômes : recherches EN HAUSSE sur Google Trends autour de mots « porteurs ».

Principe : pour des requêtes comme « flavor », « latte », « ice cream », « saveur », « Geschmack », « 味 » ou
« 맛 », Google Trends donne les recherches associées qui progressent le plus sur 12 mois (« rising » : +X %,
ou « Breakout » = plus de +5 000 %). On retire les mots porteurs, les mots vides et les marques, puis :
- requête = un de nos 102 arômes (y compris sous son nom local : 抹茶, 말차, Pistazie…) -> « arôme suivi en hausse » ;
- requête = arôme suivi + autre chose (« dubai chocolate ») -> candidat « variante » de cet arôme ;
- sinon -> candidat nouveau.
Les candidats sont ensuite VALIDÉS : ils doivent apparaître dans au moins 5 noms de produits réels
(Open Food Facts, toutes langues, et USDA). Résultat : une liste à faire valider par un humain ;
rien n'est ajouté automatiquement à la taxonomie.
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from collections import defaultdict
from datetime import date
from typing import Callable, Iterable, Iterator

from .config import ROOT
from .taxonomy import Flavor

log = logging.getLogger(__name__)

OUT = ROOT / "data" / "history" / "discovery.json"
SEEDS = {
    "WORLD": ["flavor", "flavour", "latte", "ice cream", "bubble tea", "chips flavor", "cake flavor", "smoothie",
              "syrup", "cocktail", "candy", "matcha"],
    "US": ["flavor", "latte", "ice cream flavors", "chips flavor", "cold brew", "protein bar", "soda flavor"],
    "GB": ["flavour", "latte", "ice cream", "crisps flavour"],
    "FR": ["saveur", "glace", "latte", "parfum", "goût"],
}
# Pays qui lancent souvent les tendances, dans leur langue
SEEDS_LOCAL = {
    "JP": ["味", "フレーバー", "ラテ", "アイスクリーム"],     # « アイス » seul attire le hockey sur glace
    "KR": ["맛", "라떼", "아이스크림"],
    "DE": ["Geschmack", "Sorte", "Latte", "Eis"],
    "ES": ["sabor", "helado", "latte"],
    "IT": ["gusto", "gelato", "latte"],
    "BR": ["sabor", "sorvete", "latte"],
}
BREAKOUT = 5000          # Google affiche « Breakout » au-delà de +5 000 %
GENERIC = {
    "flavor", "flavors", "flavour", "flavours", "saveur", "saveurs", "parfum", "parfums", "gout", "taste",
    "latte", "ice", "cream", "glace", "chips", "crisps", "cake", "smoothie", "syrup", "cocktail", "candy",
    "bubble", "tea", "the", "drink", "drinks", "recipe", "recipes", "recette", "near", "me", "best", "how", "to",
    "make", "what", "is", "and", "with", "de", "la", "le", "au", "aux", "a", "an", "of", "in", "for", "new",
    "starbucks", "costa", "mcdonalds", "dunkin", "tiktok", "trend", "viral", "protein",
    "bar", "bars", "soda", "cold", "brew", "coffee", "sauce", "powder", "shot", "shots", "nutrition", "calories",
    "difference", "between", "vs", "versus", "at", "home", "machine", "maker", "bowl", "bowls", "perfect", "man",
    "latest", "release", "released", "limited", "time", "comeback", "discontinues", "discontinued", "exclusive",
    "back", "returns", "weight", "loss", "healthy", "easy", "homemade", "s", "m", "ms", "fallout", "mystery",
    "flat", "white", "cappuccino", "espresso", "americano", "tint", "lip", "essential", "saint", "saints",
    # mots courants qui existent aussi dans des noms de produits mais ne sont pas des arômes (relevés le 17/11/2026)
    "movie", "date", "iced", "nuggets", "donut", "vitamins", "concentrate", "yoga", "fitness", "simple", "set",
    "kitchen", "blender", "house", "spanish", "vintage", "holiday", "les", "swap", "bombs", "gardening",
    "meditation", "hospitals", "dates", "glaces", "christmas", "noel", "summer", "winter",
    "games", "store", "stores", "shop", "shops", "restaurant", "restaurants", "project", "cafe", "sugar", "free",
    # allemand, espagnol, italien, portugais
    "geschmack", "sorte", "sorten", "eis", "rezept", "neu", "neue", "mit", "und", "der", "die", "das", "wie",
    "selber", "machen", "kaufen", "sabor", "sabores", "helado", "helados", "receta", "nuevo", "nueva", "como",
    "para", "con", "el", "los", "las", "y", "gusto", "gusti", "gelato", "gelati", "ricetta", "nuovo", "di", "del",
    "e", "sorvete", "sorvetes", "receita", "novo", "nova", "com", "do", "da", "o", "os",
    "dolce", "energetico", "energetica", "bebida", "pulver",
    "ambre", "neo", "meme", "bonjour",   # parfum, machine à café, mème internet, nom de marque
}
# Marques et enseignes : un nouveau produit d'une marque n'est pas un nouvel arôme
BRANDS = {
    "doritos", "pringles", "lay", "lays", "hershey", "hersheys", "little", "debbie", "pepsi", "coca", "cola",
    "haagen", "dazs", "costco", "mcdonald", "mcdonalds", "panda", "express", "elf", "needoh", "oreo", "kitkat",
    "ben", "jerry", "jerrys", "magnum", "nestle", "kinder", "milka", "lindt", "walkers", "skittles", "jolly", "rancher",
    "monster", "celsius", "prime", "gatorade", "takis", "cheetos", "ruffles", "kettle", "dunkin", "tim", "hortons",
    "starbucks", "costa", "pret", "chick", "fil", "taco", "bell", "wendy", "wendys", "burger", "king", "premier",
    "fanta", "mountain", "dew", "redbull", "leeuwen", "lidl", "aldi", "rewe", "mercadona", "langnese",
    "bueno", "nutella", "ferrero", "algida", "frigo", "kibon", "nescafe", "dolce gusto",
}
_NON_LATIN = re.compile(r"[฀-๿぀-ヿ㐀-鿿가-힯豈-﫿]")


def norm(s: str) -> str:
    """Minuscules, sans accents latins ni ponctuation, en GARDANT le japonais, le coréen, le chinois et le thaï
    (la normalisation du reste du projet les efface)."""
    s = unicodedata.normalize("NFKC", s or "").casefold()
    out, prev_latin = [], False
    for ch in unicodedata.normalize("NFD", s):
        if unicodedata.combining(ch) and prev_latin:
            continue                                  # accent sur une lettre latine : retiré (é -> e)
        out.append(ch)
        prev_latin = ch.isascii() and ch.isalpha()
    t = unicodedata.normalize("NFC", "".join(out))
    return re.sub(r"[\W_]+", " ", t).strip()


def non_latin(s: str) -> bool:
    return bool(_NON_LATIN.search(s))


def load_local_aliases() -> list[tuple[str, str]]:
    """taxonomy/local_aliases.csv : noms locaux vérifiés à la main (우베 = ube, 黒ごま = sésame noir…)."""
    import csv
    path = ROOT / "taxonomy" / "local_aliases.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return [(r["flavor_id"], r["alias"]) for r in csv.DictReader(fh) if r.get("alias")]


class KnownFlavors:
    """Reconnaît nos 102 arômes dans une requête : alias FR/EN et titres Wikipédia dans 17 langues."""

    def __init__(self, flavors: list[Flavor], entities: dict | None = None):
        names: dict[str, set[str]] = defaultdict(set)
        ids = {f.flavor_id for f in flavors}
        for fid, alias in load_local_aliases():
            if fid in ids:
                names[fid].add(norm(alias))
        for f in flavors:
            for a in [*[x for als in f.aliases.values() for x in als], f.name_fr, f.name_en]:
                names[f.flavor_id].add(norm(a))
            for title in ((entities or {}).get(f.flavor_id, {}).get("titles", {}) or {}).values():
                names[f.flavor_id].add(norm(re.sub(r"\(.*?\)", "", title)))
        self.latin = {fid: [re.compile(r"(?<!\w)" + re.escape(n) + r"(?!\w)") for n in ns if len(n) >= 3 and not non_latin(n)]
                      for fid, ns in names.items()}
        self.local = {fid: [n.replace(" ", "") for n in ns if non_latin(n) and len(n.replace(" ", "")) >= 2]
                      for fid, ns in names.items()}
        self.words = {w for ns in names.values() for n in ns for w in n.split()}
        self.local_names = [n for ns in self.local.values() for n in ns]

    def find(self, q: str) -> list[str]:
        qn = norm(q)
        compact = qn.replace(" ", "")
        return [fid for fid in self.latin
                if any(p.search(qn) for p in self.latin[fid]) or any(n in compact for n in self.local[fid])]

    def strip(self, text: str) -> str:
        """Retire les noms d'arômes connus (mots latins entiers, ou sous-chaînes en écriture asiatique)."""
        words = [w for w in text.split() if w not in self.words]
        rest = " ".join(words)
        if non_latin(rest):              # Google coupe parfois les mots (« 비 스코프 » pour 비스코프) : on recolle
            rest = rest.replace(" ", "")
        for n in sorted(self.local_names, key=len, reverse=True):
            rest = rest.replace(n, " ")
        return " ".join(rest.split())


def candidate_words(query: str, seed: str) -> str:
    """« dubai chocolate ice cream » (porteur « ice cream ») -> « dubai chocolate » ; « 抹茶ラテ » (porteur
    « ラテ ») -> « 抹茶 »."""
    q, sn = norm(query), norm(seed)
    if non_latin(sn):
        q = q.replace(sn, " ")                       # pas d'espaces en japonais : on retire la sous-chaîne
    seed_words = set(sn.split())
    words = [w for w in q.split() if w not in GENERIC and w not in BRANDS and w not in seed_words and not w.isdigit()]
    return " ".join(words)


def rising_value(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return BREAKOUT


def classify(hits: Iterable[dict], known: KnownFlavors, known_rising: dict | None = None) -> tuple[list, dict]:
    """Recherches en hausse -> (candidats triés, arômes suivis qui ressortent)."""
    cands: dict[str, dict] = defaultdict(lambda: {"score": 0, "hits": []})
    rising = {k: set(v) for k, v in (known_rising or {}).items()}
    for hit in hits:
        c = candidate_words(hit["query"], hit["seed"])
        found = known.find(hit["query"])
        rest = known.strip(c)
        if found and len(rest.replace(" ", "")) < (2 if non_latin(rest) else 3):
            for f in found:                           # seulement un arôme déjà suivi : il monte
                rising.setdefault(f, set()).add(f"{hit['geo']}:{hit['seed']}:{hit['query']}")
            continue
        if len(c.replace(" ", "")) < (2 if non_latin(c) else 3):
            continue
        # « dubai chocolate » : variante nouvelle d'un arôme suivi (chocolat) -> candidat
        cands[c]["score"] += min(hit["rising"], BREAKOUT)
        cands[c]["related"] = sorted(set(cands[c].get("related", [])) | set(found))
        cands[c]["hits"].append(hit)
    ranked = sorted(({"candidate": k, **v, "n_hits": len(v["hits"]), "geos": sorted({h["geo"] for h in v["hits"]})}
                     for k, v in cands.items()), key=lambda x: (-x["n_hits"], -x["score"]))
    return ranked, {k: sorted(v) for k, v in sorted(rising.items())}


def fetch_hits(trend_req, seeds: dict[str, list[str]], timeframe: str = "today 12-m", interval: float = 12.0,
               sleep: Callable[[float], None] = time.sleep, on_progress: Callable[[str], None] | None = None) -> list[dict]:
    hits, errors = [], 0
    for geo, qs in seeds.items():
        for seed in qs:
            sleep(interval)
            try:
                trend_req.build_payload([seed], timeframe=timeframe, geo="" if geo == "WORLD" else geo)
                rel = trend_req.related_queries().get(seed) or {}
            except Exception as exc:
                errors += 1
                log.warning("[discovery] %s/%s : %s", geo, seed, str(exc)[:120])
                if errors >= 3 and "429" in str(exc):
                    return hits
                continue
            r = rel.get("rising")
            n = 0 if r is None else len(r)
            if n:
                hits += [{"geo": geo, "seed": seed, "query": q, "rising": rising_value(v)}
                         for q, v in zip(r["query"], r["value"])]
            if on_progress:
                on_progress(f"{geo} « {seed} » : {n} recherches en hausse")
    return hits


def all_hits(result: dict) -> list[dict]:
    """Toutes les recherches enregistrées (y compris celles classées « arôme suivi »)."""
    if "hits" in result:
        return list(result["hits"])
    hits = [h for c in result.get("candidates", []) for h in c["hits"]]
    for items in result.get("known_flavors_rising", {}).values():
        for it in items:
            geo, seed, query = it.split(":", 2)
            hits.append({"geo": geo, "seed": seed, "query": query, "rising": 0})
    return hits


def collect(flavors: list[Flavor], trend_req=None, timeframe: str = "today 12-m", interval: float = 12.0,
            seeds: dict[str, list[str]] = SEEDS, sleep: Callable[[float], None] = time.sleep,
            on_progress: Callable[[str], None] | None = None, entities: dict | None = None,
            previous: dict | None = None) -> dict:
    """previous : résultat déjà enregistré ; ses recherches sont conservées (on n'interroge que `seeds`)."""
    if trend_req is None:
        from pytrends.request import TrendReq
        trend_req = TrendReq(hl="en-US", tz=0, timeout=(10, 30), retries=0)
    new = fetch_hits(trend_req, seeds, timeframe, interval, sleep, on_progress)
    old = all_hits(previous) if previous else []
    done = {(h["geo"], h["seed"]) for h in new}
    hits = [h for h in old if (h["geo"], h["seed"]) not in done] + new
    return rebuild({"timeframe": timeframe, "hits": hits}, flavors, entities)


def rebuild(result: dict, flavors: list[Flavor], entities: dict | None = None) -> dict:
    """Recalcule les candidats depuis les recherches enregistrées (nouveaux filtres, sans réinterroger Google)."""
    hits = all_hits(result)
    ranked, rising = classify(hits, KnownFlavors(flavors, entities))
    return {"generated_at": date.today().isoformat(), "timeframe": result.get("timeframe", "today 12-m"),
            "note": "Candidats à valider par un humain : une marque, un plat ou une recette peut ressortir.",
            "hits": hits, "candidates": ranked, "known_flavors_rising": rising}


def save(result: dict) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


def validate(result: dict, product_names: Iterable[str], min_products: int = 5, top: int = 400) -> dict:
    """Garde les candidats présents dans au moins `min_products` NOMS DE PRODUITS réels.

    Filtre objectif contre le bruit (« meditation », tutoriels) : un vrai arôme émergent existe déjà dans quelques
    produits. Recherche rapide : chaque nom est découpé en suites de 1 à 4 mots (ou en sous-chaînes pour le japonais,
    le coréen…), comparées à l'ensemble des candidats.
    """
    cands = result["candidates"][:top]
    latin = {c["candidate"] for c in cands if not non_latin(c["candidate"])}
    local = {c["candidate"].replace(" ", "") for c in cands if non_latin(c["candidate"])}
    counts: dict[str, int] = defaultdict(int)
    for name in product_names:
        t = norm(name)
        if not t:
            continue
        w = t.split()
        grams = {" ".join(w[i:i + n]) for n in range(1, 5) for i in range(len(w) - n + 1)}
        for g in grams & latin:
            counts[g] += 1
        if local and non_latin(t):
            compact = t.replace(" ", "")
            for c in local:
                if c in compact:
                    counts[c] += 1
    kept = []
    for c in cands:
        n = counts.get(c["candidate"] if not non_latin(c["candidate"]) else c["candidate"].replace(" ", ""), 0)
        if n >= min_products:
            kept.append({**c, "products": n})
    seed_flavors = {s for s in ("matcha",)}           # mots porteurs qui sont eux-mêmes un arôme suivi

    def keep(c) -> bool:
        if all(norm(h["seed"]) in seed_flavors for h in c["hits"]):
            return False                               # « alpro matcha », « kfc matcha » : des marques
        single = len(c["candidate"].split()) == 1 and not non_latin(c["candidate"])
        if single and c["products"] < 50:              # mot seul rare dans les produits : bruit (« cycling »)
            return False
        return c["n_hits"] >= 2 or bool(c.get("related"))
    shortlist = [c for c in kept if keep(c)]
    # Japonais, coréen… : trop peu de noms de produits dans ces langues pour valider -> liste à part, non validée
    asian = [c for c in cands if non_latin(c["candidate"]) and (c["n_hits"] >= 2 or c.get("related"))
             and not all(norm(h["seed"]) in seed_flavors for h in c["hits"])]
    return {**result, "candidates_validated": kept, "shortlist": shortlist, "asian_watchlist": asian,
            "validation": f"présent dans au moins {min_products} noms de produits réels (Open Food Facts + USDA)",
            "shortlist_rule": "vu au moins 2 fois ou variante d'un arôme suivi ; un mot seul doit être dans "
                              "au moins 50 produits ; variantes de « matcha » (marques) exclues"}


def usda_names(zip_path) -> Iterator[str]:
    """Noms des produits de marque USDA (fichier food.csv de l'archive)."""
    import csv
    import io
    import zipfile
    with zipfile.ZipFile(zip_path) as z:
        name = next(n for n in z.namelist() if n.split("/")[-1] == "food.csv")
        with z.open(name) as fh:
            seen = set()
            for r in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace")):
                d = r.get("description") or ""
                if r.get("data_type") == "branded_food" and d not in seen:
                    seen.add(d)
                    yield d


def off_names(gz_path) -> Iterator[str]:
    """Noms des produits Open Food Facts (toutes langues) depuis l'export complet déjà téléchargé."""
    import csv
    import sys

    from .launches import file_lines
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    reader = csv.reader(file_lines(gz_path), delimiter="\t", quoting=csv.QUOTE_NONE)
    header = next(reader)
    idx = [header.index(k) for k in ("product_name", "product_name_ja", "product_name_ko", "product_name_de",
                                     "product_name_es", "product_name_it", "product_name_pt") if k in header]
    for row in reader:
        parts = {row[i] for i in idx if i < len(row) and row[i]}
        if parts:
            yield " | ".join(parts)
