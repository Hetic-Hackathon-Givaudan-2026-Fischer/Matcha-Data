"""« Demandez à FlavorTrends » : une question en français, une réponse rédigée par l'IA locale, appuyée sur des faits.

1. La question est lue SANS IA (arômes, pays, régions, marchés et intention repérés par mots-clés) : impossible de
   détourner la recherche des faits par une consigne cachée dans la question.
2. Les faits viennent des résultats du projet (niveau d'action, prévisions, cycle de vie, fiabilité mesurée), numérotés
   [F1], [F2]… et rattachés à leur fiche.
3. Le modèle open source local (Ollama) rédige la réponse en citant ses faits. La réponse est contrôlée : aucun chiffre
   absent des faits, aucune cause extérieure inventée, aucune consigne recopiée, des citations qui existent. Deux
   essais au plus (le 2e seulement si le 1er a pris moins de 22 s) ; sinon une réponse calculée, sans IA, prend le relais. Le site affiche d'abord cette
   réponse calculée (immédiate), puis la remplace par la version de l'IA quand elle est validée.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import analyst
from .actions import MONTHS_FR, ORDER, month_label
from .config import ROOT
from .forecast import WINDOWS

EXAMPLES_OUT = ROOT / "observatoire" / "data" / "assistant_exemples.json"
MAX_FACTS = 14
MAX_ATTEMPTS = 2          # un essai prend ~15 s sur processeur : au-delà, l'attente ne vaut pas la réponse calculée
TIME_BUDGET = 22.0        # secondes : pas de 2e essai si le 1er a déjà pris trop longtemps
NUM_PREDICT = 200         # 2 à 4 phrases tiennent en ~60-150 jetons ; l'écriture (~6 jetons/s sur CPU) fait le délai
_FACTS: dict = {}         # faits d'une question, réutilisés entre la réponse immédiate et la version IA
_CACHE: dict = {}         # même question, mêmes données, même modèle : réponse instantanée
SCHEMA = {"type": "object", "required": ["reponse", "sources"],
          "properties": {"reponse": {"type": "string"}, "sources": {"type": "array", "items": {"type": "integer"}}}}
SYSTEM = ("Tu es l'assistant de FlavorTrends, un observatoire des tendances d'arômes. Tu réponds à un commercial qui "
          "doit justifier une recommandation à son manager. Tu réponds en français, en 2 à 4 phrases courtes et claires, "
          "en t'appuyant UNIQUEMENT sur les faits numérotés fournis.\nRègles :\n"
          "- commence par les arômes à pousser ; pour chacun, donne 1 ou 2 raisons chiffrées tirées des faits ;\n"
          "- termine par ce qui reste à confirmer, en une phrase ;\n"
          "- cite chaque fait utilisé par son numéro entre crochets, par exemple [F2] ;\n"
          "- recopie les chiffres tels qu'ils sont écrits dans les faits et n'en écris aucun autre ;\n"
          "- n'invente aucune cause (réseaux sociaux, économie, météo, mode…) : le pourquoi, c'est seulement ce que "
          "les faits montrent (recherches, produits, autres pays) ;\n"
          "- « à confirmer » ou « Rien à signaler » veut dire qu'on ne sait pas si les recherches monteront ou "
          "baisseront : ne dis alors ni que ça monte, ni que ça baisse ;\n"
          "- un arôme en baisse n'est jamais une opportunité ;\n"
          "- si les faits ne permettent pas de répondre à une partie de la question, dis-le en une phrase ;\n"
          "- les faits sont classés du plus important au moins important : appuie-toi au moins sur les trois "
          "premiers et nomme chaque arôme dont tu parles ;\n"
          "- ne contredis jamais le niveau d'un fait (« Agir maintenant », « Surveiller », « En recul »…) ;\n"
          "- n'emploie aucun terme technique (modèle, calibrage, fiabilité, probabilité, fourchette, 2019-2025) ;\n"
          "- commence directement par la réponse, sans formule d'introduction.")
EXAMPLES = ["Quels arômes lancer en boisson en Europe ?",
            "Le matcha, c'est encore le moment en France ?",
            "Quels arômes éviter aux États-Unis en ce moment ?",
            "Où en est la pistache dans le monde ?",
            "Quelles opportunités en Asie-Pacifique pour les produits laitiers ?"]

GEO_WORDS = {"france": "FR", "francais": "FR", "francaise": "FR", "royaume-uni": "GB", "royaume uni": "GB", "uk": "GB",
             "angleterre": "GB", "grande-bretagne": "GB", "britannique": "GB", "allemagne": "DE", "allemand": "DE",
             "espagne": "ES", "espagnol": "ES", "italie": "IT", "italien": "IT", "suisse": "CH", "etats-unis": "US",
             "etats unis": "US", "usa": "US", "americain": "US", "canada": "CA", "canadien": "CA", "bresil": "BR",
             "mexique": "MX", "japon": "JP", "japonais": "JP", "coree": "KR", "coreen": "KR", "inde": "IN",
             "thailande": "TH", "australie": "AU", "monde": "WORLD", "mondial": "WORLD", "mondiale": "WORLD"}
REGION_WORDS = {"europe": "europe", "europeen": "europe", "europeenne": "europe", "ameriques": "ameriques",
                "amerique": "ameriques", "asie-pacifique": "asie_pacifique", "asie pacifique": "asie_pacifique",
                "asie": "asie_pacifique"}
SEGMENT_WORDS = {"boisson": "boissons", "boissons": "boissons", "drink": "boissons", "laitier": "laitier",
                 "laitiers": "laitier", "glace": "laitier", "glaces": "laitier", "yaourt": "laitier",
                 "yaourts": "laitier", "dessert": "laitier", "desserts": "laitier", "sucre": "sucre",
                 "sucres": "sucre", "confiserie": "sucre", "confiseries": "sucre", "biscuit": "sucre",
                 "biscuits": "sucre", "bonbon": "sucre", "bonbons": "sucre", "sale": "sale", "sales": "sale",
                 "snack": "sale", "snacks": "sale", "sauce": "sale", "sauces": "sale", "chips": "sale",
                 "nutrition": "nutrition", "sante": "nutrition", "proteine": "nutrition", "proteines": "nutrition"}
RISK = re.compile(r"\b(?:risque|eviter|evite|recul|baisse|chute|danger|attention|prudence|arreter|abandonner)", re.I)
CITE = re.compile(r"\[\s*F\s*(\d+)\s*\]", re.I)
_CITE_GROUP = re.compile(r"[\[(]\s*(F\s*\d+(?:\s*[,;/]\s*F?\s*\d+)*)\s*[\])]", re.I)


def normalize_citations(text: str) -> str:
    """« (F1) », « [F1, F2] », « [F1; 3] » -> « [F1] [F2] » : même sens, une seule forme à contrôler et à afficher."""
    def one(m):
        nums = re.findall(r"\d+", m.group(1))
        return " ".join(f"[F{n}]" for n in nums)
    text = _CITE_GROUP.sub(one, text)
    return re.sub(r"(?<![\w\[])F(\d+)\b(?!\])", r"[F\1]", text)   # « F5 » seul -> « [F5] »
# Affirmer une direction n'est permis que si un fait cité l'annonce comme sûre (ou un niveau qui la porte).
SAYS_UP = re.compile(r"pr[ée]visions?\s+(?:sont\s+|restent\s+)?positives?|(?:va|vont|devrai(?:t|ent))\s+(?:encore\s+)?"
                     r"(?:augmenter|progresser|monter|cro[iî]tre|grimper)|continuer?(?:ont|a)?\s+(?:de|à)\s+(?:monter|progresser|"
                     r"augmenter|cro[iî]tre)|tend(?:ent|ra|ront|ance)?\s+(?:plut[oô]t\s+)?(?:à|a|vers)\s+(?:la\s+|une\s+)?hausse",
                     re.I)
SAYS_DOWN = re.compile(r"pr[ée]visions?\s+(?:sont\s+|restent\s+)?n[ée]gatives?|(?:va|vont|devrai(?:t|ent))\s+"
                       r"(?:baisser|reculer|diminuer|chuter)|tend(?:ent|ra|ront|ance)?\s+(?:plut[oô]t\s+)?(?:à|a|vers)\s+"
                       r"(?:la\s+|une\s+)?baisse", re.I)
FACT_UP = re.compile(r"hausse nette|Agir maintenant|Surveiller|devrait durer", re.I)
FACT_DOWN = re.compile(r"baisse nette|En recul|Prudence|passagère", re.I)
# Vocabulaire de data scientist : interdit dans une réponse destinée à un commercial (P6) ; « probabilité » a déjà été
# détournée en « probabilité d'augmentation » par le petit modèle (P4).
JARGON = re.compile(r"fiabilit|calibr|fourchette|2019-2025|\bMASE\b|quantile|signal juste|direction juste|probabilit",
                    re.I)
FORECAST = re.compile(r"\bprevi|\bprevoi|\bprochain|\bdans \d+ mois|\b20\d\d\b|\bavenir\b|\bfutur")
PERIOD = {"debut": 1, "mi": 6, "milieu": 6, "fin": 12}
_YEAR = re.compile(r"\b(?:(debut|mi|milieu|fin)\W+(?:de\s+|d\W)?(?:l\Wannee\s+)?)?(20\d\d)\b")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def _has(text: str, word: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text) is not None


def parse(question: str, names: dict[str, list[str]]) -> dict:
    """Arômes (au plus 3), pays, région, marché et intention repérés dans la question, sans IA."""
    q = norm(question)
    found, taken = [], q
    for alias, fid in sorted(((norm(a), f) for f, al in names.items() for a in al), key=lambda x: -len(x[0])):
        if len(alias) >= 3 and _has(taken, alias) and fid not in found:
            found.append(fid)
            taken = re.sub(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", " ", taken)   # « fruit de la passion » ≠ « passion »
    geos = list(dict.fromkeys(g for w, g in sorted(GEO_WORDS.items(), key=lambda x: -len(x[0])) if _has(taken, w)))
    region = next((r for w, r in sorted(REGION_WORDS.items(), key=lambda x: -len(x[0])) if _has(taken, w)), None)
    segment = next((s for w, s in SEGMENT_WORDS.items() if _has(taken, w)), None)
    cible = target(q)
    return {"aromes": found[:3], "pays": geos[:4], "region": region, "segment": segment,
            "intention": "risque" if RISK.search(q) else "opportunite",
            "cible": cible, "prevision": bool(cible or FORECAST.search(q))}


def target(q: str) -> str | None:
    """Date visée par une question normalisée : « 2027-01 », « 2027 » (année seule), « -03 » (mois seul) ou « +6 »."""
    m = re.search(r"\bdans (\d{1,2}) mois", q)
    if m:
        return f"+{m.group(1)}"
    month = next((i for i, n in enumerate(MONTHS_FR, 1) if _has(q, norm(n))), None)
    y = _YEAR.search(q)
    if not y:
        return f"-{month:02d}" if month else None
    month = month or PERIOD.get(y.group(1))
    return f"{y.group(2)}-{month:02d}" if month else y.group(2)


def _shift(ym: str, k: int) -> str:
    y, m = divmod(int(ym[:4]) * 12 + int(ym[5:7]) - 1 + k, 12)
    return f"{y}-{m + 1:02d}"


def months_ahead(cible: str, last: str) -> int:
    """Écart en mois entre la date visée et le dernier mois de données."""
    if cible.startswith("+"):
        return int(cible[1:])
    y, _, m = cible.partition("-")
    lm = int(last[5:7])
    if not y:
        return (int(m) - lm - 1) % 12 + 1                       # mois seul : sa prochaine occurrence
    gap = (int(y) - int(last[:4])) * 12 - lm
    if m:
        return gap + int(m)
    # année seule : son premier mois encore à prévoir (la prévision la plus sûre ; à 12 mois, jamais de tendance nette)
    return 1 if int(y) == int(last[:4]) and lm < 12 else gap + 1


def window_label(last: str, horizon: str) -> str:
    """« de novembre 2026 à janvier 2027 » : les mois couverts par une prévision publiée."""
    (ay, am), (zy, zm) = (map(int, _shift(last, k).split("-")) for k in WINDOWS[horizon])
    start = MONTHS_FR[am - 1] + ("" if ay == zy else f" {ay}")
    de = "d'" if start[0] in "aeiou" else "de "
    return f"{de}{start} à {MONTHS_FR[zm - 1]} {zy}"


def pick_horizon(cible: str, last: str) -> tuple[str, str | None]:
    """Horizon publié qui couvre la date visée ; sinon le plus proche, avec un fait qui le dit."""
    gap = months_ahead(cible, last)
    h = next((h for h, (a, z) in WINDOWS.items() if a <= gap <= z), None)
    if h:
        return h, None
    near = "3 mois" if gap < 1 else "6 mois" if gap <= 9 else "12 mois"
    why = ("pas de prévision publiée pour ce mois" if 1 <= gap <= 12 else
           f"hors de l'horizon de prévision (12 mois au plus après les dernières données, {month_label(last)})")
    return near, f"{month_label(_shift(last, gap))} : {why} ; prévision la plus proche : {window_label(last, near)}"


def _p(x) -> str:
    v = round(float(x) * 100)
    return f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v)} %"


def _share(x) -> str:
    return f"{round(float(x) * 100)} %"


def _stage(cycle: dict | None, fid: str, geo: str) -> str | None:
    if not cycle or fid not in cycle["aromes"] or geo not in cycle["aromes"][fid]["codes"]:
        return None
    return cycle["etapes"].get(cycle["aromes"][fid]["codes"][geo][-1])


def _who(c: dict) -> str:
    return f"{c['aroma_name']} ({c['geo_label']})"


def _fact(texte: str, c: dict) -> dict:
    return {"texte": texte, "flavor_id": c["flavor_id"], "geo": c["geo"], "nom": c["aroma_name"]}


def level_text(lv: dict) -> str:
    """« Myrtille (Espagne) : Agir maintenant — en hausse depuis… » : la recommandation, puis sa raison."""
    who, _, why = lv["raison"].rstrip(". ").partition(" : ")
    return f"{who} : {lv['libelle']} — {why}"


def horizon_text(who: str, h: dict, last: str) -> str:
    """Prévision d'un horizon, en mots simples : « hausse nette » si la direction est sûre, sinon « à confirmer »."""
    when = window_label(last, h["horizon"])
    if h["direction"]:
        return (f"{who} : {when}, {h['direction']} nette prévue des recherches ({_p(h['evolution'])} par rapport "
                f"aux mêmes mois un an avant)")
    return (f"{who} : {when}, {_p(h['evolution'])} prévus par rapport aux mêmes mois un an avant, à confirmer : rien "
            f"ne permet encore de dire si les recherches monteront ou baisseront")


