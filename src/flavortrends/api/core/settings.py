"""Réglages de l'API, lus une fois dans l'environnement (fichier .env via le lanceur, ou docker compose)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True, slots=True)
class Settings:
    api_key: str = ""                      # vide : accès libre (poste local)
    cors_origins: tuple[str, ...] = ("*",)  # vide dans l'environnement : toutes les origines


def _origins(raw: str) -> tuple[str, ...]:
    return tuple(o.strip() for o in raw.split(",") if o.strip()) or ("*",)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(api_key=os.getenv("API_KEY", ""), cors_origins=_origins(os.getenv("CORS_ORIGINS", "")))
