"""Résultats publiés dans data/sample (JSON), lus une fois par fichier."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from ...config import ROOT
from ..core.errors import data_missing

SAMPLE = ROOT / "data" / "sample"


@lru_cache(maxsize=8)
def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class PublishedFiles:
    """PublishedData sur les fichiers d'un dossier (data/sample par défaut, un dossier de test sinon)."""

    def __init__(self, root: Path = SAMPLE) -> None:
        self._root = root

    def trends(self) -> dict:
        path = self._root / "trends_scored.json"
        if not path.exists():
            raise data_missing("Données absentes : lancez flavortrends spike2-build")
        return _read_json(path)

    def model_v2(self) -> dict | None:
        path = self._root / "model_v2.json"
        return _read_json(path) if path.exists() else None

    def packet(self, slug: str) -> str | None:
        path = self._root / "mirofish_packets" / f"{slug}.md"   # slug venu de la taxonomie, jamais de l'URL
        return path.read_text(encoding="utf-8") if path.exists() else None