def evidence(b: dict, c: dict) -> list[str]:
    """Preuves déjà observées (recherches, produits, autres pays) : le « pourquoi » d'une recommandation."""
    from . import outlook
    out = []
    g = outlook.observed_growth(b, c["geo"], c["flavor_id"])
    if g is not None and abs(g) >= 0.1:
        out.append(f"recherches {_p(g)} ces 6 derniers mois par rapport aux mêmes mois un an avant")
    n = (c.get("produits_lances") or {}).get("nouveaux_produits_12_mois") or 0
    if n >= 2:                                   # un seul produit ne prouve rien
        out.append(f"{n} nouveaux produits citant l'arôme en un an")
    r = max(c.get("radar_diffusion") or [], key=lambda x: x.get("gain") or 0, default=None)
    if r and "décollé" not in c["niveau_action"]["raison"]:
        out.append(f"déjà décollé en {outlook.GEO_LABELS.get(r['decollage_pays'], r['decollage_pays'])} "
                   f"({month_label(r['decollage_mois'])})")
    return out


def aroma_facts(b: dict, fid: str, geo: str, cycle: dict | None, horizon: str | None = None) -> list[dict]:
    from . import outlook
    c = outlook.forecast_card(geo, fid, b)
    who = _who(c)
    hs = [h for h in c["horizons"] if h["horizon"] == horizon] if horizon else c["horizons"][:2]
    out = [level_text(c["niveau_action"])]
    out += [horizon_text(who, h, c["donnees_jusqu_a"]) for h in hs if h["evolution"] is not None]
    st = _stage(cycle, fid, geo)
    ev = evidence(b, c) + ([f"étape « {st} » de son cycle de vie"] if st else [])
    if ev:
        out.append(f"{who} : " + " ; ".join(ev))
    cf = calendar_fact(fid, geo, who)
    return [_fact(t, c) for t in out + ([cf] if cf else [])]


