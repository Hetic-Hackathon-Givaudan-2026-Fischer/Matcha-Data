"""Vocabulaire du contrat v2 : un concept = un code anglais ASCII (ADR 0017 de hackathon-app).

Les modules de calcul gardent leurs valeurs internes (françaises) ; seule l'API traduit.
Les codes de taxonomie métier (familles, types de produit, segments, régions, pays) sont gardés tels quels.
"""
from __future__ import annotations

from typing import Literal

from ... import outlook

Confidence = Literal["high", "medium", "low"]
Direction = Literal["up", "down"]
Verdict = Literal["durable", "buzz", "uncertain"]
Level = Literal["act", "watch", "caution", "decline", "neutral"]
Status = Literal["durable_rise", "buzz_rise", "uncertain_rise", "seasonal_rise", "declining", "stable",
                 "insufficient_volume"]
Momentum = Literal["exploding", "emerging", "growing", "seasonal", "stable", "declining", "insufficient_data"]
GeoCode = Literal["WORLD", "FR", "GB", "DE", "ES", "IT", "CH", "US", "CA", "BR", "MX", "JP", "KR", "IN", "TH", "AU"]
HorizonMonths = Literal[3, 6, 12]
SegmentCode = Literal["boissons", "laitier", "sucre", "sale", "nutrition"]
RegionCode = Literal["europe", "ameriques", "asie_pacifique"]

# Trois échelles internes (prévisions, scores V1/V2, indicateurs IA) → une seule
CONFIDENCE = {"très sûre": "high", "sûre": "medium", "incertaine": "low",
              "haute": "high", "moyenne": "medium", "basse": "low",
              "high": "high", "medium": "medium", "low": "low"}
FORECAST_CONFIDENCE = {"high": "très sûre", "medium": "sûre", "low": "incertaine"}   # filtre /forecasts → interne
DIRECTION = {"hausse": "up", "baisse": "down"}
VERDICT = {"durable": "durable", "perenne": "durable", "buzz": "buzz", "buzz probable": "buzz",
           "incertain": "uncertain"}
LEVEL = {"agir": "act", "surveiller": "watch", "prudence": "caution", "recul": "decline", "neutre": "neutral"}
HORIZON = {"3 mois": 3, "6 mois": 6, "12 mois": 12}
MONTHS_AFTER_ALERT = {"à l'alerte": 0, "à +3 mois": 3, "à +6 mois": 6}
ACCURACY_HORIZON = {"6 mois après l'alerte": 6, "3 mois": 3, "12 mois": 12}
STATUS = {
    "En hausse : probablement durable": "durable_rise",
    "En hausse : probablement passager (buzz)": "buzz_rise",
    "En hausse : issue incertaine": "uncertain_rise",
    "En hausse saisonnière (niveau proche de l'an dernier)": "seasonal_rise",
    "En baisse": "declining",
    "Stable": "stable",
    "Volume de recherche trop faible pour conclure": "insufficient_volume",
}
BASIS = {"produits": "products", "famille": "family"}
ASK_GENERATED_BY = {"llm": "llm", "calcul": "computed"}
INTENT = {"risque": "risk", "opportunite": "opportunity"}


def horizon_label(months: int) -> str:
    return f"{months} mois"


def geo_label(geo: str) -> str:
    label = outlook.GEO_LABELS.get(geo, geo)
    return label[:1].upper() + label[1:]


def ratio(percent: float | None) -> float | None:
    """Pourcentage (27.0) → ratio (0.27) : toutes les évolutions du contrat sont des ratios."""
    return None if percent is None else round(percent / 100, 4)
