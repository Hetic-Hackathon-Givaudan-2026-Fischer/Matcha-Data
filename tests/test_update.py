from datetime import date

import numpy as np
import pandas as pd

from flavortrends import cli
from flavortrends import update as up


def frame(months, geos=("FR", "JP"), flavors=("matcha", "yuzu"), noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for g in geos:
        for f in flavors:
            base = 40 + 20 * np.sin(np.arange(len(months)) / 6) + np.arange(len(months)) * 0.1
            for d, v in zip(months, base + rng.normal(0, noise, len(months))):
                rows.append({"geo": g, "flavor_id": f, "date": d, "value": float(v)})
    return pd.DataFrame(rows)


def test_mois_complet_et_besoin_de_mise_a_jour(tmp_path):
    assert up.latest_complete_month(date(2026, 11, 19)) == pd.Timestamp("2026-10-01")
    assert up.latest_complete_month(date(2027, 1, 2)) == pd.Timestamp("2026-12-01")
    p = tmp_path / "t.parquet"
    frame(pd.date_range("2020-01-01", "2026-10-01", freq="MS")).to_parquet(p)
    assert not up.needs_update(date(2026, 11, 19), p)        # octobre est déjà là
    assert up.needs_update(date(2026, 12, 3), p)             # novembre est complet : à récupérer


def test_nouvelle_version_controlee_avant_remplacement():
    old = frame(pd.date_range("2020-01-01", "2026-10-01", freq="MS"))
    new = frame(pd.date_range("2020-01-01", "2026-11-01", freq="MS"), noise=0.5, seed=1)
    ok = up.validate(new, old)
    assert ok.ok and ok.last_month == "2026-11" and ok.median_r > 0.9
    partial = new[new["geo"] == "FR"]                                     # une zone entière manque
    assert not up.validate(partial, old).ok
    stale = frame(pd.date_range("2020-01-01", "2026-10-01", freq="MS"))   # pas de mois nouveau
    assert any("aucun mois" in p for p in up.validate(stale, old).problems)
    other = frame(pd.date_range("2020-01-01", "2026-11-01", freq="MS"), noise=30, seed=2)   # courbes sans rapport
    assert not up.validate(other, old).ok


def test_commande_actualiser():
    p = cli.build_parser()
    a = p.parse_args(["actualiser", "--sans-collecte", "--llm", "qwen2.5:7b"])
    assert a.func is cli.cmd_update and a.sans_collecte and a.llm == "qwen2.5:7b"
