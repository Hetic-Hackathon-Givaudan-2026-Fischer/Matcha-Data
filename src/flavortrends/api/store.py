"""Données servies (fichiers publiés de data/sample) et identifiants entiers des arômes.

L'identifiant est la colonne `id` de taxonomy/flavors.csv : entier stable, jamais réutilisé. Le slug
(`flavor_id` interne au pipeline) n'apparaît dans le contrat que comme champ `slug`.
"""
from __future__ import annotations

import csv
import json
from functools import lru_cache

from ..config import ROOT
from ..taxonomy import DEFAULT_FILE
from .errors import data_missing, flavor_not_found

SAMPLE = ROOT / "data" / "sample"


@lru_cache(maxsize=1)
def trends_data() -> dict:
    path = SAMPLE / "trends_scored.json"
    if not path.exists():
        raise data_missing("Données absentes : lancez flavortrends spike2-build")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def model_v2() -> dict | None:
    path = SAMPLE / "model_v2.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@lru_cache(maxsize=1)
def _ids() -> dict[str, int]:
    with open(DEFAULT_FILE, encoding="utf-8-sig", newline="") as fh:
        return {row["flavor_id"]: int(row["id"]) for row in csv.DictReader(fh)}


def id_of(slug: str) -> int:
    """Identifiant d'un slug connu de la taxonomie (KeyError sinon : un bug, pas une 404)."""
    return _ids()[slug]


def id_or_none(slug: str | None) -> int | None:
    return _ids().get(slug) if slug else None


def slug_of(flavor_id: int) -> str:
    for slug, fid in _ids().items():
        if fid == flavor_id:
            return slug
    raise flavor_not_found(flavor_id)


def trend(flavor_id: int) -> dict:
    """La fiche interne d'un arôme ; flavor_not_found si l'identifiant n'existe pas."""
    slug = slug_of(flavor_id)
    for t in trends_data()["trends"]:
        if t["trend_id"] == slug:
            return t
    raise flavor_not_found(flavor_id)
