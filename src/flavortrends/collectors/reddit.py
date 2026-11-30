"""Reddit : posts publics récents par arôme, via l'API officielle (gratuite pour un usage non commercial).

Accès : depuis le 11/11/2025, Reddit n'accorde plus d'identifiants en libre-service ; il faut une demande d'accès
approuvée (Responsible Builder Policy). Une fois acceptée : REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET et REDDIT_USERNAME
dans .env. Sans eux, la source est ignorée.
Engagements pris dans la demande : posts supprimés de la base après 30 jours (REDDIT_RETENTION_DAYS), réponses brutes
après 3 jours, aucun pseudo ni lien conservé, contenus adultes ignorés, aucun contenu Reddit republié.
Limite de l'API : 100 requêtes par minute ; on en fait une toutes les 1,2 s.

Vie privée : comme pour Bluesky, ni pseudo ni lien ne sont gardés en couche propre (l'auteur est pseudonymisé).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Iterator

import httpx

from ..config import ConfigError
from ..taxonomy import Flavor
from .base import Collector, RawItem

log = logging.getLogger(__name__)

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
SEARCH_URL = "https://oauth.reddit.com/search"


class Reddit(Collector):
    source_id = "reddit"
    min_interval = 1.2
    MAX_CONSECUTIVE_429 = 3

    def _ua(self) -> dict:
        """Identification exigée par Reddit : <plateforme>:<application>:<version> (by /u/<compte>)."""
        user = self.settings.reddit_username
        return {"User-Agent": f"python:flavortrends:v0.1 (by /u/{user})" if user else self.settings.user_agent}

    def _token(self) -> str:
        s = self.settings
        if not (s.reddit_client_id and s.reddit_client_secret):
            raise ConfigError("REDDIT_CLIENT_ID ou REDDIT_CLIENT_SECRET vide dans .env : la source Reddit est ignorée.")
        resp = self.http.post(TOKEN_URL, data={"grant_type": "client_credentials"}, headers=self._ua(),
                              auth=(s.reddit_client_id, s.reddit_client_secret), allow_status=(401,))
        if resp.status_code == 401:
            raise ConfigError("Reddit refuse la connexion : vérifiez REDDIT_CLIENT_ID et REDDIT_CLIENT_SECRET.")
        return resp.json()["access_token"]

    def fetch(self, flavors: list[Flavor], langs: list[str], days: int = 3, max_pages: int = 2) -> Iterator[RawItem]:
        headers = {"Authorization": f"Bearer {self._token()}", **self._ua()}
        since = (datetime.now(timezone.utc) - timedelta(days=days)).timestamp()
        window = "week" if days <= 7 else "month"
        seen: set[str] = set()
        refused = 0
        terms = {(f.term(lang), f.flavor_id) for lang in langs for f in flavors}
        for q, fid in sorted(terms):
            if refused >= self.MAX_CONSECUTIVE_429:
                log.warning("[reddit] Reddit refuse nos requêtes (429 x%s d'affilée) : arrêt, suite demain", refused)
                self.truncated = True
                return
            after = None
            for _ in range(max_pages):
                params = {"q": f'"{q}"' if " " in q else q, "sort": "new", "t": window, "limit": 100,
                          "type": "link", "raw_json": 1}
                if after:
                    params["after"] = after
                try:
                    data = self.http.get(SEARCH_URL, params=params, headers=headers).json().get("data", {})
                    refused = 0
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 401:          # jeton expiré (1 h) : on en redemande un
                        headers = {"Authorization": f"Bearer {self._token()}", **self._ua()}
                        continue
                    refused = refused + 1 if exc.response.status_code == 429 else 0
                    log.error("[reddit] %s : HTTP %s", q, exc.response.status_code)
                    self.errors += 1
                    break
                except Exception as exc:
                    log.error("[reddit] %s : %s", q, type(exc).__name__)
                    self.errors += 1
                    break
                children = [c.get("data", {}) for c in data.get("children", [])]
                recent = [p for p in children if (p.get("created_utc") or 0) >= since]
                for p in recent:
                    if p.get("name") in seen or p.get("over_18"):
                        continue
                    seen.add(p.get("name"))
                    yield RawItem(external_id=p["name"], payload=p, query=q, flavor_id=fid)
                after = data.get("after")
                if not after or len(recent) < len(children):      # on a atteint des posts trop anciens
                    break
