# API Data FlavorTrends : guide d'intégration

Pour l'équipe tech qui branche une application (dashboard, supermarché 3D, assistant) sur l'API Data.

- Contrat complet et à jour : [`api/openapi.json`](../api/openapi.json) (OpenAPI 3.1, version **1.5.0**, 20 routes).
- Version interactive : `/docs` (Swagger) ou `/redoc`, une fois l'API lancée.

## 1. Où trouver l'API

| Environnement | Adresse | Lancement |
|---|---|---|
| Poste local | `http://127.0.0.1:8000` | `flavortrends serve` |
| Docker (image publiée sur GHCR) | `http://localhost:8000` | `docker run -p 8000:8000 ghcr.io/hetic-hackathon-givaudan-2026-fischer/matcha-data:latest` |
| Application (`compose.yml`) | `http://data:8000` (service `data`) | `docker compose up` côté hackathon-app |

L'image Docker sert les données de `data/sample` telles qu'elles étaient au moment du build. Ollama n'y est pas
installé : l'assistant (`POST /api/v1/ask`) y donne sa réponse calculée, et les explications (`/insight`) leur texte
modèle. Sur un poste où Ollama tourne, les mêmes routes renvoient le texte rédigé par l'IA.

## 2. Conventions

- **Format** : JSON en UTF-8. Les champs sont en français (`aroma_name`, `donnees_jusqu_a`…).
- **Authentification** : aucune. **CORS** : ouvert à toutes les origines.
- **Lecture seule**, sauf `POST /api/v1/simulate` et `POST /api/v1/ask`, qui calculent sans rien enregistrer.
- **Évolutions** : en fraction, avec `0.25` pour +25 %, toujours comparées aux **mêmes mois un an avant**.
- **Dates** : `generated_at` en ISO 8601 UTC ; les mois en `AAAA-MM` (`"2026-10"`).
- **`null`** veut dire « pas de valeur fiable ». Par exemple, `direction: null` signifie que le système ne tranche
  pas : à afficher comme « non tranchée », jamais comme une baisse.
- **Fiabilité** : chaque affirmation porte son taux mesuré (`justesse_mesuree`, `fiabilite_mesuree`, entre 0 et 1).
  Affichez-le à côté de l'affirmation.
- **Fraîcheur** : les données changent une fois par mois. `GET /api/v1/health` donne leur date de calcul : rien ne
  sert d'appeler l'API plus souvent que nécessaire.

### Valeurs acceptées

Toute autre valeur renvoie une erreur `422` (voir section 5).

| Paramètre | Valeurs |
|---|---|
| `geo` | `WORLD` (monde), `FR`, `GB`, `DE`, `ES`, `IT`, `CH`, `US`, `CA`, `BR`, `MX`, `JP`, `KR`, `IN`, `TH`, `AU` |
| `segment` (marché) | `boissons`, `laitier` (produits laitiers et glaces), `sucre`, `sale`, `nutrition` |
| `region` | `europe` (FR GB DE ES IT CH), `ameriques` (US CA BR MX), `asie_pacifique` (JP KR IN TH AU) |
| `horizon` | `3 mois`, `6 mois`, `12 mois` (dans une URL : `3%20mois`) |
| `confidence` | `très sûre`, `sûre`, `incertaine` |
| `focus` (`/insight`) | `complete`, `trend`, `buzz`, `emerging`, `business` |
| `trend_id` | identifiant d'arôme en minuscules : `matcha`, `yuzu`, `passion_fruit`… La liste est dans `GET /api/v1/trends` |

## 3. Les routes

Temps de réponse mesurés sur un PC portable, avec les données en mémoire.

### Système

| Route | Rôle | Temps |
|---|---|---|
| `GET /api/v1/health` | l'API répond-elle, et de quand datent les données | immédiat |
| `GET /api/v1/ai/health` | Ollama est-il joignable, et quel modèle est utilisé. Précharge le modèle si possible | < 1 s |

### Données (version 1.2.0, inchangées)

