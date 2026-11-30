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
from .config import ROOT

EXAMPLES_OUT = ROOT / "observatoire" / "data" / "assistant_exemples.json"
MAX_FACTS = 14
MAX_ATTEMPTS = 2          # un essai prend ~15 s sur processeur : au-delà, l'attente ne vaut pas la réponse calculée
TIME_BUDGET = 22.0        # secondes : pas de 2e essai si le 1er a déjà pris trop longtemps
NUM_PREDICT = 200         # 2 à 4 phrases tiennent en ~60-150 jetons ; l'écriture (~6 jetons/s sur CPU) fait le délai
_FACTS: dict = {}         # faits d'une question, réutilisés entre la réponse immédiate et la version IA
_CACHE: dict = {}         # même question, mêmes données, même modèle : réponse instantanée
SCHEMA = {"type": "object", "required": ["reponse", "sources"],
          "properties": {"reponse": {"type": "string"}, "sources": {"type": "array", "items": {"type": "integer"}}}}
SYSTEM = ("Tu es l'assistant de FlavorTrends, un observatoire des tendances d'arômes destiné à un fabricant d'arômes. "
          "Tu réponds en français, en 2 à 4 phrases courtes et claires, à la question posée, en t'appuyant UNIQUEMENT sur les "
          "faits numérotés fournis.\nRègles :\n"
          "- cite chaque fait utilisé par son numéro entre crochets, par exemple [F2] ;\n"
          "- n'écris aucun chiffre qui ne figure pas dans les faits ;\n"
          "- n'invente aucune cause (réseaux sociaux, économie, météo, mode…) : les faits ne disent pas pourquoi ;\n"
          "- une prévision n'est pas une certitude : reprends la fiabilité mesurée quand elle est donnée ;\n"
          "- « Rien à signaler » ou « sans direction tranchée » veut dire que le système ne sait pas si les "
          "recherches monteront ou baisseront : ne dis alors ni que ça monte, ni que ça baisse ;\n"
          "- si les faits ne permettent pas de répondre à une partie de la question, dis-le en une phrase ;\n"
          "- les faits sont classés du plus important au moins important : appuie-toi au moins sur les trois "
          "premiers et nomme chaque arôme dont tu parles ;\n"
          "- ne contredis jamais le niveau d'un fait (« Agir maintenant », « Surveiller », « En recul »…) et ne fais "
          "pas de distinction que les faits ne font pas : deux arômes au même niveau se valent ;\n"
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
FACT_UP = re.compile(r"hausse (?:très )?sûre|Agir maintenant|Surveiller|jugée durable", re.I)
FACT_DOWN = re.compile(r"baisse (?:très )?sûre|En recul|Prudence", re.I)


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
    return {"aromes": found[:3], "pays": geos[:4], "region": region, "segment": segment,
            "intention": "risque" if RISK.search(q) else "opportunite"}


def _p(x) -> str:
    v = round(float(x) * 100)
    return f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v)} %"


def _share(x) -> str:
    return f"{round(float(x) * 100)} %"


def _stage(cycle: dict | None, fid: str, geo: str) -> tuple[str, dict] | None:
    if not cycle or fid not in cycle["aromes"] or geo not in cycle["aromes"][fid]["codes"]:
        return None
    k = cycle["aromes"][fid]["codes"][geo][-1]
    if k not in cycle["etapes"]:
        return None
    lab = cycle["etapes"][k]
    return lab, cycle["preuves"]["test_2019_2025"][lab]


def aroma_facts(b: dict, fid: str, geo: str, cycle: dict | None) -> list[dict]:
    from . import outlook
    c = outlook.forecast_card(geo, fid, b)
    who = f"{c['aroma_name']} ({c['geo_label']})"
    lv = c["niveau_action"]
    rel = f" ; ce signal a été juste dans {_share(lv['fiabilite_mesuree'])} des cas sur 2019-2025" \
        if lv.get("fiabilite_mesuree") else ""
    reason = lv["raison"].split(" : ", 1)[-1].rstrip(". ") if lv["raison"].startswith(who) else lv["raison"].rstrip(". ")
    out = [f"{who} : niveau « {lv['libelle']} » ({reason}){rel}"]
    for h in c["horizons"][:2]:
        if h["direction"]:
            out.append(f"{who} : dans {h['horizon']}, {h['direction']} {h['confiance']} des recherches "
                       f"({_p(h['evolution'])} par rapport aux mêmes mois un an avant) ; direction juste dans "
                       f"{_share(h['justesse_mesuree'])} des cas sur 2019-2025")
        elif h["evolution"] is not None:
            out.append(f"{who} : dans {h['horizon']}, prévision {_p(h['evolution'])} par rapport aux mêmes mois un an "
                       f"avant, mais sans direction tranchée : le système ne peut pas dire si les recherches monteront ou "
                       f"baisseront (fourchette de {_p(h['fourchette_80']['bas'])} à {_p(h['fourchette_80']['haut'])})")
    st = _stage(cycle, fid, geo)
    if st:
        out.append(f"{who} : étape du cycle de vie « {st[0]} » ; pour cette étape, chute de plus de 20 % des "
                   f"recherches l'année suivante dans {_share(st[1]['chute_20'])} des cas sur 2019-2025")
    cf = calendar_fact(fid, geo, who)
    if cf:
        out.append(cf)
    return [{"texte": t, "flavor_id": fid, "geo": geo, "nom": c["aroma_name"]} for t in out]


