from dataclasses import replace

import httpx

from flavortrends.collectors.youtube import YouTube
from flavortrends.config import load_settings
from flavortrends.taxonomy import Flavor


class Refuse:
    """Google répond toujours « trop de requêtes » (429), même après les reprises automatiques."""

    def __init__(self):
        self.calls = 0

    def get(self, url, **kw):
        self.calls += 1
        resp = httpx.Response(429, request=httpx.Request("GET", url), text="rateLimitExceeded")
        raise httpx.HTTPStatusError("429", request=resp.request, response=resp)


def test_arret_apres_trois_refus_d_affilee():
    flavors = [Flavor(f"a{i}", f"A{i}", f"A{i}", "x", aliases={"fr": (f"a{i}",), "en": (f"a{i}",)}) for i in range(40)]
    yt = YouTube.__new__(YouTube)           # pas de connexion à la base : on teste seulement fetch()
    yt.settings = replace(load_settings(), youtube_api_key="cle-de-test", youtube_unit_budget=9000)
    yt.http, yt.errors, yt.truncated = Refuse(), 0, False
    items = list(yt.fetch(flavors, ["en"], days=3))
    assert items == [] and yt.truncated
    assert yt.http.calls == YouTube.MAX_CONSECUTIVE_429    # 3 recherches, pas 40
