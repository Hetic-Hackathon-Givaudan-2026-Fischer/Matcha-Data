"""Modèle de fondation pour séries temporelles (Chronos-Bolt, Amazon, open source, sur processeur).

Chronos a été pré-entraîné sur des milliers de séries temporelles de tous domaines : il « connaît » les formes
typiques d'une courbe (retombée après un pic, tendance qui s'installe, saison). On lui donne la courbe d'un arôme
JUSQU'À LA DATE DE DÉCISION seulement, et il prévoit la suite. Ces prévisions deviennent des variables du modèle :
- chronos_kept_q50 : part du gain que l'arôme garderait 10 à 12 mois après l'alerte, selon la prévision médiane ;
- chronos_kept_q10 / q90 : idem dans le scénario bas / haut ;
- chronos_spread : largeur de l'incertitude de la prévision.
Aucune étiquette n'est utilisée par Chronos (modèle figé, non ré-entraîné) : pas de fuite possible.
Limite : on ne connaît pas exactement les séries du corpus d'entraînement de Chronos (contamination possible,
mais nos séries d'arômes Google Trends n'en font a priori pas partie).
"""
from __future__ import annotations

import logging

import pandas as pd

from . import trend_persistence

log = logging.getLogger(__name__)

MODEL_ID = "amazon/chronos-bolt-small"
CHRONOS = ["chronos_kept_q10", "chronos_kept_q50", "chronos_kept_q90", "chronos_spread"]
QUANTILES = [0.1, 0.5, 0.9]
MAX_CONTEXT = 512


def load_pipeline(model_id: str = MODEL_ID):
    import torch
    from chronos import BaseChronosPipeline
    return BaseChronosPipeline.from_pretrained(model_id, device_map="cpu", torch_dtype=torch.float32)


def chronos_features(cases: pd.DataFrame, panel: pd.DataFrame, pipeline=None, batch_size: int = 256,
                     on_progress=None) -> pd.DataFrame:
    """Ajoute les variables Chronos à chaque cas (cases doit venir de trend_persistence.build_cases, avec alert_month/month)."""
    import torch
    pipeline = pipeline or load_pipeline()
    series = trend_persistence.load_series(panel)
    jobs = []          # (index du cas, contexte, horizon de prévision, niveau à l'alerte, niveau avant la hausse)
    for idx, r in cases.iterrows():
        s = series.get((r["geo"], r["flavor_id"]))
        if s is None:
            continue
        a, i = s.months.get_loc(r["alert_month"]), s.months.get_loc(r["month"])
        steps = a + 12 - i                      # prévoir jusqu'au 12e mois après l'alerte
        if steps < 3:
            continue
        ctx = s.search[max(0, i + 1 - MAX_CONTEXT):i + 1]
        jobs.append((idx, ctx, steps, s.search[a - 2:a + 1].mean(), s.search[a - 5:a - 2].mean()))
    out = pd.DataFrame(index=cases.index, columns=CHRONOS, dtype=float)
    for b in range(0, len(jobs), batch_size):
        chunk = jobs[b:b + batch_size]
        steps = max(j[2] for j in chunk)
        q, _ = pipeline.predict_quantiles([torch.tensor(j[1], dtype=torch.float32) for j in chunk],
                                          prediction_length=steps, quantile_levels=QUANTILES)
        q = q.numpy()                                     # [lot, pas, quantiles]
        for k, (idx, _ctx, st, m3a, before) in enumerate(chunk):
            window = q[k, st - 3:st, :].mean(axis=0)      # mois +10 à +12 après l'alerte
            gain = m3a - before
            if gain > 0:
                out.loc[idx, CHRONOS[:3]] = (window - before) / gain
                out.loc[idx, "chronos_spread"] = (window[2] - window[0]) / max(m3a, 1e-6)
        if on_progress:
            on_progress(min(b + batch_size, len(jobs)), len(jobs))
    return cases.join(out)
