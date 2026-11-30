"""Mise à jour mensuelle de bout en bout : nouvelles données Google Trends -> modèles -> site public.

Lancée chaque jour par le Planificateur (tâche « Actualisation mensuelle ») : elle ne fait RIEN tant qu'aucun
nouveau mois complet n'est disponible, puis :
1. recollecte l'historique mensuel Google Trends des 16 zones dans un dossier propre au mois (mêmes lots de 5 arômes
   que la collecte d'origine). Google limite les requêtes : la collecte s'arrête proprement et reprend le lendemain,
   là où elle en était ;
2. vérifie la nouvelle version avant de remplacer l'ancienne (mêmes séries présentes, courbes cohérentes avec
   l'ancienne sur la période commune) ; l'ancienne est gardée en copie ;
3. recalcule la table unique, les verdicts V4, les prévisions, la diffusion, l'étude de cas et le site.
Les méthodes, poids et seuils ne changent pas : ils restent ceux choisis sur 2012-2018 et testés sur 2019-2025.
"""
from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from . import history as h

log = logging.getLogger(__name__)

TRENDS_ALL = h.HISTORY_DIR / "trends_all.parquet"
MIN_SERIES_KEPT = 0.97          # la nouvelle version doit contenir au moins 97 % des séries de l'ancienne
MIN_MEDIAN_R = 0.90             # et des courbes cohérentes avec elle sur la période commune


def latest_complete_month(today: date | None = None) -> pd.Timestamp:
    """Dernier mois entièrement écoulé (Google ne publie pas le mois en cours, partiel)."""
    t = pd.Timestamp(today or date.today())
    return (t.replace(day=1) - pd.DateOffset(months=1)).normalize()


def data_month(path: Path = TRENDS_ALL) -> pd.Timestamp | None:
    if not path.exists():
        return None
    return pd.Timestamp(pd.read_parquet(path, columns=["date"])["date"].max())


def needs_update(today: date | None = None, path: Path = TRENDS_ALL) -> bool:
    last = data_month(path)
    return last is None or last < latest_complete_month(today)


def month_dir(month: pd.Timestamp) -> Path:
    return h.HISTORY_DIR / f"trends_raw_maj_{month:%Y-%m}"


def copy_plans(src: Path, dst: Path) -> list[str]:
    """Reprend les MÊMES lots d'arômes que la collecte d'origine (plan.json, et plan_x.json des arômes recollectés
    après correction du sujet Google). Renvoie les zones qui ont des lots corrigés."""
    with_x = []
    for geo_dir in sorted(p for p in src.iterdir() if p.is_dir()):
        out = dst / geo_dir.name
        out.mkdir(parents=True, exist_ok=True)
        for name in ("plan.json", "plan_x.json"):
            if (geo_dir / name).exists() and not (out / name).exists():
                shutil.copy2(geo_dir / name, out / name)
        if (out / "plan_x.json").exists():
            with_x.append(geo_dir.name)
    return with_x


@dataclass
class Check:
    ok: bool
    series_old: int
    series_new: int
    median_r: float
    last_month: str
    problems: list[str] = field(default_factory=list)


def validate(new: pd.DataFrame, old: pd.DataFrame) -> Check:
    """La nouvelle version remplace l'ancienne seulement si elle est complète et cohérente avec elle."""
    k = ["geo", "flavor_id"]
    so, sn = old.groupby(k).size(), new.groupby(k).size()
    common = so.index.intersection(sn.index)
    rs = []
    for key in common:
        a = old[(old["geo"] == key[0]) & (old["flavor_id"] == key[1])].set_index("date")["value"]
        b = new[(new["geo"] == key[0]) & (new["flavor_id"] == key[1])].set_index("date")["value"]
        j = pd.concat([a, b], axis=1, join="inner").dropna()
        if len(j) >= 36 and j.iloc[:, 0].std() > 0 and j.iloc[:, 1].std() > 0:
            rs.append(float(np.corrcoef(j.iloc[:, 0], j.iloc[:, 1])[0, 1]))
    med = float(np.median(rs)) if rs else float("nan")
    pb = []
    if len(common) < MIN_SERIES_KEPT * len(so):
        pb.append(f"séries manquantes : {len(so) - len(common)} sur {len(so)}")
    if not np.isfinite(med) or med < MIN_MEDIAN_R:
        pb.append(f"courbes incohérentes avec l'ancienne version (r médian {med:.2f} < {MIN_MEDIAN_R})")
    last = pd.Timestamp(new["date"].max())
    if last <= pd.Timestamp(old["date"].max()):
        pb.append("aucun mois nouveau")
    return Check(not pb, len(so), len(sn), round(med, 3), f"{last:%Y-%m}", pb)


def refresh_trends(month: pd.Timestamp, interval: float = 12.0, max_blocks: int = 3, on_progress=None) -> dict:
    """Recollecte l'historique mensuel (16 zones) pour `month`. Reprend là où une exécution précédente s'est arrêtée.
    Renvoie {"complet": bool, "message": str, "check": Check | None}."""
    from . import taxonomy
    flavors = taxonomy.read_csv()
    ent = h.load_entities()
    wiki_path = h.HISTORY_DIR / "wikipedia_weekly.parquet"
    wiki = pd.read_parquet(wiki_path) if wiki_path.exists() else pd.DataFrame()
    out = month_dir(month)
    with_x = copy_plans(h.HISTORY_DIR / "trends_raw", out)
    th = h.TrendsHistory(flavors, ent, wiki, min_interval=interval, max_blocks=max_blocks, out_dir=out)
    rep = th.run(list(h.COUNTRIES), ["all"], on_progress=on_progress)
    failed = rep.failed
    if not rep.stopped:
        for geo in with_x:          # arômes recollectés après correction du sujet Google : mêmes corrections
            only = [f for grp in json.loads((out / geo / "plan_x.json").read_text(encoding="utf-8")) for f in grp]
            r2 = th.run([geo], ["all"], on_progress=on_progress, only=only)
            failed += r2.failed
            if r2.stopped:
                rep.stopped = r2.stopped
                break
    if rep.stopped or failed:
        return {"complet": False, "check": None,
                "message": rep.stopped or f"{failed} requêtes en échec : nouvel essai à la prochaine exécution"}
    new = th.combine().get("all")
    if new is None or new.empty:
        return {"complet": False, "check": None, "message": "aucune donnée assemblée"}
    old = pd.read_parquet(TRENDS_ALL)
    chk = validate(new, old)
    if not chk.ok:
        return {"complet": False, "check": chk, "message": "nouvelle version refusée : " + " ; ".join(chk.problems)}
    shutil.copy2(TRENDS_ALL, h.HISTORY_DIR / "trends_all_precedent.parquet")
    new.to_parquet(TRENDS_ALL, index=False)
    return {"complet": True, "check": chk, "message": f"historique mis à jour jusqu'à {chk.last_month}"}