def calendar_fact(fid: str, geo: str, who: str) -> str | None:
    """Saison de l'arôme dans ce pays (calendrier), si elle est nette."""
    cal = load_calendar()
    x = ((cal or {}).get("aromes", {}).get(fid, {}).get("pays", {})).get(geo)
    if not x or x["classe"] == "peu saisonnier":
        return None
    return (f"{who} : {x['classe']}, pic des recherches en {MONTHS_FR[x['pic'] - 1]} (au-dessus du mois moyen à "
            f"partir de {MONTHS_FR[x['debut_hausse'] - 1]})")


def level_facts(b: dict, p: dict, risk: bool) -> list[dict]:
    """Arômes d'un pays rangés par niveau d'action ; les 3 premiers avec leurs 2 meilleures preuves."""
    from . import outlook
    lv = {x["niveau"]: x for x in p["niveaux"]}
    order = (("recul", 4), ("prudence", 3), ("agir", 2)) if risk else (("agir", 6), ("surveiller", 3), ("prudence", 2))
    items = [a for n, k in order for a in lv[n]["aromes"][:k]]
    out = []
    for i, a in enumerate(items):
        ev = evidence(b, outlook.forecast_card(p["geo"], a["flavor_id"], b))[:2] if i < 3 else []
        out.append({"texte": " ; ".join([level_text(a), *ev]), "flavor_id": a["flavor_id"], "nom": a["aroma_name"],
                    "geo": p["geo"]})
    return out


