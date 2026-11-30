import zipfile

import pandas as pd

from flavortrends import launches as la
from flavortrends import trade
from flavortrends.taxonomy import Flavor


def flavors():
    return [Flavor("matcha", "Matcha", "Matcha", "the", aliases={"fr": ("matcha",), "en": ("matcha",)}),
            Flavor("vanilla", "Vanille", "Vanilla", "epice", aliases={"fr": ("vanille",), "en": ("vanilla",)})]


# --------------------------------------------------------------------------- commerce
def comtrade_rows():
    months = pd.date_range("2023-01-01", periods=24, freq="MS")
    rows = []
    for i, m in enumerate(months):
        rows.append({"country": "FR", "month": m, "hs": "090210", "flow": "M", "kg": 100.0 * (1 + (i >= 12)), "usd": 1.0})
        rows.append({"country": "FR", "month": m, "hs": "090220", "flow": "M", "kg": 10.0, "usd": 1.0})
        rows.append({"country": "FR", "month": m, "hs": "090510", "flow": "X", "kg": 5.0, "usd": 1.0})
    return pd.DataFrame(rows)


def test_serie_commerce_additionne_les_codes_de_l_arome():
    s = trade.flavor_series(comtrade_rows(), flow="M", measure="kg")
    assert set(s["flavor_id"]) == {"matcha"}                  # la vanille n'a que des exportations
    assert s[s["month"] == "2023-01-01"]["value"].iloc[0] == 110.0


def test_croissance_12_mois():
    g = trade.growth_table(trade.flavor_series(comtrade_rows(), "M", "kg"))
    assert round(g.iloc[0]["growth_12m"], 3) == round(2520 / 1320 - 1, 3)   # (200 + 10) x 12 vs (100 + 10) x 12


def test_codes_partages_documentes():
    for code in ("080550", "080450", "090210"):
        assert code in trade.SHARED
    assert len(trade.HS_CODES) >= 40


# --------------------------------------------------------------------------- lancements
OFF_TSV = ("code\tcreated_t\tcountries_tags\tproduct_name\tgeneric_name\tingredients_text\n"
           "1\t1704067200\ten:france,en:japan\tMatcha latte\t\tsucre, vanille\n"      # 2024-01 : matcha seulement
           "2\t1704067200\ten:france\tBiscuit chocolat\t\tvanille\n"                 # vanille dans les ingrédients
           "3\t1706745600\ten:belgium\tGlace vanille\t\t\n"                          # 2024-02, pays non suivi
           "4\tpas-une-date\ten:france\tMatcha\t\t\n")


def test_lancements_off_nom_seulement_et_totaux():
    c = la.Counts()
    la.count_off(iter(OFF_TSV.splitlines()), flavors(), c)
    n, t = c.frames()
    fr = n[(n["country"] == "FR")]
    assert list(fr["flavor_id"]) == ["matcha"]                # la vanille des ingrédients ne compte pas
    assert set(n[n["country"] == "ALL"]["flavor_id"]) == {"matcha", "vanilla"}
    tot = t.set_index(["country", "month"])["n_total"]
    assert tot[("FR", pd.Timestamp("2024-01-01"))] == 2 and tot[("JP", pd.Timestamp("2024-01-01"))] == 1
    share = la.share_series(n, t, "off", "FR", "matcha", robust=False)
    assert share[pd.Timestamp("2024-01-01")] == 500.0          # 1 produit sur 2 -> 500 pour 1 000


def test_lancements_usda(tmp_path):
    z = tmp_path / "branded.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("x/food.csv", "fdc_id,data_type,description\n1,branded_food,MATCHA GREEN TEA LATTE\n"
                                  "2,branded_food,VANILLA ICE CREAM\n3,branded_food,PLAIN WATER\n"
                                  "4,branded_food,MATCHA GREEN TEA LATTE\n")
        zf.writestr("x/branded_food.csv", "fdc_id,gtin_upc,available_date,market_country\n"
                                          "1,111,2024-03-15,United States\n2,222,2024-03-02,United States\n"
                                          "3,333,2024-04-01,\n"
                                          "4,111,2025-06-01,United States\n")      # republication du produit 111
    c = la.Counts()
    la.count_usda(z, flavors(), c)
    n, t = c.frames()
    assert set(n[n["country"] == "US"]["flavor_id"]) == {"matcha", "vanilla"}
    assert t[(t["country"] == "US")]["n_total"].sum() == 3          # 111 compté une seule fois, à sa 1re date
    assert set(t[t["country"] == "US"]["month"].dt.strftime("%Y-%m")) == {"2024-03", "2024-04"}


# --------------------------------------------------------------------------- découverte
def test_decouverte_garde_seulement_les_nouveaux():
    from flavortrends import discovery
    choc = Flavor("chocolate", "Chocolat", "Chocolate", "cacao", aliases={"fr": ("chocolat",), "en": ("chocolate",)})

    class Fake:
        def build_payload(self, kws, timeframe, geo):
            self.kw = kws[0]

        def related_queries(self):
            rows = pd.DataFrame({"query": ["dubai chocolate ice cream", "matcha latte", "ube ice cream", "ice cream near me"],
                                 "value": ["Breakout", 250, 400, 120]})
            return {self.kw: {"rising": rows, "top": None}}

    res = discovery.collect(flavors() + [choc], trend_req=Fake(), interval=0, seeds={"US": ["ice cream"]}, sleep=lambda s: None)
    cands = [c["candidate"] for c in res["candidates"]]
    assert cands[0] in ("dubai chocolate", "ube") and "dubai chocolate" in cands and "ube" in cands
    assert "matcha" in res["known_flavors_rising"]          # déjà suivi : signalé à part
    assert not any(c in ("", "near me") for c in cands)
    dubai = next(c for c in res["candidates"] if c["candidate"] == "dubai chocolate")
    assert dubai["related"] == ["chocolate"]                 # variante nouvelle d'un arôme suivi
    v = discovery.validate(res, ["Ube Halaya Jam"] * 5 + ["Dubai Chocolate Bar"] * 2)
    assert [c["candidate"] for c in v["candidates_validated"]] == ["ube"]     # 2 produits < 5 : écarté


