import pytest

from flavortrends import analyst


class FakePublished:
    """PublishedData en mémoire (port de flavortrends.api.services.ports)."""

    def __init__(self, data):
        self._data = data

    def trends(self):
        return self._data

    def model_v2(self):
        return None

    def packet(self, slug):
        return None


def trend(fid="x", status="Stable", growth=10.0, spike=1.2, products=100, press=5, social=20, yt=1000, v2=None):
    return {
        "trend_id": fid, "aroma_name": fid.title(), "family": "epice", "status_label": status,
        "scores": {"v2_perennity_score": v2, "confidence_level": "moyenne"},
        "metrics": {"search_growth_13w_pct": growth, "search_growth_52w_pct": growth, "search_volatility_26w": 0.3,
                    "search_spike_ratio": spike, "openfoodfacts_products_count": products,
                    "openfoodfacts_brands": 10, "openfoodfacts_countries": 5, "press_mentions_30d": press,
                    "social_mentions_30d": social, "youtube_views_30d": yt},
        "product_types": [{"label": "Boissons", "share": 0.6}], "watch_points": [], "evidence": [],
        "series": {"google_trends_world_weekly": [{"week": "w", "value": 1}] * 104},
    }


@pytest.mark.parametrize("status,spike,products,expected", [
    ("En hausse : probablement passager (buzz)", 3.8, 361, "exploding"),
    ("En hausse : issue incertaine", 1.3, 5, "emerging"),
    ("En hausse : probablement durable", 1.3, 200, "growing"),
    ("En hausse saisonnière (niveau proche de l'an dernier)", 1.3, 200, "seasonal"),
    ("En baisse", 1.0, 200, "declining"),
    ("Stable", 1.0, 200, "stable"),
    ("Volume de recherche trop faible pour conclure", None, 0, "insufficient_data"),
])
def test_trend_status(status, spike, products, expected):
    assert analyst.trend_status(trend(status=status, spike=spike, products=products))[0] == expected


def test_indicateurs_rangs_relatifs():
    pop = [trend("a", press=0, social=0, yt=0, growth=-10), trend("b", press=5, social=5, yt=5, growth=0),
           trend("c", press=50, social=500, yt=10**6, growth=40)]
    top = analyst.compute_indicators(pop[2], pop)
    low = analyst.compute_indicators(pop[0], pop)
    assert top["buzz_score"] > low["buzz_score"] and top["trend_score"] > low["trend_score"]
    assert top["growth_rate"] == 40 and top["confidence_level"] == "medium"
    faible = trend("d", growth=None)
    assert analyst.compute_indicators(faible, pop + [faible])["trend_score"] is None


def test_faits_sans_etiquette_recopiable_et_complements_ecrits():
    # ce que le contrôle refuse dans un texte client ne doit pas figurer dans les faits (sinon le LLM le recopie)
    pop = [trend("a", press=0, social=0, yt=0, growth=-10), trend("b", press=5, social=5, yt=5, growth=0),
           trend("c", press=50, social=500, yt=10**6, growth=40)]
    for t in pop:
        ind = analyst.compute_indicators(t, pop)
        facts = analyst.facts_text(t, ind)
        assert not analyst.PROMPT_LEAK.search(facts), analyst.PROMPT_LEAK.search(facts).group(0)
        # « moins visible que X % » est juste : X doit être dans les faits pour ne pas passer pour une invention
        assert analyst.unsupported_numbers(f"moins visible que {100 - ind['buzz_score']} %", facts) == []
    msgs = analyst.build_messages("faits", "complete")
    assert "statut calculé" not in msgs[1]["content"].lower()


def test_controle_anti_invention():
    facts = "Recherches : +27 % sur 3 mois ; 50 327 vues YouTube ; pic 3.8 fois"
    assert analyst.unsupported_numbers("Hausse de 27 %, 50 327 vues, pic de 3,8.", facts) == []
    assert analyst.unsupported_numbers("Hausse de 45 % en 2024.", facts) == ["45", "2024"]


def test_controles_qualite():
    ind = {"trend_status": "stable"}
    facts = "Recherches : -10 % sur 3 mois ; 361 produits"
    ok = {"trend_summary": "La vanille reste stable sur les trois derniers mois.",
          "evolution_explanation": "Les recherches varient peu.", "key_drivers": ["361 produits en rayon", "sans chiffre"],
          "business_opportunity": "Hypothèse : arôme installé.", "recommendation": "Maintenir le portefeuille."}
    assert analyst.quality_problems(dict(ok), ind, facts) == []
    contradiction = {**ok, "trend_summary": "La vanille est actuellement en hausse, portée par les réseaux."}
    assert any("contredit" in p for p in analyst.quality_problems(contradiction, ind, facts))
    anglais = {**ok, "trend_summary": "Stable, but with slight fluctuations in the market.",
               "evolution_explanation": "The trend is stable, but there are slight fluctuations in the market.",
               "business_opportunity": "Given the stable trend there is an opportunity.",
               "recommendation": "Givaudan should continue to focus on developing new products."}
    assert any("français" in p for p in analyst.quality_problems(anglais, ind, facts))
    # cause extérieure inventée (cas réel, basilic, 12/11) ; une explication tirée des données reste permise
    recession = {**ok, "evolution_explanation": "La baisse reflète une récession des projets en cours."}
    assert any("extérieures" in p for p in analyst.quality_problems(dict(recession), ind, facts))
    volume = {**ok, "evolution_explanation": "La dynamique est difficile à évaluer en raison du faible volume."}
    assert analyst.quality_problems(dict(volume), ind, facts) == []
    invente = {**ok, "key_drivers": ["45 % de hausse"]}
    assert any("45" in p for p in analyst.quality_problems(invente, ind, facts))
    # fuite de prompt réelle (thym, 12/11) et étiquettes internes recopiées
    for fuite in ("Thym en baisse : 1-2 phrases qui commencent par le nom de l'arôme et reprennent le statut.",
                  "Abricot en baisse : Statut calculé : en baisse sur les trois derniers mois.",
                  "Kimchi, famille : fermente, difficile à évaluer pour le moment."):
        assert any("consignes" in p for p in analyst.quality_problems({**ok, "trend_summary": fuite}, ind, facts))


