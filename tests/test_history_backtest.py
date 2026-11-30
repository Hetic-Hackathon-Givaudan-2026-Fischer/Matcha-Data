from datetime import date

import numpy as np
import pandas as pd
import pytest

from flavortrends import backtest as bt
from flavortrends import history as h
from flavortrends.taxonomy import Flavor


def flavor(fid):
    return Flavor(fid, fid.title(), fid.title(), "fruits", wiki_en=fid.title(), aliases={"en": (fid,), "fr": (fid,)})


# --------------------------------------------------------------------------- history
def test_semaine_commence_le_dimanche():
    d = pd.Series(pd.to_datetime(["2026-11-15", "2026-11-16", "2026-11-21"]))   # dimanche, lundi, samedi
    assert list(h.week_start(d).dt.strftime("%Y-%m-%d")) == ["2026-11-15"] * 3


def test_groupes_par_popularite_stables():
    pop = {"a": 10, "b": 50, "c": 50, "d": 1}
    assert h.build_groups(["a", "b", "c", "d"], pop, size=2) == [["b", "c"], ["a", "d"]]


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._d = status, data

    def json(self):
        return self._d


class FakeHttp:
    def get(self, url, **kw):
        if "Inconnu" in url:
            return FakeResp(404, {})
        days = pd.date_range("2026-11-01", "2026-11-14")      # 2 semaines complètes (dim. -> sam.)
        return FakeResp(200, {"items": [{"timestamp": d.strftime("%Y%m%d00"), "views": 10} for d in days]})


def test_wikipedia_hebdomadaire():
    ent = {"yuzu": {"titles": {"en": "Yuzu", "ja": "ユズ"}}, "x": {"titles": {"en": "Inconnu"}}}
    w = h.collect_wikipedia(FakeHttp(), ent, langs=["en", "ja"], start=date(2026, 11, 1), end=date(2026, 11, 14))
    assert set(w["lang"]) == {"en", "ja"} and set(w["flavor_id"]) == {"yuzu"}
    assert list(w[w["lang"] == "en"]["views"]) == [70, 70] and (w["days"] == 7).all()


class FakeTrends:
    def __init__(self, fail_after=None):
        self.calls, self.fail_after = 0, fail_after

    same_everywhere = False

    def build_payload(self, kws, timeframe, geo, gprop=""):
        self.kws, self.geo = kws, geo

    def interest_over_time(self):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise Exception("The request failed: Google returned a response with code 429")
        idx = pd.date_range("2026-10-04", periods=4, freq="W-SUN")
        off = 0.0 if self.same_everywhere else float(sum(map(ord, self.geo)) % 7)   # chaque zone a ses valeurs
        df = pd.DataFrame({k: [10.0 + off, 20.0, 30.0, 40.0] for k in self.kws}, index=idx)
        df["isPartial"] = [False, False, False, True]
        return df


def test_trends_reprise_et_arret_si_bloque(tmp_path):
    fl = [flavor(x) for x in "abcdefg"]                       # 7 arômes -> 2 lots par zone
    ent = {"a": {"mid": "/m/a"}}
    req = FakeTrends(fail_after=3)
    th = h.TrendsHistory(fl, ent, pd.DataFrame(), out_dir=tmp_path, min_interval=0, trend_req=req,
                         sleep=lambda s: None, max_blocks=2)
    rep = th.run(["FR", "JP", "KR"], ["5y"])
    assert rep.done == 3 and rep.stopped                      # 3 requêtes OK puis Google bloque
    th2 = h.TrendsHistory(fl, ent, pd.DataFrame(), out_dir=tmp_path, min_interval=0, trend_req=FakeTrends(),
                          sleep=lambda s: None)
    rep2 = th2.run(["FR", "JP", "KR"], ["5y"])
    assert rep2.skipped == 3 and rep2.done == 3               # la relance reprend où elle s'était arrêtée
    df = th2.combine()["5y"]
    assert df["flavor_id"].nunique() == 7 and len(df) == 7 * 3 * 3      # 3 zones, semaine partielle exclue
    assert set(df[df["flavor_id"] == "a"]["kind"]) == {"topic"} and set(df[df["flavor_id"] == "b"]["kind"]) == {"term"}


