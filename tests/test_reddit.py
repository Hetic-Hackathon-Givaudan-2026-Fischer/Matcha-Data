from dataclasses import replace
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from flavortrends.cleaning.mappers import Context, map_reddit
from flavortrends.collectors.reddit import Reddit
from flavortrends.config import ConfigError, load_settings
from flavortrends.taxonomy import Flavor


class FakeResp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def json(self):
        return self._d


class FakeReddit:
    """Deux pages : 2 posts récents, puis 1 récent + 1 trop ancien (arrêt de la pagination)."""

    def __init__(self):
        self.calls = []

    def post(self, url, **kw):
        return FakeResp({"access_token": "jeton"})

    def get(self, url, params=None, headers=None, **kw):
        self.calls.append(params)
        now = datetime.now(timezone.utc).timestamp()
        if not params.get("after"):
            children = [{"data": {"name": "t3_a", "created_utc": now - 3600, "title": "Matcha latte", "over_18": False}},
                        {"data": {"name": "t3_b", "created_utc": now - 7200, "title": "Matcha cake", "over_18": True}}]
            return FakeResp({"data": {"children": children, "after": "t3_b"}})
        children = [{"data": {"name": "t3_c", "created_utc": now - 9000, "title": "Matcha ice cream"}},
                    {"data": {"name": "t3_d", "created_utc": now - 30 * 86400, "title": "ancien"}}]
        return FakeResp({"data": {"children": children, "after": "t3_d"}})


def collector(http, **settings):
    r = Reddit.__new__(Reddit)
    r.settings = replace(load_settings(), **{"reddit_client_id": "id", "reddit_client_secret": "secret", **settings})
    r.http, r.errors, r.truncated = http, 0, False
    return r


def test_collecte_reddit_fenetre_et_contenu_adulte():
    fl = [Flavor("matcha", "Matcha", "Matcha", "the", aliases={"fr": ("matcha",), "en": ("matcha",)})]
    http = FakeReddit()
    items = list(collector(http).fetch(fl, ["fr", "en"], days=3))
    assert [i.external_id for i in items] == ["t3_a", "t3_c"]      # t3_b (adulte) et t3_d (trop ancien) exclus
    assert len(http.calls) == 2                                     # même terme en fr et en en : interrogé une fois


def test_sans_identifiants_source_ignoree():
    r = collector(FakeReddit(), reddit_client_id="")
    with pytest.raises(ConfigError):
        r._token()


def test_arret_apres_refus_repetes():
    class Refuse(FakeReddit):
        def get(self, url, params=None, headers=None, **kw):
            self.calls.append(params)
            resp = httpx.Response(429, request=httpx.Request("GET", url))
            raise httpx.HTTPStatusError("429", request=resp.request, response=resp)
    fl = [Flavor(f"a{i}", f"A{i}", f"A{i}", "x", aliases={"fr": (f"a{i}",), "en": (f"a{i}",)}) for i in range(20)]
    r = collector(Refuse())
    assert list(r.fetch(fl, ["en"])) == [] and r.truncated and len(r.http.calls) == 3


def test_transformation_sans_pseudo_ni_lien():
    row = {"id": 1, "source_id": "reddit", "external_id": "t3_a", "query": "matcha", "flavor_id": "matcha",
           "fetched_at": datetime.now(timezone.utc),
           "payload": {"created_utc": (datetime.now(timezone.utc) - timedelta(hours=2)).timestamp(),
                       "title": "My matcha latte recipe", "selftext": "Whisk the matcha first, then add milk.",
                       "author": "real_username", "author_fullname": "t2_xyz", "score": 42, "num_comments": 7,
                       "permalink": "/r/tea/comments/abc/my_matcha/"}}
    m = map_reddit(row, Context(salt="sel-de-test-assez-long", alias_index={}))
    assert m.kind == "document" and m.record["url"] is None
    assert "real_username" not in str(m.record) and m.record["author_hash"]
    assert m.record["engagement"] == {"score": 42, "comments": 7}


def test_posts_reddit_supprimes_apres_30_jours():
    from flavortrends.maintenance import purge_reddit

    class Conn:
        def __init__(self):
            self.sql, self.committed = None, False

        def execute(self, sql, params):
            self.sql, self.params = sql, params

            class R:
                rowcount = 5
            return R()

        def commit(self):
            self.committed = True
    c = Conn()
    assert purge_reddit(c, 30) == 5 and c.committed
    assert "source_id = 'reddit'" in c.sql and c.params == (30,)        # seulement Reddit, rien d'autre
    assert load_settings().reddit_retention_days == 30


def test_identification_au_format_reddit():
    r = collector(FakeReddit(), reddit_username="flavortrends_bot")
    assert r._ua()["User-Agent"] == "python:flavortrends:v0.1 (by /u/flavortrends_bot)"


def test_mots_cles_devvit_synchronises_avec_la_taxonomie():
    """reddit_devvit/keywords.ts doit contenir exactement les mots-clés FR/EN de la taxonomie."""
    import re
    from pathlib import Path

    from flavortrends.taxonomy import read_csv
    ts = (Path(__file__).resolve().parents[1] / "reddit_devvit" / "flavortrends-rd" / "src" / "server" / "flavortrends" / "keywords.ts").read_text(encoding="utf-8")
    got = set(re.findall(r'\{ keyword: "([^"]+)", flavorId: "([a-z_]+)" \}', ts))
    expected = {(f.term(lang), f.flavor_id) for f in read_csv() for lang in ("fr", "en")}
    assert got == expected, "taxonomie modifiée : relancer python scripts/generate_devvit_keywords.py"
