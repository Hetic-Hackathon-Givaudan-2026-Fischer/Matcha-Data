from dataclasses import replace
from datetime import datetime, timezone

from flavortrends import freshness
from flavortrends.config import load_settings


class FakeConn:
    """Aucune collecte en base : seules les règles de configuration décident du niveau."""

    def execute(self, sql, *a):
        class R:
            def __iter__(self):
                return iter([])

            def fetchone(self):
                return {"mb": 100.0}
        return R()


def test_source_desactivee_et_pinterest_sans_veille(tmp_path, monkeypatch):
    monkeypatch.setattr(freshness, "ROOT", tmp_path)
    s = replace(load_settings(), disabled_sources=("gdelt",), pinterest_access_token="")
    items = {i["source_id"]: i for i in freshness.check(FakeConn(), s, now=datetime.now(timezone.utc))}
    assert items["gdelt"]["level"] == "info" and "désactivée" in items["gdelt"]["message"]
    assert items["pinterest"]["level"] == "info"            # pas de clé, pas de veille : pas d'alerte inutile
    assert items["wikipedia_pageviews"]["level"] == "alert"  # une vraie source jamais collectée reste en alerte


def test_veille_pinterest_vide_ne_compte_pas(tmp_path):
    d = tmp_path / "data" / "manual" / "pinterest"
    d.mkdir(parents=True)
    (d / "veille.csv").write_text("date;region;keyword\n", encoding="utf-8")
    assert not freshness._has_manual_rows(d)
    (d / "veille.csv").write_text("date;region;keyword\n2026-11-17;FR;matcha\n", encoding="utf-8")
    assert freshness._has_manual_rows(d)


def test_pseudos_masques_dans_les_preuves():
    from flavortrends import spike2
    t = "The secret flavor of White Monster is grapefruit @GregLaVecchia @theicedcoffeehour #shorts"
    m = spike2.mask_handles(t)
    assert "GregLaVecchia" not in m and m.count("@…") == 2 and "grapefruit" in m
    assert spike2.mask_handles("contact : jean.dupont@mail.fr") == "contact : [e-mail]"
    assert not any("pseudo" in i for i in spike2.check_packet(m))
    assert any("pseudo" in i for i in spike2.check_packet(t))


def test_fenetre_de_rattrapage_apres_pc_eteint():
    from datetime import timedelta

    from flavortrends.cli import catchup_days

    class Conn:
        def __init__(self, t):
            self.t = t

        def execute(self, *a):
            t = self.t

            class R:
                def fetchone(self):
                    return {"t": t}
            return R()
    now = datetime.now(timezone.utc)
    assert catchup_days(Conn(now - timedelta(hours=20)), "bluesky", 2) == 2        # nuit normale
    assert catchup_days(Conn(now - timedelta(days=5)), "bluesky", 2) == 6          # PC éteint 5 jours : rattrapé
    assert catchup_days(Conn(now - timedelta(days=90)), "bluesky", 2) == 30        # plafond
    assert catchup_days(Conn(None), "bluesky", 2) == 2                             # jamais collecté


def test_reddit_devvit_en_attente_n_alerte_pas():
    s = replace(load_settings(), reddit_via_devvit=True)
    items = {i["source_id"]: i for i in freshness.check(FakeConn(), s, now=datetime.now(timezone.utc))}
    assert items["reddit"]["level"] == "info" and "en attente" in items["reddit"]["message"]
