"""Segments de marché et régions : lire les résultats comme un fabricant d'arômes (par marché, par région).

Segments : regroupement des 14 types de produits (rayons, définis avec l'équipe Tech) en 5 grands marchés de
l'agroalimentaire. C'est un regroupement à nous, de type industrie, pas la classification interne d'une entreprise.
Un arôme appartient aux segments de ses types de produits (Open Food Facts) ; son segment principal est celui de
son type principal.

Régions : les 15 pays suivis, groupés par grande zone (le « monde » reste à part).
"""
from __future__ import annotations

SEGMENTS = {
    "boissons": ("Boissons", ("boissons",)),
    "laitier": ("Produits laitiers et glaces", ("produits-laitiers", "desserts-lactes", "glaces", "vegetal")),
    "sucre": ("Sucré : confiserie, chocolat, biscuits, petit-déjeuner",
              ("confiseries", "chocolats", "biscuits", "viennoiseries", "cereales")),
    "sale": ("Salé : snacks, sauces, plats", ("snacks", "sauces", "plats")),
    "nutrition": ("Nutrition et santé", ("nutrition",)),
}
TYPE_TO_SEGMENT = {t: s for s, (_, types) in SEGMENTS.items() for t in types}

REGIONS = {
    "europe": ("Europe", ("FR", "GB", "DE", "ES", "IT", "CH")),
    "ameriques": ("Amériques", ("US", "CA", "BR", "MX")),
    "asie_pacifique": ("Asie-Pacifique", ("JP", "KR", "IN", "TH", "AU")),
}
GEO_TO_REGION = {g: r for r, (_, geos) in REGIONS.items() for g in geos}


def aroma_segments(trend: dict | None) -> dict | None:
    """{principal, libelle, tous: [{id, libelle, part}]} à partir des types de produits d'un arôme (trends_scored)."""
    if not trend:
        return None
    share: dict[str, float] = {}
    for pt in trend.get("product_types") or []:
        s = TYPE_TO_SEGMENT.get(pt.get("id"))
        if s:
            share[s] = share.get(s, 0.0) + float(pt.get("share") or 0.0)
    main = TYPE_TO_SEGMENT.get(trend.get("main_product_type"))
    if main is None and share:
        main = max(share, key=share.get)
    if main is None:
        return None
    order = sorted(share, key=lambda s: (s != main, -share[s]))
    return {"principal": main, "libelle": SEGMENTS[main][0],
            "tous": [{"id": s, "libelle": SEGMENTS[s][0], "part": round(share[s], 3)} for s in order]}


def in_segment(seg: dict | None, segment: str | None) -> bool:
    """Vrai si l'arôme appartient au segment (n'importe lequel de ses segments) ; pas de filtre si segment vide."""
    return not segment or bool(seg and any(x["id"] == segment for x in seg["tous"]))
