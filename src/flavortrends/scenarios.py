"""Jour 4 : moteur de scénarios (remplace MiroFish : 100 % local, aucun service externe).

Pour chaque arôme et chaque pays, trois scénarios à 12 mois, CHIFFRÉS par nos modèles validés (rien n'est inventé) :
- haut    : borne haute de la fourchette de prévision à 80 % (dépassée environ 1 fois sur 10) ;
- central : prévision de la combinaison pondérée (jour 3) ;
- bas     : borne basse de la fourchette à 80 % ;
chacun comparé aux MÊMES MOIS UN AN AVANT. S'y ajoutent les signaux qui feraient basculer vers un scénario :
direction à 3 mois et sa confiance, verdict V4 durable / buzz si une hausse est en cours, radar de diffusion.

L'IA locale (Ollama) ne fait que RÉDIGER à partir de ces faits ; contrôles : français, aucun chiffre absent des
faits, pas de recopie des consignes, nom de l'arôme cité. En cas d'échec : texte de secours calculé.
Au-delà de 12 mois, aucun chiffre n'est publié (non validé sur le passé) : seulement la logique des scénarios.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

import pandas as pd

from . import analyst
from .config import ROOT

log = logging.getLogger(__name__)

OUT_DIR = ROOT / "data" / "sample" / "scenarios"
SCHEMA = {"type": "object", "required": ["haut", "central", "bas", "a_surveiller"], "properties": {
    "haut": {"type": "string", "minLength": 40}, "central": {"type": "string", "minLength": 40},
    "bas": {"type": "string", "minLength": 40}, "a_surveiller": {"type": "string", "minLength": 30}}}
SYSTEM = ("Tu es analyste des tendances alimentaires chez un fabricant d'arômes. Tu rédiges en français, pour un "
          "chef de produit, trois scénarios à 12 mois pour un arôme. Utilise UNIQUEMENT les faits fournis ; "
          "n'invente aucun chiffre, aucune marque, aucun événement, aucune cause (ne dis pas pourquoi : nos données "
          "ne le disent pas ; jamais « en raison de », « grâce à », « à cause de », ni l'économie). "
          "Dans « haut », « central » et « bas », N'ÉCRIS AUCUN NOMBRE : écris exactement [CHIFFRE] à l'endroit où "
          "va le chiffre à 12 mois de CE scénario (il est inséré automatiquement), et ne parle jamais des autres "
          "scénarios ni de la fourchette. Exemple : « Le safran reculerait de [CHIFFRE] sur un an ; ce scénario "
          "suppose un intérêt qui retombe. » Écris au conditionnel (« progresserait », « reculerait »), dans le "
          "sens du chiffre de ce scénario, car il s'agit d'une projection. Chaque scénario : deux phrases claires, "
          "avec le nom de l'arôme. Nos données mesurent UNIQUEMENT les recherches en ligne : ne parle jamais de "
          "ventes, de prix, de demande, de consommateurs, de restaurants, de marché ni de réseaux sociaux "
          "(dis « l'intérêt » ou « les recherches » au lieu de « la demande »). "
          "« a_surveiller » : seulement les signaux présents dans les faits (direction des recherches à 3 mois et "
          "sa confiance, verdict de durabilité, décollage dans un pays en avance) et vers quel scénario ils "
          "pencheraient ; la valeur à 3 mois est une prévision, au conditionnel (« progresseraient »), jamais un "
          "fait passé ; dans « a_surveiller », écris-la en clair telle qu'elle figure dans les faits (jamais "
          "[CHIFFRE], réservé aux trois scénarios).")
# [CHIFFRE] et ses variantes fréquentes chez le 7B : {CHIFFRE}, [Chiffre %], ou CHIFFRE en majuscules sans crochets.
SLOT = re.compile(r"(?:[+\-−]\s*)?(?:[\[{(<]\s*chiffre\s*%?\s*[\]})>]|(?-i:\bCHIFFRE\b))(?:\s*%)?", re.I)


def _pct(x) -> str:
    """Arrondi unique (au point près, à l'arrondi commercial) : mêmes chiffres partout (faits, textes, résumé)."""
    if x is None or pd.isna(x):
        return "n.d."
    v = int(abs(x) * 100 + 0.5) * (1 if x >= 0 else -1)
    return f"{v:+d} %"


def _val(row: pd.Series, key: str):
    """Valeur d'une colonne, ou None si absente / vide (NaN)."""
    v = row.get(key)
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else v


def _move(x) -> str:
    """Verbe accordé au signe : « progresserait de +12 % », « reculerait de -8 % », « resterait stable »."""
    if x is None or pd.isna(x):
        return "évoluerait de façon incertaine"
    if abs(x) < 0.005:
        return "resterait stable"
    return f"{'progresserait' if x > 0 else 'reculerait'} de {_pct(x)}"


def load_inputs(forecast_path: Path | None = None, v4_path: Path | None = None,
                radar_path: Path | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    fc = pd.read_json(forecast_path or ROOT / "data" / "sample" / "forecast" / "previsions.json")
    v4p = v4_path or ROOT / "data" / "sample" / "v4" / "v4_hausses_en_cours.csv"
    v4 = pd.read_csv(v4p) if Path(v4p).exists() else pd.DataFrame()
    rp = radar_path or ROOT / "data" / "sample" / "diffusion" / "radar.json"
    radar = pd.read_json(rp) if Path(rp).exists() else pd.DataFrame()
    return fc, v4, radar


def facts_for(row: pd.Series, name: str, geo_label: str, v4: pd.DataFrame, radar: pd.DataFrame) -> tuple[str, dict]:
    """Faits chiffrés (texte donné à l'IA) et scénarios calculés."""
    sc = {"haut": row.get("haut_12 mois"), "central": row.get("evol_12 mois"), "bas": row.get("bas_12 mois")}
    lines = [f"Arôme : {name} ({geo_label}).",
             f"Recherches dans 12 mois, comparées aux mêmes mois un an avant : scénario central {_pct(sc['central'])}, "
             f"scénario haut {_pct(sc['haut'])}, scénario bas {_pct(sc['bas'])} (fourchette à 80 %).",
             f"Dans 3 mois : {_pct(_val(row, 'evol_3 mois'))} ; direction "
             f"{_val(row, 'direction_3 mois') or 'non tranchée'}, confiance {_val(row, 'confiance_3 mois') or 'incertaine'}."]
    signals = []
    if len(v4):
        cur = v4[(v4["geo"] == row["geo"]) & (v4["flavor_id"] == row["flavor_id"])]
        if len(cur):
            c = cur.iloc[0]
            lines.append(f"Hausse en cours depuis {str(c['alert_month'])[:7]} : verdict de durabilité « {c['verdict']} » "
                         f"(probabilité durable {c['p_durable'] * 100:.0f} %).")
            signals.append(f"verdict {c['verdict']}")
    if len(radar):
        rd = radar[(radar["flavor_id"] == row["flavor_id"]) & (radar["a_surveiller"] == row["geo"])]
        if "suivi_12_mois_mesure" in rd and "taux_de_base" in rd:     # seulement les paires meilleures que le hasard
            rd = rd[rd["suivi_12_mois_mesure"] > rd["taux_de_base"]]
        for r in rd.head(2).itertuples():
            lines.append(f"Diffusion : l'arôme a décollé en {r.decollage} ({str(r.date_decollage)[:7]}), un pays qui "
                         f"précède souvent ce marché.")
            signals.append(f"décollé en {r.decollage}")
    return "\n".join(lines), {"scenarios": sc, "signaux": signals}


def fallback(name: str, sc: dict, row: pd.Series, signals: list[str]) -> dict:
    d3, conf = _val(row, "direction_3 mois"), _val(row, "confiance_3 mois") or "incertaine"
    watch = ("Signal à 3 mois : " + (f"{d3} ({conf})" if d3 else "direction non tranchée") +
             (" ; " + ", ".join(signals) if signals else "") + ".")
    ref = "par rapport aux mêmes mois un an avant"
    return {"haut": f"Scénario haut : {name} {_move(sc['haut'])} {ref}, si la dynamique actuelle s'accélère.",
            "central": f"Scénario central : {name} {_move(sc['central'])} {ref}, la trajectoire la plus probable "
                       "selon nos prévisions.",
            "bas": f"Scénario bas : {name} {_move(sc['bas'])} {ref}, si l'intérêt retombe.",
            "a_surveiller": watch}


# Explications causales que nos données ne contiennent pas (le petit modèle les invente volontiers).
SPECULATION = re.compile(
    r"probablement d[uû]e?s?|en raison d|à cause d|grâce à|s'explique|réputation|confiance des consommateurs"
    r"|économi|récession|pandémie|inflation|influenceu|tiktok|instagram", re.I)


LABELS = re.compile(r"a_surveiller|\b(?:haut|central|bas)\s*:", re.I)
# Ce que nos données NE mesurent PAS (elles mesurent des recherches) : le 7B en invente volontiers comme « signaux ».
OFF_DATA = re.compile(r"\bventes?\b|\bvend|\bprix\b|\bdemande\b|restaura|commande|fournisseur|consommat|clients?\b"
                      r"|r[ée]seaux sociaux|plateforme|influen|\brecord|ingr[ée]dient|\bsaisonn"
                      r"|gastronom|exotique|\bmode\b", re.I)
# La valeur à 3 mois est une PRÉVISION : pas de passé composé qui la ferait passer pour un fait observé.
PAST = re.compile(r"\b(?:ont|a)\s+(?:progress|recul|baiss|augment|diminu|chut|grimp)", re.I)
# Sens du verbe : un scénario chiffré en baisse ne doit pas « progresser » (et inversement).
UP = re.compile(r"progress|augment|hausse|cro[iî]t|grimp|bondi", re.I)
DOWN = re.compile(r"recul|baiss|diminu|chut|repli", re.I)


# Durées (« 12 mois », « 3 mois », « 1 an ») : ce ne sont pas des chiffres de prévision, elles sont tolérées.
DURATION = re.compile(r"\b\d+\s*(?:mois|ans?)\b", re.I)


def _own_figure(text: str, v) -> re.Pattern | None:
    """Le chiffre de CE scénario écrit en clair (« 20 % », « +20% ») au lieu de [CHIFFRE]."""
    d = _digits(v)
    return re.compile(rf"(?:[+\-−]\s*)?(?<![\d,.]){re.escape(d)}\s*%") if d else None


def fill(cand: dict, figures: dict) -> tuple[dict, list[str]]:
    """Insère le chiffre de chaque scénario à la place de [CHIFFRE] (le LLM n'écrit aucun nombre dans les
    scénarios : il ne peut donc ni se tromper de chiffre ni citer celui d'un autre scénario).
    Tolérances sûres : les durées (« 12 mois ») ; et si le LLM a écrit en clair le chiffre exact de CE scénario
    une seule fois au lieu de [CHIFFRE], il est remis au format commun (le chiffre d'un autre scénario reste refusé)."""
    out, pb = dict(cand), []
    for k in ("haut", "central", "bas"):
        v, t = figures.get(k), cand[k]
        n = len(SLOT.findall(t))
        own = _own_figure(t, v)
        if n == 0 and own is not None and len(own.findall(t)) == 1:
            t, n = own.sub("[CHIFFRE]", t), 1
        rest = DURATION.sub("", SLOT.sub("", t))
        if n != 1:
            pb.append(f"le scénario {k} doit contenir [CHIFFRE] exactement une fois (il en contient {n})")
        elif analyst._numbers(rest):
            extra = ", ".join(sorted(analyst._numbers(rest), key=float)[:4])
            pb.append(f"le scénario {k} ne doit contenir aucun autre nombre que [CHIFFRE] (hors durées « 12 mois ») : "
                      f"retire {extra}")
        out[k] = SLOT.sub(lambda _m, v=v: _pct(v), t).strip()
    return out, pb


def _digits(x) -> str | None:
    """« +43 % » -> « 43 » (pour vérifier qu'un scénario cite SON chiffre)."""
    p = _pct(x)
    return None if p == "n.d." else p.strip("+- %")


def problems(text: dict, facts: str, name: str, figures: dict | None = None) -> list[str]:
    from .cleaning.text import normalize_key
    allx = " ".join(text.values())
    out = []
    if LABELS.search(allx):
        out.append("étiquettes internes recopiées (« a_surveiller : », « haut : »…) : écris des phrases naturelles")
    left = [k for k, v in text.items() if SLOT.search(v)]
    if left:   # [CHIFFRE] n'est remplacé que dans les scénarios : ailleurs il resterait tel quel à l'écran
        out.append(f"[CHIFFRE] laissé dans {', '.join(left)} : là, écris la valeur à 3 mois en clair, telle "
                   "qu'elle figure dans les faits")
    spec = sorted({m.group(0).lower() for m in SPECULATION.finditer(allx)})
    if spec:
        out.append("explications inventées, absentes des faits (" + ", ".join(spec) + ")")
    off = sorted({m.group(0).lower() for m in OFF_DATA.finditer(allx)})
    if off:
        out.append("éléments que nos données ne mesurent pas (" + ", ".join(off) + ") : remplace par « l'intérêt » "
                   "ou « les recherches », et parle seulement des recherches et des signaux fournis")
    if PAST.search(allx):
        out.append("prévision présentée comme un fait passé (« ont progressé »…) : les chiffres à 3 et 12 mois "
                   "sont des prévisions, écris au conditionnel")
    if figures:
        nums = {k: _digits(v) for k, v in figures.items()}
        for k in ("haut", "central", "bas"):
            own, others = nums.get(k), {nums[o] for o in nums if o != k and nums.get(o) and nums[o] != nums.get(k)}
            found = analyst._numbers(text[k])
            if own and own not in found:
                out.append(f"le scénario {k} doit citer son chiffre ({_pct(figures[k])})")
            if found & others:
                out.append(f"le scénario {k} cite le chiffre d'un autre scénario")
            v = figures.get(k)
            if v is not None and not pd.isna(v) and abs(v) >= 0.03:
                wrong, right = (UP, DOWN) if v < 0 else (DOWN, UP)
                if wrong.search(text[k]) and not right.search(text[k]):
                    out.append(f"le scénario {k} va dans le mauvais sens (son chiffre est {_pct(v)})")
    if analyst.PROMPT_LEAK.search(allx):
        out.append("recopie des consignes")
    if analyst._language(allx) != "fr":
        out.append("pas en français")
    bad = analyst.unsupported_numbers(allx, facts)
    if bad:
        out.append(f"chiffres absents des faits : {', '.join(bad[:5])}")
    if not all(normalize_key(name) in normalize_key(text[k]) for k in ("haut", "central", "bas")):
        out.append(f"chaque scénario doit nommer « {name} »")
    return out


def scenario(row: pd.Series, name: str, geo_label: str, v4: pd.DataFrame, radar: pd.DataFrame,
             use_llm: bool = True, model: str | None = None, refresh: bool = False) -> dict:
    facts, calc = facts_for(row, name, geo_label, v4, radar)
    cache = OUT_DIR / f"{row['geo']}__{row['flavor_id']}.json"
    if use_llm and not refresh and cache.exists():
        old = json.loads(cache.read_text(encoding="utf-8"))
        if (old.get("facts") == facts and old.get("model") == (model or analyst.LLM_MODEL)
                and not problems(old["textes"], facts, name, calc["scenarios"])):   # contrôles actuels repassés
            return {**old, "cached": True}
    text, by, err, t0 = None, "fallback", None, time.time()
    if use_llm:
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Faits :\n" + facts}]
        for _ in (1, 2, 3):                  # 3 essais, chacun avec la raison précise du refus
            try:
                out, raw = analyst.call_llm(messages, schema=SCHEMA, model=model, num_predict=700)
            except analyst.LLMError as exc:
                err = str(exc)
                break
            cand = {k: str(out.get(k, "")).strip() for k in SCHEMA["required"]}
            if all(len(v) >= 30 for v in cand.values()):
                cand, pb = fill(cand, calc["scenarios"])
                pb += [p for p in problems(cand, facts, name, calc["scenarios"]) if p not in pb]
            else:
                pb = ["réponse incomplète"]
            if not pb:
                text, by, err = cand, "llm", None
                break
            err = "réponse rejetée : " + " ; ".join(pb)
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": "Problèmes : " + " ; ".join(pb) + ". Corrige et renvoie le JSON "
                                                     "complet, en français ; dans chaque scénario, aucun nombre, "
                                                     "seulement [CHIFFRE] une fois."}]
    if text is None:
        text = fallback(name, calc["scenarios"], row, calc["signaux"])
    res = {"geo": row["geo"], "flavor_id": row["flavor_id"], "aroma_name": name, "horizon": "12 mois",
           "reference": "mêmes mois un an avant", "chiffres": {k: (None if pd.isna(v) else round(float(v), 6))
                                                              for k, v in calc["scenarios"].items()},
           "textes": text, "signaux": calc["signaux"], "facts": facts, "generated_by": by,
           "model": (model or analyst.LLM_MODEL) if by == "llm" else None, "llm_error": err,
           "secondes": round(time.time() - t0, 1), "cached": False,
           "au_dela_12_mois": "aucun chiffre publié : non validé sur le passé"}
    if by == "llm":
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res
