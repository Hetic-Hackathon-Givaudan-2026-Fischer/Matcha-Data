"""Rédaction IA reprenable : scénarios (monde, France), explications des arômes, puis site.

Pensé pour un PC qui ne reste pas allumé des heures : chaque texte accepté est gardé en cache dès qu'il est écrit ;
si le PC s'éteint, la prochaine exécution (tâche planifiée à l'ouverture de session) reprend où elle s'était
arrêtée. Une fois tout rédigé pour le mois de données en cours, l'exécution ne fait plus rien jusqu'au mois suivant.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

STATE = ROOT / "logs" / "redaction_ia_etat.json"
DEFAULT_MODEL = "qwen2.5:7b"
GEOS = ("WORLD", "FR")


def data_month(root: Path = ROOT) -> str | None:
    p = root / "data" / "sample" / "forecast" / "previsions.json"
    if not p.exists():
        return None
    rows = json.loads(p.read_text(encoding="utf-8"))
    return max((str(r.get("last_month", ""))[:7] for r in rows), default=None) or None


def read_state(path: Path = STATE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def done(state: dict, month: str | None, model: str) -> bool:
    return bool(state.get("termine") and state.get("mois_donnees") == month and state.get("modele") == model)


def other_llm_job() -> str | None:
    """Une autre rédaction IA tourne-t-elle déjà (scénarios, explications) ? Évite deux générations en parallèle."""
    try:
        import psutil
    except ImportError:
        return None
    # sous Windows, flavortrends.exe -> python.exe du venv -> python.exe : toute la chaîne qui nous a lancés est « nous »
    me = {os.getpid(), os.getppid()}
    try:
        me |= {q.pid for q in psutil.Process().parents()}
    except psutil.Error:
        pass
    for p in psutil.process_iter(["pid", "cmdline"]):
        try:
            if p.info["pid"] in me:
                continue
            hit = llm_command(p.info["cmdline"] or [])
        except (psutil.Error, TypeError):
            continue
        if hit:
            return " ".join(p.info["cmdline"])
    return None


def llm_command(argv: list[str]) -> bool:
    """Vrai si argv lance VRAIMENT flavortrends avec une sous-commande IA (pas un shell qui en contient le texte)."""
    for i, a in enumerate(argv):
        name = os.path.basename(a.replace("\\", "/")).lower()
        module = a == "-m" and i + 1 < len(argv) and argv[i + 1] == "flavortrends"
        if name in ("flavortrends", "flavortrends.exe") or module:
            rest = argv[i + 2:] if module else argv[i + 1:]
            sub = next((x for x in rest if not x.startswith("-")), None)
            return sub in ("scenarios", "insights", "redaction-ia")
    return False


def steps(model: str) -> list[list[str]]:
    return ([["scenarios", "--geo", g, "--all", "--model", model] for g in GEOS]
            + [["insights", "--all"], ["assistant", "--exemples", "--model", model], ["observatoire"]])
