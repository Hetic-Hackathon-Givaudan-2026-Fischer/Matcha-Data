"""Rédaction IA reprenable : ne refait rien quand tout est rédigé, reprend sinon."""
import json

from flavortrends import cli, llmjob


def test_etat_et_mois_de_donnees(tmp_path):
    (tmp_path / "data/sample/forecast").mkdir(parents=True)
    (tmp_path / "data/sample/forecast/previsions.json").write_text(
        json.dumps([{"last_month": "2026-09-01"}, {"last_month": "2026-10-01"}]), encoding="utf-8")
    assert llmjob.data_month(tmp_path) == "2026-10"
    st = tmp_path / "etat.json"
    assert llmjob.read_state(st) == {}                      # jamais lancé
    llmjob.write_state({"mois_donnees": "2026-10", "modele": "m", "termine": False}, st)
    assert not llmjob.done(llmjob.read_state(st), "2026-10", "m")      # interrompu : à reprendre
    llmjob.write_state({"mois_donnees": "2026-10", "modele": "m", "termine": True}, st)
    s = llmjob.read_state(st)
    assert llmjob.done(s, "2026-10", "m")
    assert not llmjob.done(s, "2026-11", "m") and not llmjob.done(s, "2026-10", "autre")   # nouveau mois / modèle


def test_etapes_et_commande(monkeypatch):
    assert llmjob.steps("m")[0] == ["scenarios", "--geo", "WORLD", "--all", "--model", "m"]
    assert llmjob.steps("m")[-1] == ["observatoire"] and ["insights", "--all"] in llmjob.steps("m")
    a = cli.build_parser().parse_args(["redaction-ia", "--model", "qwen2.5:7b"])
    assert a.func is cli.cmd_llm_texts and a.model == "qwen2.5:7b"
    # déjà terminé pour ce mois et ce modèle : rien n'est lancé
    monkeypatch.setattr(llmjob, "data_month", lambda: "2026-10")
    monkeypatch.setattr(llmjob, "read_state", lambda: {"mois_donnees": "2026-10", "modele": "m", "termine": True})
    monkeypatch.setattr(cli, "main", lambda st: (_ for _ in ()).throw(AssertionError("ne doit rien lancer")))
    assert cli.cmd_llm_texts(cli.build_parser().parse_args(["redaction-ia", "--model", "m"]), None) == 0


def test_detection_d_une_generation_en_cours():
    exe = r"C:\Projet\.venv\Scripts\flavortrends.exe"
    assert llmjob.llm_command([r"C:\Projet\.venv\Scripts\python.exe", exe, "scenarios", "--geo", "FR"])
    assert llmjob.llm_command([exe, "insights", "--all"])
    assert llmjob.llm_command(["python", "-m", "flavortrends", "redaction-ia"])
    assert not llmjob.llm_command([exe, "observatoire"])
    # un shell dont le TEXTE contient la commande n'est pas une génération
    assert not llmjob.llm_command(["bash.exe", "-c", "cd x; .venv/Scripts/flavortrends redaction-ia > log"])
    assert not llmjob.llm_command(["powershell.exe", "-File", "run_job.ps1", "-Job", "ia"])