| Route | Rôle |
|---|---|
| `GET /api/v1/trends` | les 102 arômes, filtres `category`, `status`, `include_series` |
| `GET /api/v1/product-types` | les 14 types de produits (rayons du supermarché 3D) |
| `GET /api/v1/trends/{trend_id}` | la fiche complète d'un arôme |
| `GET /api/v1/trends/{trend_id}/packet` | la fiche en Markdown (`text/plain`) |
| `GET /api/v1/model-metrics` | la validation du modèle V2 |
| `POST /api/v1/simulate` | le calculateur « et si… » : probabilité qu'une hausse soit durable |
| `GET /api/v1/ai/indicators` | les indicateurs métier des 102 arômes |
| `GET /api/v1/trends/{trend_id}/insight` | l'explication rédigée par l'IA. La 1re fois : 20 à 60 s, puis en cache. `use_llm=false` : immédiat |

### Prévisions et décisions (nouvelles en 1.5.0)

| Route | Rôle | À utiliser pour |
|---|---|---|
| `GET /api/v1/priorities?geo=FR&segment=boissons` | chaque arôme d'un pays dans **un seul** niveau d'action | l'écran « Que faire ce mois-ci » |
| `GET /api/v1/regions/{region}/priorities` | une région d'un coup : pays où agir, surveiller… | une vue par région |
| `GET /api/v1/trends/{trend_id}/forecast?geo=FR` | la prévision à 3, 6 et 12 mois, avec fourchette à 80 %, confiance et fiabilité | la fiche d'un arôme |
| `GET /api/v1/trends/{trend_id}/countries` | un arôme dans tous les pays | une comparaison entre pays |
| `GET /api/v1/trends/{trend_id}/scenarios?geo=FR` | trois scénarios à 12 mois (haut, central, bas) | la fiche d'un arôme |
| `GET /api/v1/forecasts?geo=FR&horizon=3%20mois&confidence=sûre` | les arômes d'un pays classés par évolution prévue | les classements |
| `GET /api/v1/signals?geo=FR` | ce mois-ci : directions sûres et verdicts durable / buzz | un bandeau d'actualité |
| `GET /api/v1/diffusion/radar` | les décollages récents à surveiller dans d'autres pays | la veille |
| `GET /api/v1/reliability` | toute la fiabilité mesurée, dont la **vérification 2026** (`verification_apres_test`) | le panneau « Fiabilité » |
| `POST /api/v1/ask` | l'assistant : une question en français, une réponse appuyée sur des faits | un chat ou une barre de recherche |

Les niveaux d'action (`niveau`) valent `agir`, `surveiller`, `prudence`, `recul` ou `neutre`. Affichez toujours le
libellé fourni (`libelle`) et la phrase `raison` : ils sont rédigés pour un utilisateur final.

## 4. Recettes

### Écran « Que faire ce mois-ci » d'un pays

```js
const r = await fetch(`${API}/api/v1/priorities?geo=FR&segment=boissons`);
if (!r.ok) return showError(await r.json(), r.status);           // voir section 5
const p = await r.json();
// p.niveaux = [{ niveau: "agir", libelle, definition, nombre, aromes: [{ aroma_name, raison, fiabilite_mesuree, ... }] }, ...]
// p.donnees_jusqu_a = "2026-10" : à afficher (« données jusqu'à octobre 2026 »)
```

### Assistant en deux temps (réponse immédiate, puis version rédigée par l'IA)

La réponse de l'IA prend de 10 à 25 s sur processeur. Pour ne jamais laisser l'utilisateur devant un écran vide :

```js
const ask = (question, use_llm) => fetch(`${API}/api/v1/ask`, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ question, use_llm }),
  signal: AbortSignal.timeout(use_llm ? 90_000 : 15_000),
}).then(async (r) => { if (!r.ok) throw Object.assign(new Error("ask"), { status: r.status, body: await r.json() }); return r.json(); });

render(await ask(q, false));          // 1) immédiat : réponse calculée et faits numérotés
const full = await ask(q, true);      // 2) version de l'IA, déjà contrôlée côté serveur
if (full.generated_by === "llm") render(full);   // sinon, garder la réponse calculée
```

- **`faits`** : les faits utilisés, numérotés `[F1]`, `[F2]`… Affichez-les sous la réponse ; ils viennent des calculs,
  jamais de l'IA.
- **`sources`** : les numéros des faits cités, à mettre en évidence.
- **`generated_by`** : `llm` (texte rédigé par l'IA et validé) ou `calcul` (réponse calculée, si l'IA est absente,
  lente ou refusée par les contrôles).