def test_validation_reponse_llm():
    ok = {"trend_summary": "Un résumé suffisamment long pour passer.",
          "evolution_explanation": "Une explication suffisamment longue pour passer.",
          "key_drivers": ["a", "b", "c", "d", "e"], "business_opportunity": "Une opportunité suffisamment longue.",
          "recommendation": "Une recommandation suffisamment longue."}
    assert len(analyst.validate_llm_output(ok)["key_drivers"]) == 4
    for court in ("", "Stable"):
        with pytest.raises(analyst.LLMError):
            analyst.validate_llm_output({**ok, "trend_summary": court})


def test_repli_si_ollama_injoignable(monkeypatch, tmp_path):
    monkeypatch.setattr(analyst, "OLLAMA_HOST", "http://127.0.0.1:9")    # port fermé
    monkeypatch.setattr(analyst, "CACHE_DIR", tmp_path)
    t = trend("curry", status="En hausse : probablement passager (buzz)", spike=3.8, v2=13)
    r = analyst.insight(t, [t], "2026-11-12", refresh=True)
    assert r["generated_by"] == "fallback" and "injoignable" in r["llm_error"]
    assert r["trend_status"] == "exploding" and r["perennity_score_v2"] == 13
    assert r["trend_summary"] and r["recommendation"] and r["data_limitations"]
    assert not list(tmp_path.iterdir())          # un repli n'est pas mis en cache


def test_routes_api_sans_llm(monkeypatch):
    from fastapi.testclient import TestClient

    from flavortrends.api import app
    from flavortrends.api.repositories.flavor_ids import TaxonomyIds
    from flavortrends.api.v2.deps import get_published_data
    t = trend("curry", status="En hausse : probablement passager (buzz)", spike=3.8, v2=13)
    t.update({"main_product_type": "boissons"})
    app.dependency_overrides[get_published_data] = lambda: FakePublished({"generated_at": "2026-11-12", "count": 1,
                                                                          "trends": [t]})
    c, curry = TestClient(app), TaxonomyIds().id_of("curry")
    ind = c.get("/api/v2/ai/indicators").json()
    assert ind[0]["momentum"] == "exploding" and ind[0]["flavor_id"] == curry
    assert ind[0]["v2_durable_probability"] == 0.13                               # 0-100 → 0-1
    r = c.get(f"/api/v2/flavors/{curry}/insight?use_llm=false").json()
    assert r["generated_by"] == "fallback" and r["momentum"] == "exploding"
    assert "growth_13w" in r["indicator_definitions"] and "trend_status" not in r["indicator_definitions"]
    assert c.get("/api/v2/flavors/9999/insight").json()["code"] == "flavor_not_found"
    assert c.get(f"/api/v2/flavors/{curry}/insight?focus=nimporte").status_code == 422
    app.dependency_overrides.clear()


def test_refresh_repete_ne_relance_pas_l_ia(monkeypatch, tmp_path):
    """Protection de l'API publique : refresh=true répété ne doit pas relancer Ollama avant 10 minutes."""
    monkeypatch.setattr(analyst, "CACHE_DIR", tmp_path)
    t = trend("curry", status="En hausse : probablement passager (buzz)", spike=3.8, v2=13)
    (tmp_path / "curry__complete.json").write_text(
        '{"trend_id": "curry", "data_generated_at": "2026-11-12", "model": "%s", "trend_summary": "cache"}'
        % analyst.LLM_MODEL, encoding="utf-8")
    appels = []
    monkeypatch.setattr(analyst, "call_llm", lambda m: appels.append(1) or ({}, ""))
    r = analyst.insight(t, [t], "2026-11-12", refresh=True)
    assert r["cached"] and r["refresh_ignored"] and not appels


def test_ia_occupee_repli_immediat(monkeypatch):
    monkeypatch.setattr(analyst, "LLM_BUSY_WAIT", 0.01)
    analyst._llm_lock.acquire()
    try:
        with pytest.raises(analyst.LLMError, match="occupé"):
            analyst.call_llm([{"role": "user", "content": "x"}])
    finally:
        analyst._llm_lock.release()


def test_erreur_interne_sans_detail(monkeypatch):
    from fastapi.testclient import TestClient

    from flavortrends.api import app
    from flavortrends.api.v2.deps import get_published_data

    class Broken(FakePublished):
        def trends(self):
            raise RuntimeError("postgresql://utilisateur@hote-secret:5432")
    app.dependency_overrides[get_published_data] = lambda: Broken({})
    r = TestClient(app, raise_server_exceptions=False).get("/api/v2/flavors")
    app.dependency_overrides.clear()
    assert r.status_code == 500 and "hote-secret" not in r.text and r.json()["code"] == "internal_error"