def forecast_rows(b: dict, geo: str, segment: str | None, horizon: str) -> list[tuple[dict, dict]]:
    from . import outlook
    p = outlook.priorities(geo, segment, b)
    cards = [outlook.forecast_card(geo, a["flavor_id"], b) for lv in p["niveaux"] for a in lv["aromes"]]
    return [(c, h) for c in cards for h in c["horizons"] if h["horizon"] == horizon and h["evolution"] is not None]


def _forecast_rank(row: tuple[dict, dict]) -> tuple:
    """Hausses nettes d'abord, puis « à confirmer » (prévues en hausse avant celles prévues en baisse), baisses nettes
    en dernier : un arôme prévu en baisse n'est jamais présenté comme une opportunité."""
    c, h = row
    return ({"hausse": 0, None: 1}.get(h["direction"], 2), h["evolution"] < 0,
            ORDER.index(c["niveau_action"]["niveau"]), -h["evolution"])


FORECAST_GROUPS = {"hausse": "Aussi en hausse nette", None: "À confirmer", "baisse": "Baisse nette prévue"}


def forecast_facts(b: dict, geos: list[str], segment: str | None, horizon: str, top: int = 4) -> list[dict]:
    """Question de prévision : les `top` arômes avec leur prévision et leurs preuves, puis les autres en une liste."""
    rows = sorted((r for g in geos for r in forecast_rows(b, g, segment, horizon)), key=_forecast_rank)
    out = []
    for c, h in rows[:top]:
        out += [_fact(horizon_text(_who(c), h, c["donnees_jusqu_a"]), c),
                _fact(" ; ".join([level_text(c["niveau_action"]), *evidence(b, c)[:2]]), c)]
    name = _who if len(geos) > 1 else (lambda c: c["aroma_name"])
    for d, lab in FORECAST_GROUPS.items():
        sel = [f"{name(c)} {_p(h['evolution'])}" for c, h in rows[top:] if h["direction"] == d][:5]
        if sel:
            out.append({"texte": f"{lab} ({window_label(rows[0][0]['donnees_jusqu_a'], horizon)}) : " + ", ".join(sel),
                        "flavor_id": None, "geo": geos[0] if len(geos) == 1 else None})
    return out


