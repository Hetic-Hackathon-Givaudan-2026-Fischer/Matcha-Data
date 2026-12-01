# API Data FlavorTrends : guide d'intégration (v2)

Pour l'équipe tech qui branche une application (dashboard, supermarché 3D, assistant) sur l'API Data.

- Contrat complet et à jour : [`api/openapi.json`](../api/openapi.json) (OpenAPI 3.1, version **2.1.0**, 21 routes).
- Version interactive : `/docs` (Swagger) ou `/redoc`, une fois l'API lancée.
- Pourquoi la v2 : [ADR 0017 de hackathon-app](https://github.com/Hetic-Hackathon-Givaudan-2026-Fischer/hackathon-app/blob/develop/docs/adr/0017-refacto-api-data-ia-v2.md)
  (identifiants entiers, un seul vocabulaire, erreurs typées). La v1 est retirée.

## 1. Où trouver l'API

| Environnement | Adresse | Lancement |
|---|---|---|
| Poste local | `http://127.0.0.1:8000` | `flavortrends serve` |
| Docker (image GHCR) | `http://localhost:8000` | `docker run -p 8000:8000 ghcr.io/hetic-hackathon-givaudan-2026-fischer/matcha-data:2.1.0` |
| Application (`compose.yml`) | `http://data:8000` (service `data`) | `docker compose up` côté hackathon-app |

L'image sert les données de `data/sample` telles qu'elles étaient au moment du build (`generated_at` donne leur
date). Sans Ollama, l'assistant et les explications répondent quand même, avec un texte calculé.

## 2. Conventions

- **Identifiants** : un arôme a un `id` **entier** stable (`GET /api/v2/flavors`). Le `slug` (`"matcha"`) est un champ
  lisible, jamais un identifiant : `GET /api/v2/flavors/matcha` répond `422`. Tout objet qui désigne un arôme porte
  `flavor_id` (entier) et `flavor_name`.
- **Clés et codes** en anglais (`horizon_months`, `confidence: "high"`) ; **libellés et textes** en français
  (`*_label`, `reason`, `texts`…). Les codes de taxonomie (familles, types de produit, segments, régions, pays) sont
  ceux du pipeline.
- **Évolutions et probabilités** en ratio : `0.25` = +25 %, toujours comparé aux **mêmes mois un an avant**.
- **Dates** : `generated_at` en ISO 8601 UTC ; mois en `YYYY-MM`, clés suffixées `_month`.
- **`null`** = pas de valeur fiable. `direction: null` : le système ne tranche pas (à afficher « non tranchée »).
- **Fiabilité** : chaque affirmation porte son taux mesuré sur 2019-2025 (`measured_accuracy`, entre 0 et 1).
- **Authentification** : en-tête `X-API-Key`, exigé si le serveur définit `API_KEY` (vide en local).
  `GET /api/v2/health` reste libre. **CORS** : `CORS_ORIGINS` (vide : toutes les origines).

### Vocabulaire

| Concept | Valeurs |
|---|---|
| `confidence` | `high`, `medium`, `low` (prévisions, scores, indicateurs : une seule échelle) |
| `direction` | `up`, `down`, `null` |
| `verdict` | `durable`, `buzz`, `uncertain` |
| `level` (niveau d'action) | `act`, `watch`, `caution`, `decline`, `neutral` (+ `label` à afficher) |
| `status` (arôme) | `durable_rise`, `buzz_rise`, `uncertain_rise`, `seasonal_rise`, `declining`, `stable`, `insufficient_volume` (+ `status_label`) |
| `momentum` (indicateurs IA) | `exploding`, `emerging`, `growing`, `seasonal`, `stable`, `declining`, `insufficient_data` |
| `horizon_months` | `3`, `6`, `12` |
| `months_after_alert` | `0`, `3`, `6` (moment du verdict de durabilité) |

### Paramètres acceptés

Toute autre valeur renvoie `422`.

| Paramètre | Valeurs |
|---|---|
| `flavor_id` (chemin) | entier, voir `GET /api/v2/flavors` |
| `geo` | `WORLD`, `FR`, `GB`, `DE`, `ES`, `IT`, `CH`, `US`, `CA`, `BR`, `MX`, `JP`, `KR`, `IN`, `TH`, `AU` |
| `segment` | `boissons`, `laitier`, `sucre`, `sale`, `nutrition` |
| `region` | `europe` (FR GB DE ES IT CH), `ameriques` (US CA BR MX), `asie_pacifique` (JP KR IN TH AU) |
| `horizon_months` | `3`, `6`, `12` |
| `confidence` | `high`, `medium`, `low` |
| `product_type`, `status` (`/flavors`) | égalité stricte sur un code |
| `focus` (`/insight`) | `complete`, `trend`, `buzz`, `emerging`, `business` |

## 3. Les routes

### Système et données

| Route | Rôle |
|---|---|
| `GET /api/v2/health` | l'API répond-elle, date des données (sans clé) |
| `GET /api/v2/flavors` | les 102 arômes ; filtres `product_type`, `status` |
| `GET /api/v2/flavors/{flavor_id}` | la fiche complète d'un arôme, avec `weekly_search_index` |
| `GET /api/v2/flavors/{flavor_id}/packet` | la fiche en Markdown (`text/plain`) |
| `GET /api/v2/product-types` | les 14 types de produits |
| `GET /api/v2/model-metrics` | la validation du modèle V2 |
| `POST /api/v2/simulate` | « et si… » : `growth_13w`, `volatility_26w`, `spike_ratio`, `acceleration` → probabilité durable |

### IA (LLM local)

| Route | Rôle | Temps |
|---|---|---|
| `GET /api/v2/ai/health` | Ollama joignable, modèle installé (lecture seule) | < 1 s |
| `POST /api/v2/ai/warmup` | charge le modèle avant la première question | < 1 s |
| `GET /api/v2/ai/indicators` | indicateurs métier des 102 arômes, sans LLM | immédiat |
| `GET /api/v2/flavors/{flavor_id}/insight` | explication rédigée par l'IA (`use_llm=false` : immédiat) | 20 à 80 s la 1re fois |
| `POST /api/v2/ask` | une question en français, une réponse appuyée sur des faits | 10 à 50 s (`use_llm=false` : immédiat) |

### Prévisions et décisions

| Route | Rôle |
|---|---|
| `GET /api/v2/priorities?geo=FR&segment=boissons` | chaque arôme d'un pays dans **un** niveau d'action |
| `GET /api/v2/regions/{region}/priorities` | une région : pour chaque arôme, les pays où agir, surveiller… |
| `GET /api/v2/flavors/{flavor_id}/forecast?geo=FR` | prévision 3/6/12 mois, fourchette à 80 %, confiance, fiabilité |
| `GET /api/v2/flavors/{flavor_id}/countries` | un arôme dans tous les pays |
| `GET /api/v2/flavors/{flavor_id}/scenarios?geo=FR` | trois scénarios à 12 mois |
| `GET /api/v2/forecasts?geo=FR&horizon_months=3&confidence=high` | classement d'un pays par évolution prévue |
| `GET /api/v2/signals?geo=FR` | ce mois-ci : directions sûres, hausses durables, buzz probables |
| `GET /api/v2/diffusion/radar?geo=ES` | décollages récents à surveiller (`geo` = pays suiveur) |
| `GET /api/v2/reliability` | toute la fiabilité mesurée, vérification 2026 comprise |

## 4. Recettes

### Écran « Que faire ce mois-ci »

```js
const r = await fetch(`${API}/api/v2/priorities?geo=FR&segment=boissons`, { headers: { "X-API-Key": KEY } });
if (!r.ok) return showError(await r.json(), r.status);
const p = await r.json();
// p.levels = [{ level: "act", label, definition, count, flavors: [{ flavor_id, flavor_name, reason, measured_accuracy }] }]
// p.data_until_month = "2026-10"
```

### Assistant en deux temps

```js
const ask = (question, use_llm) => fetch(`${API}/api/v2/ask`, {
  method: "POST", headers: { "Content-Type": "application/json", "X-API-Key": KEY },
  body: JSON.stringify({ question, use_llm }), signal: AbortSignal.timeout(use_llm ? 90_000 : 15_000),
}).then((r) => r.json());

render(await ask(q, false));                     // 1) immédiat : réponse calculée et faits numérotés
const full = await ask(q, true);                 // 2) version rédigée par l'IA, contrôlée côté serveur
if (full.generated_by === "llm") render(full);   // "computed" : garder la réponse calculée
```

`facts` (numérotés `[F1]`…) viennent des calculs, jamais de l'IA ; `sources` liste ceux que cite `answer` ;
`problem` donne la raison d'un refus de l'IA (débogage).

### Fiche d'un arôme dans un pays

```js
const [forecast, scenarios, countries] = await Promise.all([
  `/api/v2/flavors/${id}/forecast?geo=FR`, `/api/v2/flavors/${id}/scenarios?geo=FR`, `/api/v2/flavors/${id}/countries`,
].map((u) => fetch(API + u).then(async (r) => (r.ok ? r.json() : { error: await r.json() }))));
// error.code === "no_forecast" : masquer le bloc ou proposer geo=WORLD ; "flavor_not_found" : identifiant faux
```

## 5. Erreurs

Format : `{"detail": "<phrase lisible>", "code": "<cas>"}`. Testez `code`, jamais la phrase.

| HTTP | `code` | Quand | Que faire |
|---|---|---|---|
| 404 | `flavor_not_found` | l'identifiant n'existe pas | proposer la liste (`GET /api/v2/flavors`) |
| 404 | `no_forecast` | arôme connu, trop peu recherché dans ce pays (ou pays sans données) | masquer le bloc, proposer `geo=WORLD` |
| 401 | `unauthorized` | clé `X-API-Key` absente ou fausse | configuration |
| 503 | `data_missing` | résultats jamais calculés sur ce serveur | « données indisponibles », ne pas réessayer en boucle |
| 500 | `internal_error` | bug, détail dans le journal du serveur | réessayer une fois, puis message générique |
| 422 | — | paramètre ou corps invalide (format FastAPI : `detail` est une liste, `loc` donne le champ) | corriger l'appel |

Ne sont **pas** des erreurs : Ollama absent ou lent (`/ask` et `/insight` répondent en 200 avec
`generated_by: "computed"` ou `"fallback"`), `direction: null`, `confidence: "low"`.

## 6. Versions

| Version | Changements |
|---|---|
| 1.2.0 | 10 routes : arômes, fiches, modèle V2, simulateur, explications IA |
| 1.5.0 | prévisions, niveaux d'action, radar, fiabilité, assistant `POST /ask` |
| **2.1.0** | `POST /api/v2/ask` : `interpretation.horizon` (optionnel, `3 mois` / `6 mois` / `12 mois`) déduit de la date de la question ; faits et réponses écrits pour un commercial (sans jargon), prévisions réelles dans les questions pays / région, chiffres et pourcentages contrôlés contre les faits. Rétrocompatible. |
| **2.0.0** | **Rupture, v1 retirée.** Préfixe `/api/v2`, ressource `flavors` à identifiant entier (colonne `id` de `taxonomy/flavors.csv`), clés et codes anglais, une échelle de confiance, un vocabulaire de verdict, ratios partout, erreurs `{detail, code}` (un arôme inconnu n'est plus un « pas de prévision »), `response_model` sur chaque route, filtres en égalité stricte, `/ai/health` sans effet de bord (`POST /ai/warmup`), `insight` sans `refresh`, `/simulate` réduit aux 4 variables du modèle, champs morts retirés, clé d'API et CORS configurables, `/regions/{region}/priorities` 100 fois plus rapide. |

## 7. Code de l'API

Package `src/flavortrends/api/`, en couches (même architecture que l'API de hackathon-app) :

| Couche | Rôle |
|---|---|
| `core/` | réglages (`API_KEY`, `CORS_ORIGINS`), erreurs métier `{detail, code}`, vocabulaire du contrat (codes anglais) |
| `schemas/` | contrat v2 en Pydantic, un fichier par domaine (`flavors`, `ai`, `forecasts`, `errors`) |
| `repositories/` | fichiers publiés (`data/sample`), identifiants (`taxonomy/flavors.csv`), moteur `outlook`, LLM local |
| `services/` | logique et traduction format interne → contrat (`mappers/`) ; ne dépend que des `Protocol` de `services/ports.py` |
| `v2/` | `router.py` (préfixe `/api/v2`, clé d'API), `deps.py` (**seul** endroit qui choisit les implémentations), `endpoints/` minces |

- Les modules de calcul (`outlook`, `analyst`, `assistant`, `spike2`) restent hors du package : l'API les lit, ne les
  modifie pas. Leurs clés internes (françaises) ne sortent jamais telles quelles : `services/mappers/` traduit.
- Tests : `app.dependency_overrides` remplace un dépôt par un faux (`tests/test_api_v2_layers.py`).
- Une v3 se crée à côté (`api/v3/`), sans casser la v2.

Régénérer le contrat après une modification de l'API :

```bash
python -c "import json; from flavortrends.api import app; open('api/openapi.json','w',encoding='utf-8',newline='\n').write(json.dumps(app.openapi(), ensure_ascii=False, indent=2)+'\n')"
```