- **`probleme`** : la raison d'un refus de l'IA. C'est utile pour le débogage, pas pour l'utilisateur.
- **Cache** : une même question posée deux fois répond instantanément.

### Fiche d'un arôme dans un pays

Trois appels indépendants, à lancer en parallèle :

```js
const [fc, sc, cs] = await Promise.all([
  `${API}/api/v1/trends/matcha/forecast?geo=FR`,
  `${API}/api/v1/trends/matcha/scenarios?geo=FR`,
  `${API}/api/v1/trends/matcha/countries`,
].map((u) => fetch(u).then((r) => (r.ok ? r.json() : null))));   // 404 = pas de prévision dans ce pays : masquer le bloc
```

## 5. Erreurs

Toutes les erreurs renvoient du JSON avec un champ `detail`. Les réponses ci-dessous ont été obtenues sur l'API réelle.

| Code | Quand | Exemple de `detail` | Que faire côté application |
|---|---|---|---|
| **404** | arôme inconnu | `"Arôme inconnu : pitaya"` | proposer la liste (`GET /api/v1/trends`) |
| **404** | pas de prévision pour cet arôme dans ce pays (volume de recherche trop faible) | `"Pas de prévision pour yuzu / JP (volume de recherche trop faible dans ce pays)"` | masquer le bloc, ou proposer `geo=WORLD` ; ce n'est pas une panne |
| **422** | paramètre ou corps invalide (valeur hors liste, question trop courte, JSON mal formé) | une **liste** d'erreurs, voir ci-dessous | corriger l'appel ; afficher `msg` en mode développeur |
| **503** | résultats absents côté serveur (calcul jamais lancé) | `"Résultats absents (previsions.json) : lancez flavortrends forecast / v4 / diffusion"` | afficher « données indisponibles » ; ne pas réessayer en boucle |
| **500** | erreur inattendue | `"Erreur interne de l'API (détail dans le journal du serveur)"`, avec `"error": "internal_error"` | réessayer une fois, puis afficher une erreur générique |

Une erreur `422` a la forme standard de FastAPI. `loc` indique où se trouve le problème (`query`, `path` ou `body`,
puis le nom du champ) :

```json
{"detail": [{"type": "literal_error", "loc": ["query", "geo"],
             "msg": "Input should be 'WORLD', 'FR', 'GB', …, 'TH' or 'AU'", "input": "XX"}]}
```

Autres cas réels :
- `segment=bonbons` → `loc: ["query","segment"]` ;
- `region=afrique` → `loc: ["path","region"]` ;
- question de 2 caractères → `type: "string_too_short"`, `loc: ["body","question"]` ;
- JSON mal formé → `type: "json_invalid"`.

Quelques cas qui ne sont **pas** des erreurs :
- Ollama absent ou lent : `POST /api/v1/ask` et `/insight` répondent quand même en **200**, avec
  `generated_by: "calcul"` (ou `fallback`) et la raison dans `probleme` (ou `llm_error`).
- `direction: null` ou `confiance: "incertaine"` : le système ne tranche pas. C'est une réponse valide.

Une fonction d'affichage simple :

```js
function showError(body, status) {
  if (status === 422) return console.warn("Appel invalide :", body.detail.map((d) => `${d.loc.join(".")} : ${d.msg}`));
  if (status === 404) return notice(body.detail);                   // message déjà lisible
  if (status === 503) return notice("Données indisponibles pour le moment.");
  return notice("Erreur du serveur, réessayez dans un instant.");
}
```

## 6. Versions

| Version | Changements |
|---|---|
| 1.2.0 | 10 routes : arômes, fiches, modèle V2, simulateur, explications IA |
| **1.5.0** | 10 routes ajoutées : prévisions (`/forecast`, `/forecasts`, `/countries`, `/scenarios`), niveaux d'action (`/priorities`, `/regions/{region}/priorities`, `/signals`), `/diffusion/radar`, `/reliability` (avec la vérification 2026) et l'assistant `POST /ask`. Les 10 routes de la 1.2.0 sont inchangées : rien ne casse côté application. |

Pour régénérer le contrat après une modification de l'API :

```bash
python -c "import json; from flavortrends.api import app; open('api/openapi.json','w',encoding='utf-8',newline='\n').write(json.dumps(app.openapi(), ensure_ascii=False, indent=2)+'\n')"
```