def country_facts(b: dict, geo: str, segment: str | None, risk: bool, horizon: str | None = None) -> list[dict]:
    from . import outlook
    p = outlook.priorities(geo, segment, b)
    out = forecast_facts(b, [geo], segment, horizon) if horizon else level_facts(b, p, risk)
    lv = {x["niveau"]: x for x in p["niveaux"]}
    seg = f" (marché : {p['segment_libelle']})" if segment else ""
    out.append({"texte": f"{outlook.GEO_LABELS.get(geo, geo)}{seg}, données jusqu'à {month_label(p['donnees_jusqu_a'])} : "
                         + ", ".join(f"{lv[n]['nombre']} arômes « {lv[n]['libelle']} »"
                                     for n in ("agir", "surveiller", "prudence", "recul")),
                "flavor_id": None, "geo": geo})
    return out


def region_facts(b: dict, region: str, segment: str | None, risk: bool) -> list[dict]:
    from . import outlook
    r = outlook.region_priorities(region, segment, b)
    key = "recul" if risk else "agir"
    rows = sorted(r["aromes"], key=lambda x: -len(x[key]))
    out = []
    ranked = [x for x in r["aromes"] if x[key]] if not risk else [x for x in rows if x[key]]
    if ranked:                 # classement explicite : l'IA peut désigner un arôme sans l'inventer
        lab = "En recul" if risk else "Agir maintenant"
        crit = f"nombre de pays à « {lab} »" + ("" if risk else ", puis à « Surveiller »")
        out.append({"texte": f"Classement {r['region_libelle']} ({crit}) : "
                             + ", ".join(f"{i}. {x['aroma_name']} ({len(x[key])} pays)" for i, x in enumerate(ranked[:5], 1)),
                    "flavor_id": None, "geo": None})
    for x in [x for x in rows if x[key]][:6] or rows[:4]:
        parts = [f"« {lab} » dans {len(x[n])} pays ({', '.join(c['geo_label'] for c in x[n])})"
                 for n, lab in (("agir", "Agir maintenant"), ("surveiller", "Surveiller"), ("prudence", "Prudence"),
                                ("recul", "En recul")) if x[n]]
        out.append({"texte": f"{x['aroma_name']}, {r['region_libelle']} : " + " ; ".join(parts),
                    "flavor_id": x["flavor_id"], "nom": x["aroma_name"], "geo": (x[key] or x["agir"] or x["surveiller"] or [{"geo": None}])[0]["geo"]})
    return out


