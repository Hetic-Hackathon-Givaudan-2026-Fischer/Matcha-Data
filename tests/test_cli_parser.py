import argparse

from flavortrends import cli


def test_toutes_les_commandes_se_chargent():
    """Chaque sous-commande doit pointer vers une fonction existante (évite une commande supprimée par erreur)."""
    parser = cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert {"history", "backtest", "leadlag", "discover", "spike2-build", "serve"} <= set(sub.choices)
    for name, sp in sub.choices.items():
        assert callable(sp.get_default("func")), name


def test_collecte_continue_apres_coupure_de_connexion(monkeypatch):
    """Une coupure Supabase pendant une source ne doit pas empêcher les sources suivantes."""
    import argparse
    from contextlib import contextmanager

    import psycopg

    from flavortrends import cli
    from flavortrends.collectors.base import RunResult

    opened = []

    @contextmanager
    def fake_connect(settings):
        opened.append(1)
        yield object()

    def fake_collect(conn, settings, name, args):
        if name == "google_news":
            raise psycopg.OperationalError("the connection is lost")
        return RunResult(name, 1, "success", 1, 1, 0)

    monkeypatch.setattr(cli, "connect", fake_connect)
    monkeypatch.setattr(cli, "collect_one", fake_collect)
    monkeypatch.setattr(cli, "DAILY", ["rss", "google_news", "youtube"])
    settings = argparse.Namespace(disabled_sources=[])
    code = cli.cmd_collect(argparse.Namespace(source="all"), settings)
    assert code == 1 and len(opened) == 2      # reconnexion après la coupure, youtube traité


def test_commandes_jour5():
    from flavortrends import cli
    p = cli.build_parser() if hasattr(cli, "build_parser") else None
    if p is None:
        import pytest
        pytest.skip("pas de build_parser")
    assert p.parse_args(["forecast", "--courbes-seules"]).func is cli.cmd_forecast
    assert p.parse_args(["observatoire"]).func is cli.cmd_observatoire