# --------------------------------------------------------------------------- backtest
def weekly(values, start="2020-01-05"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="W-SUN"), dtype=float)


def test_alerte_et_avance_sur_une_vraie_hausse():
    v = [20.0] * 100 + list(np.linspace(20, 60, 30)) + [60.0] * 60      # hausse durable à partir de la semaine 100
    eps = bt.episodes(weekly(v))
    assert len(eps) == 1
    e = eps[0]
    assert 100 < (e["first_alert"] - weekly(v).index[0]).days // 7 < 130   # alerte pendant la montée
    assert e["lead_weeks"] > 0 and e["peak_level"] > e["alert_level"]


def test_pas_d_alerte_sur_une_courbe_saisonniere():
    season = [20 + 15 * max(0, np.sin(2 * np.pi * i / 52)) for i in range(260)]   # même pic chaque année
    s = weekly(season)
    assert bt.episodes(s) == []
    assert bt.big_peaks(s) == []        # un pic qui revient chaque année n'est pas un « gros pic »


def test_backtest_complet_sur_series_synthetiques():
    rng = np.random.default_rng(0)
    series = {}
    for k in range(12):
        base = [20.0] * 90
        up = list(np.linspace(20, 70, 20))
        after = [70.0] * 60 if k % 2 == 0 else list(np.linspace(70, 21, 20)) + [21.0] * 40   # durable / buzz
        series[("FR", f"a{k}")] = weekly(np.array(base + up + after) + rng.normal(0, 0.5, 170))
    res = bt.run(series)
    s = res.summary
    assert s["episodes"] >= 12 and "gain_3_6_mois_hasard" in s and "gain_3_6_mois_apres_alerte" in s
    assert {"label", "p_durable"} <= set(res.episodes.columns)
    assert set(res.episodes["label"].dropna()) == {"perenne", "buzz"}
    assert any("Épisodes" in line for line in bt.fmt_summary(s))


@pytest.mark.parametrize("vals,expected", [([20.0] * 70, False), ([10.0] * 52 + [10.0] * 13 + [10.0] * 0, False)])
def test_alert_at_plat(vals, expected):
    assert bt.alert_at(np.array(vals), len(vals)) is expected


def test_pic_isole_de_wikipedia_plafonne():
    days = pd.date_range("2026-01-01", periods=60)
    views = [100] * 60
    views[30] = 5000                                         # un robot : 50 × la normale un seul jour
    out = h.clip_spikes(pd.DataFrame({"day": days, "views": views}))
    assert out["views"].max() == 500 and out["clipped"].sum() == 4500
    assert (out["views"].drop(index=30) == 100).all()


def test_recollecte_prioritaire(tmp_path):
    fl = [flavor(x) for x in "abcdefg"]
    th = h.TrendsHistory(fl, {}, pd.DataFrame(), out_dir=tmp_path, min_interval=0, trend_req=FakeTrends(),
                         sleep=lambda s: None)
    th.run(["FR"], ["5y"])
    th2 = h.TrendsHistory(fl, {"a": {"mid": "/m/a"}}, pd.DataFrame(), out_dir=tmp_path, min_interval=0,
                          trend_req=FakeTrends(), sleep=lambda s: None)
    rep = th2.run(["FR"], ["5y"], only=["a"])
    assert rep.done == 1
    df = th2.combine()["5y"]
    assert set(df[df["flavor_id"] == "a"]["kind"]) == {"topic"} and len(df) == 7 * 3   # pas de doublon pour « a »


def test_donnees_d_une_autre_zone_rejetees(tmp_path):
    """Google a déjà renvoyé les données de l'Australie pour une requête « monde » : on les refuse."""
    fl = [flavor(x) for x in "abcde"]
    same = FakeTrends()
    same.same_everywhere = True                             # mêmes valeurs quelle que soit la zone demandée
    th = h.TrendsHistory(fl, {}, pd.DataFrame(), out_dir=tmp_path, min_interval=0, trend_req=same,
                         sleep=lambda s: None)
    rep = th.run(["AU", "WORLD"], ["5y"])
    assert rep.done == 1 and rep.failed == 1
    assert (tmp_path / "AU" / "5y_b00.parquet").exists() and not (tmp_path / "WORLD" / "5y_b00.parquet").exists()