def gather(question: str, b: dict | None = None, cycle: dict | None = None) -> tuple[dict, list[dict]]:
    from . import outlook, segments, taxonomy
    b = b or outlook.bundle()
    if cycle is None:
        cycle = load_cycle()
    names = {f.flavor_id: [f.name_fr, f.name_en, *f.aliases.get("fr", ()), *f.aliases.get("en", ())]
             for f in taxonomy.read_csv()}
    q = parse(question, names)
    have = set(b["fc"]["geo"])
    h, note = pick_horizon(q["cible"], str(b["fc"]["last_month"].max())[:7]) if q["cible"] else (None, None)
    q["horizon"] = h if q["aromes"] else h or ("3 mois" if q["prevision"] else None)
    facts: list[dict] = [{"texte": note, "flavor_id": None, "geo": None}] if note else []
    if q["aromes"]:
        facts += named_facts(b, q, have, cycle)
    elif q["region"] and not q["pays"]:
        geos = [g for g in segments.REGIONS[q["region"]][1] if g in have]
        facts += forecast_facts(b, geos, q["segment"], q["horizon"]) if q["horizon"] else \
            region_facts(b, q["region"], q["segment"], q["intention"] == "risque")
    else:
        for g in (q["pays"] or ["WORLD"])[:2]:
            if g in have:
                facts += country_facts(b, g, q["segment"], q["intention"] == "risque", q["horizon"])
    facts = facts[:MAX_FACTS]
    for i, f in enumerate(facts, 1):
        f["id"] = i
    return q, facts


def named_facts(b: dict, q: dict, have: set, cycle: dict | None) -> list[dict]:
    """Arômes nommés dans la question, dans chaque pays demandé (ou la région, ou le monde)."""
    from . import outlook, segments
    geos = q["pays"] or (list(segments.REGIONS[q["region"]][1]) if q["region"] else ["WORLD"])
    facts = []
    for fid in q["aromes"]:
        for g in geos:
            if g in have and (g, fid) in b["fc_idx"]:
                facts += aroma_facts(b, fid, g, cycle, q["horizon"])
                continue
            nom = outlook.name_of(b, fid)
            who = f"{nom} ({outlook.GEO_LABELS.get(g, g)})"
            cf = calendar_fact(fid, g, who)
            facts += [{"texte": t, "flavor_id": fid, "geo": g, "nom": nom}
                      for t in [f"{who} : volume de recherche trop faible pour une prévision", *([cf] if cf else [])]]
    return facts


def facts_block(facts: list[dict]) -> str:
    return "\n".join(f"[F{f['id']}] {f['texte']}" for f in facts)


def problems(answer: str, facts: list[dict], question: str, sources: list | None = None,
             must_name: list[str] | None = None) -> list[str]:
    out = []
    block = facts_block(facts)
    plain = CITE.sub(" ", answer)
    known = CITE.sub(" ", block) + " " + question       # sans les étiquettes [F1]…[F14] : leurs numéros ne sont pas des faits
    bad = analyst.unsupported_numbers(plain, known)
    if bad:
        out.append(f"chiffres absents des faits : {', '.join(bad[:5])}")
    bad_pct = sorted(_pcts(plain) - _pcts(known), key=float)
    if bad_pct:
        out.append(f"pourcentages absents des faits : {', '.join(p + ' %' for p in bad_pct[:5])}")
    if JARGON.search(plain):
        out.append("terme technique : parle comme à un commercial (ni fiabilité, ni probabilité, ni fourchette)")
    cited = {int(x) for x in CITE.findall(answer)} | {int(x) for x in (sources or []) if str(x).isdigit()}
    used = " ".join(f["texte"] for f in facts if f["id"] in cited)
    if SAYS_UP.search(plain) and not FACT_UP.search(used):
        out.append("hausse affirmée alors qu'aucun fait cité ne l'annonce comme sûre")
    if SAYS_DOWN.search(plain) and not FACT_DOWN.search(used):
        out.append("baisse affirmée alors qu'aucun fait cité ne l'annonce comme sûre")
    if not cited:
        out.append("aucun fait cité : cite chaque fait utilisé, par exemple [F1]")
    elif cited - {f["id"] for f in facts}:
        out.append("citation d'un fait qui n'existe pas")
    if analyst.EXTERNAL_CAUSES.search(plain):
        out.append("cause extérieure inventée : les faits ne disent pas pourquoi")
    if analyst.PROMPT_LEAK.search(plain) or re.search(r"\bF\d+\b(?!\])", plain):
        out.append("consigne ou étiquette recopiée")
    if len(plain.split()) < 15:
        out.append("réponse trop courte")
    if len([x for x in re.split(r"[.!?]+(?:\s|$)", plain) if len(x.split()) >= 3]) > 6:
        out.append("réponse trop longue ou répétitive : 6 phrases au plus, chaque idée une seule fois")
    need = min(2, len(facts))     # une question précise se répond avec 1 ou 2 faits ; les listes : must_name
    if cited and len(cited & {f["id"] for f in facts}) < need:
        out.append(f"trop peu de faits utilisés : appuie-toi au moins sur F1 à F{need}")
    missing = [n for n in (must_name or []) if norm(n) not in norm(plain)]
    if missing:
        out.append(f"arômes les plus importants oubliés : {', '.join(missing)}")
    nb, na = norm(block), norm(plain)
    extra = [n for n in aroma_names() if _has(na, n) and not _has(nb, n)]
    if extra:
        out.append(f"arôme absent des faits : {', '.join(sorted(extra)[:3])}")
    return out