def test_decouverte_japonais_et_noms_locaux():
    from flavortrends import discovery
    assert discovery.norm("抹茶ラテ") == "抹茶ラテ" and discovery.norm("Pistazien-Eis") == "pistazien eis"
    assert discovery.candidate_words("ほうじ茶ラテ", "ラテ") == "ほうじ茶"
    known = discovery.KnownFlavors(flavors(), {"matcha": {"titles": {"ja": "抹茶", "ko": "말차"}}})
    assert known.find("抹茶ラテ 作り方") == ["matcha"] and known.find("말차 라떼") == ["matcha"]
    hits = [{"geo": "JP", "seed": "ラテ", "query": "抹茶ラテ", "rising": 300},
            {"geo": "JP", "seed": "ラテ", "query": "ほうじ茶ラテ", "rising": 500}]
    ranked, rising = discovery.classify(hits, known)
    assert "matcha" in rising and [c["candidate"] for c in ranked] == ["ほうじ茶"]
    split = discovery.KnownFlavors(flavors(), {"matcha": {"titles": {"ko": "말차"}}})
    _, rising = discovery.classify([{"geo": "KR", "seed": "라떼", "query": "말 차 라떼", "rising": 100}], split)
    assert "matcha" in rising                                # mot coupé par Google, reconnu quand même


def test_part_robuste_exclut_les_imports_massifs():
    months = pd.date_range("2020-01-01", periods=24, freq="MS")
    totals = pd.DataFrame({"source": "off", "country": "FR", "month": months, "n_total": 1000})
    totals.loc[15, "n_total"] = 50_000                       # import massif d'un distributeur
    counts = pd.DataFrame({"source": "off", "country": "FR", "month": months, "flavor_id": "matcha", "n": 10})
    counts.loc[15, "n"] = 5_000                              # dont 10 % de matcha : ce n'est pas une tendance
    assert list(la.bulk_months(totals, "off", "FR")) == [months[15]]
    raw = la.share_series(counts, totals, "off", "FR", "matcha", robust=False)
    rob = la.share_series(counts, totals, "off", "FR", "matcha")
    assert raw[months[15]] == 100.0                          # part brute faussée (10 x la normale)
    assert rob.dropna().round(6).eq(10.0).all()              # part robuste : stable à 10 pour 1 000


def test_fenetre_12_mois_avec_mois_vides():
    """Un mois sans aucun nouveau produit compte quand même dans la fenêtre de 12 mois."""
    months = pd.date_range("2020-01-01", periods=30, freq="MS")
    kept = [m for i, m in enumerate(months) if i % 3 != 1]          # 1 mois sur 3 sans aucun produit
    totals = pd.DataFrame({"source": "off", "country": "KR", "month": kept, "n_total": 100})
    counts = pd.DataFrame({"source": "off", "country": "KR", "month": kept, "flavor_id": "ube", "n": 1})
    s = la.share_series(counts, totals, "off", "KR", "ube")
    assert s.index.equals(pd.date_range(kept[0], kept[-1], freq="MS"))   # période continue
    assert s.index.name == "month" and "month" in s.reset_index().columns    # utilisé par la table unique
    assert s.dropna().round(6).eq(10.0).all()


def test_table_unique_bout_en_bout():
    """La table unique s'assemble avec toutes les sources (régression du 17/11 : index sans nom -> KeyError)."""
    from flavortrends import quality
    weeks = pd.date_range("2022-01-02", periods=120, freq="W-SUN")
    t5 = pd.DataFrame({"geo": "FR", "flavor_id": "matcha", "date": weeks, "value": 50.0})
    months = pd.date_range("2020-01-01", periods=40, freq="MS")
    tall = pd.DataFrame({"geo": "FR", "flavor_id": "matcha", "date": months, "value": 40.0})
    wiki = pd.DataFrame({"flavor_id": "matcha", "lang": "fr", "article": "Matcha", "week": weeks, "views": 100,
                         "days": 7, "clipped": 0})
    totals = pd.DataFrame({"source": "off", "country": "FR", "month": months, "n_total": 1000})
    counts = pd.DataFrame({"source": "off", "country": "FR", "month": months, "flavor_id": "matcha", "n": 5})
    ct = pd.DataFrame({"country": "FR", "month": months, "hs": "090210", "flow": "M", "kg": 10.0, "usd": 1.0})
    p = quality.build_panel(t5, tall, wiki, counts, totals, ct)
    assert not p.duplicated(["geo", "flavor_id", "month"]).any()
    assert {"search_monthly", "wiki_share", "launch_share", "imports_kg"} <= set(p.columns)
    assert p["launch_share"].notna().any() and p["imports_kg"].notna().any() and p["wiki_share"].notna().any()