def calendar_fact(fid: str, geo: str, who: str) -> str | None:
    """Saison de l'arôme dans ce pays (calendrier), si elle est nette, avec sa fiabilité mesurée."""
    cal = load_calendar()
    x = ((cal or {}).get("aromes", {}).get(fid, {}).get("pays", {})).get(geo)
    if not x or x["classe"] == "peu saisonnier":
        return None
    ev = cal["preuves"][x["classe"]]
    return (f"{who} : {x['classe']}, pic des recherches en {MONTHS_FR[x['pic'] - 1]} (au-dessus du mois moyen à "
            f"partir de {MONTHS_FR[x['debut_hausse'] - 1]}) ; pour cette classe, le mois de pic s'est répété à un "
            f"mois près dans {_share(ev['pic_a_un_mois'])} des années 2019-2025")


def country_facts(b: dict, geo: str, segment: str | None, risk: bool) -> list[dict]:
    from . import outlook
    p = outlook.priorities(geo, segment, b)
    lv = {x["niveau"]: x for x in p["niveaux"]}
    order = (("recul", 4), ("prudence", 3), ("agir", 2)) if risk else (("agir", 6), ("surveiller", 3), ("prudence", 2))
    out = []
    for n, k in order:
        for a in lv[n]["aromes"][:k]:
            rel = f" ; signal juste dans {_share(a['fiabilite_mesuree'])} des cas sur 2019-2025" \
                if a.get("fiabilite_mesuree") else ""
            out.append({"texte": f"Niveau « {lv[n]['libelle']} » : {a['raison'].rstrip('. ')}{rel}", "flavor_id": a["flavor_id"], "nom": a["aroma_name"],
                        "geo": geo})
    seg = f" (marché : {p['segment_libelle']})" if segment else ""
    out.append({"texte": f"{outlook.GEO_LABELS.get(geo, geo)}{seg}, données jusqu'à {p['donnees_jusqu_a']} : "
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
    from . import outlook, taxonomy
    b = b or outlook.bundle()
    if cycle is None:
        cycle = load_cycle()
    names = {f.flavor_id: [f.name_fr, f.name_en, *f.aliases.get("fr", ()), *f.aliases.get("en", ())]
             for f in taxonomy.read_csv()}
    q = parse(question, names)
    have = set(b["fc"]["geo"])
    facts: list[dict] = []
    if q["aromes"]:
        from . import segments
        geos = q["pays"] or (list(segments.REGIONS[q["region"]][1]) if q["region"] else ["WORLD"])
        for fid in q["aromes"]:
            for g in geos:
                if g in have and len(b["fc"][(b["fc"]["geo"] == g) & (b["fc"]["flavor_id"] == fid)]):
                    facts += aroma_facts(b, fid, g, cycle)
                else:
                    who = f"{outlook.name_of(b, fid)} ({outlook.GEO_LABELS.get(g, g)})"
                    facts.append({"texte": f"{who} : volume de recherche trop faible pour une prévision",
                                  "flavor_id": fid, "geo": g, "nom": outlook.name_of(b, fid)})
                    cf = calendar_fact(fid, g, who)
                    if cf:
                        facts.append({"texte": cf, "flavor_id": fid, "geo": g, "nom": outlook.name_of(b, fid)})
    elif q["region"] and not q["pays"]:
        facts += region_facts(b, q["region"], q["segment"], q["intention"] == "risque")
    else:
        for g in (q["pays"] or ["WORLD"])[:2]:
            if g in have:
                facts += country_facts(b, g, q["segment"], q["intention"] == "risque")
    facts = facts[:MAX_FACTS]
    for i, f in enumerate(facts, 1):
        f["id"] = i
    return q, facts


def facts_block(facts: list[dict]) -> str:
    return "\n".join(f"[F{f['id']}] {f['texte']}" for f in facts)


def problems(answer: str, facts: list[dict], question: str, sources: list | None = None,
             must_name: list[str] | None = None) -> list[str]:
    out = []
    block = facts_block(facts)
    plain = CITE.sub(" ", answer)
    bad = [n for n in analyst.unsupported_numbers(plain, block + " " + question)]
    if bad:
        out.append(f"chiffres absents des faits : {', '.join(bad[:5])}")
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
    if not facts:
        return ("Je n'ai trouvé dans la question ni arôme, ni pays, ni marché suivis par l'observatoire. Essayez par "
                "exemple : « Le matcha en France ? » ou « Quels arômes lancer en boisson en Europe ? ».")
    lead = facts[: (6 if q["aromes"] else 4)]
    return "D'après les résultats calculés : " + " ".join(f"{f['texte'].rstrip('.')} [F{f['id']}]." for f in lead)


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


MONTHS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
             "décembre")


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