@lru_cache(maxsize=1)
def aroma_names() -> tuple[str, ...]:
    """Noms français des arômes suivis (normalisés), pour repérer un arôme cité hors des faits."""
    from . import taxonomy
    return tuple(sorted({norm(f.name_fr) for f in taxonomy.read_csv() if len(f.name_fr) >= 4}))


SUPERLATIVE = re.compile(r"coup de c(?:oe|œ)ur|meilleur|\ble plus\b|\bquel ar[oô]me\b|\bun seul\b|favori|\btop\s*1\b", re.I)


def must_name(q: dict, question: str, facts: list[dict]) -> list[str]:
    """Arômes qu'une réponse de type liste doit nommer : le 1er pour un superlatif, sinon les 2 premiers."""
    if q["aromes"]:
        return []
    return top_names(facts, 1 if SUPERLATIVE.search(norm(question)) else 2)


_NUM_TOKEN = re.compile(r"[+\-−]?\d+(?:[.,]\d+)?\s*%")


def _pcts(s: str) -> set[str]:
    """Pourcentages, sans signe : « 7 % » n'est permis que si un fait écrit 7 %, +7 % ou −7 % (pas un « 7 » isolé)."""
    return {re.sub(r"[+\-−\s%]", "", x).replace(",", ".") for x in _NUM_TOKEN.findall(s)}


def infer_citations(answer: str, facts: list[dict]) -> set[int]:
    """Faits réellement repris par la réponse : arôme nommé (fait propre à un arôme ou liste qui le contient) ou
    pourcentage repris tel quel. Sert quand l'IA oublie les renvois [F…] ; ne remplace pas ceux qu'elle écrit."""
    na = norm(answer)
    named = {n for n in aroma_names() if _has(na, n)}
    pcts = {re.sub(r"\s+", "", x.replace("−", "-")) for x in _NUM_TOKEN.findall(answer)}
    out = set()
    for f in facts:
        nf = norm(f["texte"])
        own = norm(f.get("nom") or "")
        fp = {re.sub(r"\s+", "", x.replace("−", "-")) for x in _NUM_TOKEN.findall(f["texte"])}
        if (own and own in named and (fp & pcts or len({g.get("nom") for g in facts}) > 1)) \
                or (not own and any(_has(nf, n) for n in named)) or (fp & pcts):
            out.add(f["id"])
    return out


def copied(answer: str, facts: list[dict], n: int = 9) -> bool:
    """Réponse qui recopie les faits mot pour mot (au moins deux passages de n mots) au lieu de répondre."""
    words = lambda t: norm(CITE.sub(" ", t)).replace("«", " ").replace("»", " ").split()
    grams = lambda w: {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}
    fg = set().union(*(grams(words(f["texte"])) for f in facts)) if facts else set()
    return len(grams(words(answer)) & fg) >= 2


def top_names(facts: list[dict], k: int = 3) -> list[str]:
    """Arômes des k premiers faits (les plus importants) : une réponse de type liste doit les nommer."""
    out = []
    for f in facts:
        if f.get("nom") and f["nom"] not in out:
            out.append(f["nom"])
        if len(out) == k:
            break
    return out


