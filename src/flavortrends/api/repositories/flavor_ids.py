"""Identifiants entiers des arômes : colonne `id` de taxonomy/flavors.csv (stable, jamais réutilisée)."""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from ...taxonomy import DEFAULT_FILE
from ..core.errors import flavor_not_found


@lru_cache(maxsize=2)
def _load(path: Path) -> dict[str, int]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return {row["flavor_id"]: int(row["id"]) for row in csv.DictReader(fh)}


class TaxonomyIds:
    """FlavorIds sur la taxonomie."""

    def __init__(self, path: Path = DEFAULT_FILE) -> None:
        self._by_slug = _load(path)
        self._by_id = {fid: slug for slug, fid in self._by_slug.items()}

    def id_of(self, slug: str) -> int:
        """KeyError si le slug n'est pas dans la taxonomie : un bug de données, pas une 404."""
        return self._by_slug[slug]

    def id_or_none(self, slug: str | None) -> int | None:
        return self._by_slug.get(slug) if slug else None

    def slug_of(self, flavor_id: int) -> str:
        slug = self._by_id.get(flavor_id)
        if slug is None:
            raise flavor_not_found(flavor_id)
        return slug