def fallback(q: dict, facts: list[dict]) -> str:
    """Réponse calculée : une phrase par arôme mis en avant (ses faits regroupés), puis les listes (« à confirmer »…)."""
    if not facts:
        return ("Je n'ai trouvé dans la question ni arôme, ni pays, ni marché suivis par l'observatoire. Essayez par "
                "exemple : « Le matcha en France ? » ou « Quels arômes lancer en boisson en Europe ? ».")
    groups: dict[str, list[dict]] = {}
    for f in facts:
        groups.setdefault(f["texte"].split(" : ", 1)[0] if f.get("nom") else f"#{f['id']}", []).append(f)
    named = [k for k in groups if not k.startswith("#")][:3]
    lists = [k for k in groups if k.startswith("#")][:2]
    per = 4 if q.get("aromes") else 2
    return "D'après les résultats calculés : " + " ".join(
        _sentence(k, groups[k][:per]) for k in groups if k in named or k in lists)


def _sentence(key: str, facts: list[dict]) -> str:
    if key.startswith("#"):
        return f"{facts[0]['texte'].rstrip('.')} [F{facts[0]['id']}]."
    parts = [f"{f['texte'].split(' : ', 1)[-1].rstrip('.')} [F{f['id']}]" for f in facts]
    return f"{key} : {' ; '.join(parts)}."


def ask(question: str, b: dict | None = None, cycle: dict | None = None, use_llm: bool = True,
        model: str | None = None, cache: bool = False) -> dict:
    t0 = time.time()
    question = question.strip()[:300]
    model = model or analyst.LLM_MODEL
    key = (norm(question), use_llm, model)
    if cache and key in _CACHE:
        return {**_CACHE[key], "secondes": round(time.time() - t0, 1), "cache": True}
    fk = norm(question)
    if cache and fk in _FACTS:
        q, facts = _FACTS[fk]
        facts = [dict(f) for f in facts]
    else:
        q, facts = gather(question, b, cycle)
        if cache:
            _FACTS[fk] = (q, [dict(f) for f in facts])
    res = {"question": question, "interpretation": q, "faits": facts, "reponse": None, "generated_by": "calcul",
           "model": None, "essais": 0, "probleme": None, "sources": []}
    if use_llm and len(facts) >= 2:          # un seul fait : la réponse calculée dit déjà tout
        msgs = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Faits :\n{facts_block(facts)}\n\nQuestion : {question}"}]
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if attempt > 1 and time.time() - t0 > TIME_BUDGET:
                break
            res["essais"] = attempt
            try:
                # pas de num_ctx propre : un contexte différent des autres appels forcerait Ollama à recharger 5 Go
                out, raw = analyst.call_llm(msgs, schema=analyst.TEXT, model=model, num_predict=NUM_PREDICT)
            except analyst.LLMError as exc:
                res["probleme"] = str(exc)
                if "JSON" in str(exc):          # réponse mal formée : on redemande ; Ollama absent ou lent : on arrête
                    continue
                break
            ans = normalize_citations(str(out.get("reponse", "")).strip())
            src = [int(x) for x in out.get("sources") or [] if str(x).isdigit()]
            src = sorted(set(src) | {int(x) for x in CITE.findall(ans)} | infer_citations(ans, facts))
            pb = problems(ans, facts, question, src, must_name(q, question, facts))
            if copied(ans, facts):
                pb.append("faits recopiés mot pour mot : réponds avec tes propres mots")
            if not pb:
                res.update(reponse=ans, sources=src,
                           generated_by="llm", model=model, probleme=None)
                break
            res["probleme"] = " ; ".join(pb)
            msgs += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": f"Réponse refusée ({res['probleme']}). Réécris-la en respectant les "
                                                 "règles : seulement les faits fournis, chaque fait cité par [F…]."}]
    if res["reponse"] is None:
        res["reponse"] = fallback(q, facts)
        res["sources"] = sorted({int(x) for x in CITE.findall(res["reponse"])})
    res["secondes"] = round(time.time() - t0, 1)
    if cache and (res["generated_by"] == "llm" or not use_llm):
        if len(_CACHE) > 300:
            _CACHE.clear()
            _FACTS.clear()
        _CACHE[key] = res
    return res


def load_cycle() -> dict | None:
    p = ROOT / "observatoire" / "data" / "cycle.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


@lru_cache(maxsize=1)
def load_calendar() -> dict | None:
    p = ROOT / "observatoire" / "data" / "calendrier.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def export_examples(out: Path = EXAMPLES_OUT, model: str | None = None, on_progress=print) -> list[dict]:
    """Réponses aux questions d'exemple, pour le site public quand l'assistant en direct n'est pas joignable."""
    from . import outlook
    b, cycle = outlook.bundle(), load_cycle()
    rows = []
    for qn in EXAMPLES:
        r = ask(qn, b, cycle, model=model)
        on_progress(f"  {qn} -> {r['generated_by']} ({r['essais']} essai(s), {r['secondes']} s)"
                    + (f" | {r['probleme']}" if r["probleme"] else ""))
        rows.append(r)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows
