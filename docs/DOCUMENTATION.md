# FlavorTrends : documentation détaillée

Pour les membres de l'équipe (data, tech, produit) qui reprennent, font tourner ou font évoluer le projet.
Pour brancher une application sur l'API, voir [`API.md`](API.md). Pour une présentation rapide, voir le
[`README`](../README.md).

## Sommaire

1. [Objet](#1-objet)
2. [Architecture](#2-architecture)
3. [Organisation du code](#3-organisation-du-code)
4. [Données](#4-données)
5. [Méthodes et fiabilité](#5-méthodes-et-fiabilité)
6. [IA locale](#6-ia-locale)
7. [Le site (observatoire)](#7-le-site-observatoire)
8. [L'API](#8-lapi)
9. [Exploitation](#9-exploitation)
10. [Configuration](#10-configuration)
11. [Tests](#11-tests)
12. [Sécurité, RGPD et licences](#12-sécurité-rgpd-et-licences)
13. [Dépannage](#13-dépannage)
14. [Glossaire](#14-glossaire)

---

## 1. Objet

FlavorTrends suit 102 arômes dans 16 zones (15 pays et le monde) et répond, pour chacun, à quatre questions :

1. **Où vont les recherches** dans 3, 6 et 12 mois ?
2. **Que faire ce mois-ci** : agir, surveiller, être prudent, ou rien ?
3. **Quand lancer** (saison), et à quelle étape de son cycle de vie l'arôme se trouve-t-il ?
4. **À quel point peut-on s'y fier ?**

Le projet tient trois principes :

- **Rien de publié sans mesure.** Toute affirmation est accompagnée de sa fiabilité, mesurée sur des années que la
  mise au point n'a jamais vues.
- **Ne pas trancher quand on ne sait pas.** « Non tranchée » et « incertain » sont des réponses à part entière.
- **Gratuit, open source et local.** Aucun service payant, et l'IA (Ollama) tourne sur l'ordinateur.

## 2. Architecture

```
 Sources publiques                 Collecte (quotidienne)          Base PostgreSQL (Supabase)
 Google Trends, Wikipédia,   ──►   collecteurs, quotas,      ──►   raw.*  (réponses brutes, versionnées)
 Open Food Facts, USDA,            reprises, journal               core.* (données nettoyées)
 Comtrade, presse, YouTube,
 Bluesky, Reddit, Pinterest
            │
            └──► Historique long (data/history/, non publié) : Google Trends mensuel depuis 2004, 16 zones
                         │
                         ▼
                 Modèles (mensuels) : prévision, durable / buzz (V4), niveaux d'action, diffusion,
                 machine à remonter le temps, vérification en conditions réelles, cycle de vie, calendrier
                         │
                         ▼
                 Résultats publiables : data/sample/ (JSON, CSV)          IA locale (Ollama)
                         │                                                 scénarios, explications,
              ┌──────────┴───────────┐                                     assistant (contrôlés)
              ▼                      ▼                                              │
     API Data (FastAPI)      Site statique observatoire/  ◄──────────────────────────┘
     /api/v1/… , /docs       (observatoire/data/*.json)
```

Deux rythmes :

- **Tous les jours** : collecte et nettoyage (phase 1, base de données).
- **Tous les mois** : recalcul des modèles et du site à partir de l'historique, avec `flavortrends actualiser`.

L'API et le site ne lisent que des fichiers déjà calculés : ils répondent instantanément, sans base ni réseau.

## 3. Organisation du code

Tout est dans le paquet Python `src/flavortrends/`, piloté par la commande `flavortrends` (`cli.py`).

| Domaine | Modules | Rôle |
|---|---|---|
| Socle | `config.py`, `db.py`, `http.py`, `locks.py`, `taxonomy.py`, `segments.py`, `product_types.py` | réglages, base, client HTTP avec reprises, verrous anti-doublon, liste des 102 arômes, marchés et régions |
| Collecte | `collectors/` (un fichier par source), `history.py`, `discovery.py`, `trade.py`, `launches.py` | sources quotidiennes ; historique long ; nouveaux arômes candidats ; commerce (Comtrade) ; lancements de produits |
| Nettoyage | `cleaning/` (`text`, `language`, `dedup`, `sponsored`, `privacy`, `mappers`, `pipeline`) | texte, langue, doublons, contenus sponsorisés, pseudonymisation |
| Modèles | `forecast.py`, `foundation.py` (Chronos), `v3.py`, `v4.py`, `actions.py`, `diffusion.py`, `leadlag.py`, `backtest.py`, `spike2.py` | prévision, durable / buzz, niveaux d'action, diffusion entre pays, décalages recherches → lancements |
| Preuves | `casestudy.py`, `timemachine.py`, `verification.py`, `lifecycle.py`, `seasonality.py` | étude de cas, machine à remonter le temps, vérification 2026, cycle de vie, calendrier |
| IA | `analyst.py`, `scenarios.py`, `assistant.py`, `llmjob.py` | appel à Ollama, explications, scénarios, assistant, rédaction reprenable |
| Diffusion | `outlook.py`, `api.py`, `exports.py` | assemblage des fiches, API FastAPI, exports CSV (Orange) |
| Exploitation | `update.py`, `freshness.py`, `quality.py`, `maintenance.py` | mise à jour mensuelle, fraîcheur des sources, contrôles qualité, purge |

Les autres dossiers :

| Dossier | Contenu |
|---|---|
| `observatoire/` | site statique : `index.html`, `app.js`, `style.css`, et ses données dans `data/` |
| `data/sample/` | résultats publiables (lus par l'API et le site) |
| `data/history/` | historique brut, **non publié**, sauf `FICHE_QUALITE.md` |
| `api/openapi.json` | contrat de l'API |
| `taxonomy/` | les arômes et leurs synonymes (`flavors.csv`, `local_aliases.csv`, `entity_overrides.csv`) |
| `migrations/` | schéma SQL de la base |
| `scripts/windows/` | tâches planifiées (`install_tasks.ps1`, `run_job.ps1`) |
| `reddit_devvit/` | application Reddit (comptage de mentions) |
| `tests/` | tests `pytest` |
| `.github/workflows/` | publication de l'image Docker sur GHCR |

## 4. Données

| Source | Mesure | Couverture | Publication |
|---|---|---|---|
| Google Trends | intérêt de recherche (0-100, relatif à chaque requête de 5 arômes) | 16 zones, mensuel depuis 2004, hebdomadaire sur 5 ans | valeurs brutes **non publiées**, seulement nos indicateurs |
| Wikipédia (Pageviews) | vues des articles | 17 langues, 1 433 articles, depuis 2015 | CC0 |
| Open Food Facts | nouveaux produits dont le nom cite l'arôme | 4,9 M produits, 15 pays et monde | ODbL, en citant Open Food Facts |
| USDA FoodData Central | idem, États-Unis (1re apparition d'un code-barres) | fiable de 2020 à 2023 | domaine public |
| UN Comtrade | importations et exportations mensuelles | 15 pays, 46 arômes avec code douanier | redistribution brute interdite : non publié |
| Presse, YouTube, Bluesky, Reddit, Pinterest | mentions et engagement | variable | comptages seulement, aucun texte publié |

Contrôles qualité (détail dans [`data/history/FICHE_QUALITE.md`](../data/history/FICHE_QUALITE.md)) :

- **Cohérence de Google Trends** : deux collectes indépendantes (hebdomadaire sur 5 ans, et mensuelle depuis 2004)
  donnent les mêmes courbes, avec une corrélation médiane de **0,98** sur 1 318 séries.
- **Requêtes suspectes** : une série « monde » qui ressemble à celle d'un pays est détectée et recollectée. Ce cas
  s'est produit et a été corrigé le 17/11/2026.
- **Pics artificiels** : les pics isolés de Wikipédia sont plafonnés, et les imports massifs d'Open Food Facts exclus.
- **Couverture** : de 62 à 84 arômes exploitables sur 102, selon la zone.

**Règle d'or** : Google Trends compare 5 arômes par requête, donc ses niveaux ne sont pas comparables d'une requête à
l'autre. On n'utilise que la **forme** des courbes (croissances, rapports, indices où 100 = moyenne).

## 5. Méthodes et fiabilité

Protocole commun : méthodes, poids et seuils sont **choisis sur 2012-2018**, puis **testés une seule fois sur
2019-2025**. Un résultat de test ne sert jamais à changer une règle. Depuis 2026 s'ajoute une **vérification en
conditions réelles**.

### 5.1 Prévision à 3, 6 et 12 mois (`forecast.py`)

- **Méthode** : combinaison pondérée de quatre prévisions (lissage exponentiel, Theta, Chronos-Bolt, « comme l'an
  dernier »). Les poids ont été choisis sur 2012-2018 :

  | Horizon | Lissage expo. | Theta | Chronos | Comme l'an dernier |
  |---|---|---|---|---|
  | 3 mois | 0,1 | 0,3 | 0,5 | 0,1 |
  | 6 mois | 0,1 | 0,2 | 0,5 | 0,2 |
  | 12 mois | 0 | 0,3 | 0,3 | 0,4 |

- **Lecture** : chaque évolution compare les mois prévus aux **mêmes mois un an avant**, ce qui retire la saison.
- **Confiance** : la direction est « sûre » quand la fourchette de Chronos (élargie ×1,05) est entièrement du même
  côté de zéro. Elle est « très sûre » quand c'est le cas avec 15 points de marge. À 12 mois, aucune direction
  n'est jamais annoncée.
- **Cohérence** : une direction contraire à la prévision publiée n'est jamais affichée (`coherent()`).
- **Fourchette à 80 %** : sa largeur dépend de l'évolution prévue, et elle a été calibrée pour contenir la réalité
  8 fois sur 10.

| Mesure | Test 2019-2025 | Vérifié sur 2026 |
|---|---|---|
| Directions justes à 3 mois | 95,2 % (3 873 annonces) | 96,8 % (565) |
| … « très sûre » | 98,5 % | 98,8 % |
| Directions justes à 6 mois | 87,3 % (1 983) | 89,7 % (116 ; entre 83 et 94 %) |
| Réalité dans la fourchette à 80 % (3 mois) | 82,2 % | 79,7 % |

Limite : une direction n'est tranchée que dans environ 1 cas sur 4 à 3 mois.

### 5.2 Durable ou buzz (`v4.py`)

- **Question** : une hausse en cours tiendra-t-elle ? Une hausse est jugée « durable » si, 10 à 12 mois après
  l'alerte, l'arôme garde au moins la moitié de son gain par rapport à son niveau d'avant.
- **Méthode** : comparaison de modèles sur des validations internes purgées, avec des seuils de confiance visant
  90 % de verdicts « durable » justes. Le verdict est réévalué à +3 et +6 mois.
- **Résultat (test 2019-2025)** : « durable » est juste dans 86,9 % des cas à l'alerte, 89,5 % à +3 mois et 90,1 % à
  +6 mois, contre 75,5 % au hasard. « Buzz probable » est juste dans 63 à 66 % des cas.

### 5.3 Niveaux d'action (`actions.py`)

Chaque arôme reçoit **un seul** niveau par pays, construit uniquement avec les briques validées :

| Niveau | Règle | Fiabilité |
|---|---|---|
| Agir maintenant | hausse en cours jugée durable (V4) | ≈ 90 % à +6 mois, contre 76 % au hasard |
| Surveiller | hausse sûre à 3 mois sans verdict durable, décollage dans un pays souvent en avance, ou signaux contradictoires | signal court terme |
| Prudence | hausse jugée « buzz probable » | ≈ 63 % |
| En recul | baisse sûre à 3 mois | 95 à 98 % |
| Neutre | rien de tranché | — |

Ce qui a été testé puis écarté :

- « Une hausse sûre à 3 mois est une opportunité » : à 12 mois, l'arôme ne fait pas mieux que le hasard (58,5 %
  contre 61,5 %).
- « Recherches en hausse, peu de produits » : même les hausses durables ne sont presque pas suivies de plus de
  lancements dans Open Food Facts.

Le nombre de produits lancés reste affiché, mais uniquement comme contexte.

### 5.4 Diffusion entre pays (`diffusion.py`)

- **Méthode** : on repère sur 2004-2018 les paires de pays « meneur → suiveur », puis on vérifie sur 2019-2025 si
  un décollage chez le meneur est suivi d'un décollage chez le suiveur dans les 12 mois.
- **Résultat** : c'est le cas dans 7,3 % des décollages, contre 5,1 % au hasard. Le signal est faible, et il est
  présenté comme tel (« radar », à croiser avec la prévision).
- **Écarté** : « le Japon annonce l'Europe ». La France suit un décollage japonais dans 5,6 % des cas, contre 6 %
  au hasard.

### 5.5 Machine à remonter le temps (`timemachine.py`)

Les 14 dates du test (janvier et juillet, de 2019 à 2025) sont rejouées avec la règle publiée, à partir des seules
données connues ce jour-là. Les « grandes vagues » mises en avant sont **choisies sur la réalité** (les dates où le
plus de pays ont bondi ou chuté de plus de 30 %), **ratés compris**.

### 5.6 Vérification en conditions réelles (`verification.py`)

Les prévisions faites fin janvier et fin juillet, depuis 2026, sont comparées à la réalité **dès que les mois prévus
sont connus**. Aucun de ces mois n'a servi au réglage, et Chronos-Bolt, publié fin 2024, ne les a pas vus non plus.
La mesure se recalcule chaque mois et intègre 2027 automatiquement. Elle publie un **intervalle de confiance** quand
il y a peu de cas. Les résultats sont dans la section 5.1.

### 5.7 Cycle de vie (`lifecycle.py`)

- **Étapes** : décollage, croissance, maturité, reprise, déclin. Elles sont calculées chaque mois avec le seul passé
  connu, sur la moyenne des 12 derniers mois et selon des seuils ronds fixés à l'avance.
- **Mesuré** : l'étape **ne prévoit pas** la direction de l'année suivante (de 58 à 69 % de hausses selon l'étape,
  pour 66 % en moyenne). Elle mesure en revanche le **risque** : une chute de plus de 20 % l'année suivante arrive
  dans 14 % des cas en décollage, contre 4 % en maturité.
- **Limite** : la date à laquelle un arôme devient mesurable dépend de la normalisation de Google. Elle n'est pas
  comparable entre pays, et n'est donc pas publiée.

### 5.8 Calendrier (`seasonality.py`)

- **Méthode** : chaque mois est divisé par la moyenne mobile centrée sur 12 mois (pour retirer la tendance de fond),
  puis on prend la médiane sur les années. Les classes (très saisonnier, saisonnier, peu saisonnier) sont fixées à
  l'avance.
- **Mesuré** : pour un arôme très saisonnier, le mois de pic appris avant 2019 est retombé à un mois près **84 %**
  des années 2019-2025, contre 25 % au hasard.
- **Correction documentée** : une première version divisait par la moyenne de l'année. Sur un arôme en forte
  croissance, la tendance se déguisait alors en « pic de décembre ». La méthode a été corrigée, puis le test refait.

## 6. IA locale

L'IA (Ollama, modèle open source `qwen2.5:7b`) **ne calcule aucun chiffre**. Elle rédige des textes à partir de
faits calculés en Python, et chaque texte est contrôlé avant d'être publié.

| Usage | Module | Contrôles | Repli |
|---|---|---|---|
| Explications d'un arôme | `analyst.py` | chiffres présents dans les faits, pas de contradiction avec la tendance, pas de cause inventée, pas de consigne recopiée | texte modèle (`fallback`) |
| Trois scénarios à 12 mois | `scenarios.py` | les chiffres viennent de la fourchette à 80 % (l'IA écrit `[CHIFFRE]`, Python le remplace), sans spéculation | texte calculé |
| Assistant « Demandez à FlavorTrends » | `assistant.py` | voir ci-dessous | réponse calculée |

**Fonctionnement de l'assistant :**

1. La question est lue **sans IA** : arômes, pays, régions, marchés et intention sont repérés par mots-clés. Une
   consigne cachée dans la question ne peut donc pas changer les faits récupérés.
2. Les faits viennent des résultats du projet : niveau d'action, prévisions, cycle de vie, calendrier, fiabilité.
   Ils sont numérotés `[F1]`, `[F2]`…, avec un « classement » en tête pour les questions qui portent sur une région.
3. L'IA rédige 2 à 4 phrases en texte libre.
4. La réponse est **refusée** si elle contient un chiffre ou un arôme absent des faits, une cause inventée, une
   hausse ou une baisse qu'aucune prévision sûre n'annonce, si elle recopie les faits mot pour mot, ou si elle oublie
   les arômes principaux.
5. Il y a deux essais au plus, et le second seulement si le premier a pris moins de 22 s. Sinon, la réponse calculée
   est servie.

**Vitesse sur processeur.** L'IA écrit environ 6,5 jetons par seconde, et c'est l'écriture qui coûte, non la lecture
des faits. D'où les choix suivants :

- **Texte libre** plutôt que du JSON imposé, ce qui va 2 à 3 fois plus vite.
- **Modèle gardé en mémoire 15 minutes** (`LLM_KEEP_ALIVE`) et **préchargé** dès que le site vérifie l'IA.
- **Cache** des questions déjà posées.
- **Ne jamais charger deux modèles à la fois** : la RAM s'épuise et tout ralentit.

Résultat mesuré : la réponse calculée est immédiate, et la version de l'IA arrive en 10 à 25 s (médiane 14 s).

**Rédaction reprenable** (`llmjob.py`, commande `flavortrends redaction-ia`) : scénarios, explications et exemples
de l'assistant sont rédigés en tâche de fond. La rédaction reprend là où le PC s'était arrêté, et ne fait plus rien
une fois tout rédigé pour le mois en cours. Couverture actuelle : 98 % des scénarios pour le monde, 97 % pour la
France, et les 102 explications.

## 7. Le site (observatoire)

Le site est statique (HTML, CSS et JavaScript, sans bibliothèque) et se publie tel quel. Il n'y a pas de serveur
applicatif : `app.js` lit les fichiers de `observatoire/data/`.

| Fichier | Contenu | Produit par |
|---|---|---|
| `meta.json` | pays, marchés, régions, date des données, fiabilité (vérification 2026 comprise), sections disponibles | `flavortrends observatoire` |
| `{GEO}.json` (16 fichiers) | les fiches des arômes d'un pays : courbe en indice, horizons, niveau d'action, scénarios | `flavortrends observatoire` |
| `aromes.json` | un arôme dans tous les pays (comparaison) | `flavortrends observatoire` |
| `radar.json`, `etude_matcha.json` | radar de diffusion, étude de cas | `flavortrends observatoire` |
| `machine/index.json`, `machine/{arome}.json` | machine à remonter le temps | `flavortrends machine` |
| `cycle.json` | étape de chaque arôme, pays par pays, mois par mois | `flavortrends cycle` |
| `calendrier.json` | profil saisonnier et classe, avec les preuves | `flavortrends calendrier` |
| `assistant_exemples.json` | réponses d'exemple de l'assistant | `flavortrends assistant --exemples` |

**L'assistant du site** cherche l'API locale sur `http://127.0.0.1:8000`. Une autre adresse se règle avec
`?api=http://hote:port` dans l'URL. S'il ne trouve pas l'API, il affiche les réponses d'exemple. S'il la trouve, il
affiche la réponse calculée tout de suite, puis la version de l'IA.

Couleurs et accessibilité : modes clair et sombre ; les palettes ont été vérifiées pour les daltoniens, et chaque
couleur est doublée d'un symbole ou d'une valeur écrite. Le site s'affiche dès 375 px de large.

## 8. L'API

FastAPI, version 1.5.0, 20 routes. Le guide d'intégration complet (valeurs acceptées, recettes, erreurs avec leurs
réponses réelles) est dans [`API.md`](API.md). Le contrat est dans [`api/openapi.json`](../api/openapi.json).

- Lancement : `flavortrends serve`, puis http://127.0.0.1:8000/docs.
- Les données sont chargées une fois au démarrage. **Relancez l'API après chaque mise à jour mensuelle.**
- Erreurs : `404` (arôme inconnu, ou pas de prévision dans ce pays), `422` (paramètre invalide), `503` (résultats non
  calculés), `500` (erreur inattendue ; le détail reste dans le journal du serveur et n'est jamais envoyé au client).

## 9. Exploitation

### Mise à jour mensuelle

```bash
flavortrends actualiser --llm qwen2.5:7b
```

| Étape | Commande | Durée |
|---|---|---|
| 1. Nouveau mois Google Trends, puis contrôle | (interne à `actualiser`) | variable : pauses de 12 s entre requêtes, reprise le lendemain si Google bloque |
| 2. Fiche qualité | `history report` | courte |
| 3. Durable ou buzz | `v4 --rebuild` | variable |
| 4. Prévisions | `forecast` | l'étape de calcul la plus longue (Chronos sur processeur) |
| 5. Diffusion, niveaux d'action | `diffusion`, `niveaux` | courte |
| 6. Étude de cas, machine à remonter le temps | `etude-de-cas --flavor matcha`, `machine` | ≈ 1 min mesurée pour la machine |
| 7. Vérification en conditions réelles | `verification` | ≈ 4 min mesurées |
| 8. Cycle de vie, calendrier | `cycle`, `calendrier` | ≈ 1 min chacun, mesurée |
| 9. Scénarios rédigés par l'IA (monde, France) | `scenarios --geo … --all --model …` | ≈ 1 h 10 mesurée le 20/11 (scénarios et explications) |
| 10. Données du site | `observatoire` | < 1 min, mesurée |

Si une étape échoue, la commande s'arrête et le site garde sa version précédente. Si Google bloque la collecte
(erreur 429), elle reprend le lendemain sans perdre ce qui a déjà été collecté.

### Tâches planifiées (Windows)

`powershell -ExecutionPolicy Bypass -File scripts\windows\install_tasks.ps1` installe cinq tâches :

| Tâche | Quand | Ce qu'elle fait |
|---|---|---|
| Collecte quotidienne | 03:00 | toutes les sources, puis nettoyage |
| Presse | 07:00, 11:00, 15:00, 19:00, 23:00 | RSS et Google News |
| Contrôle de fraîcheur | 08:30 | bilan dans `logs\freshness_latest.log` |
| Actualisation mensuelle | 04:30 | `flavortrends actualiser` ; ne fait rien tant qu'un mois n'est pas complet |
| Rédaction IA | 10 min après l'ouverture de session, et 12:30 | textes IA reprenables |

Journaux : `logs\`, conservés 30 jours. Ajoutez `-Uninstall` pour supprimer les tâches.

### Image Docker (GHCR)

Chaque push sur `main` publie l'API sur `ghcr.io/hetic-hackathon-givaudan-2026-fischer/matcha-data`
(amd64 et arm64 ; workflow `.github/workflows/docker.yml`). L'image contient `src/`, `taxonomy/`, `config/`,
`migrations/` et `data/sample/`. Elle ne contient ni l'historique, ni le site, ni Ollama. Pour mettre à jour les
données servies : régénérer `data/sample`, puis commiter et pousser sur `main`.

## 10. Configuration

Le fichier `.env` (copie de `.env.example`, jamais commité) contient les réglages suivants. Les lignes marquées 🔒
sont des secrets.

| Variable | Rôle |
|---|---|
| `DATABASE_URL` 🔒 | adresse PostgreSQL (Supabase : « Session pooler », port 5432) |
| `PSEUDONYMIZATION_SALT` 🔒 | sel de pseudonymisation des auteurs : ne plus le changer une fois choisi |
| `CONTACT` | contact envoyé aux API publiques qui le demandent |
| `YOUTUBE_API_KEY` 🔒, `YOUTUBE_UNIT_BUDGET` | YouTube Data API et quota quotidien |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` 🔒, `BLUESKY_MAX_PAGES` | Bluesky |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` 🔒, `REDDIT_USERNAME`, `REDDIT_VIA_DEVVIT`, `REDDIT_RETENTION_DAYS` | Reddit |
| `PINTEREST_ACCESS_TOKEN` 🔒, `PINTEREST_REGIONS`, `PINTEREST_TREND_TYPES`, `PINTEREST_INTERESTS` | Pinterest |
| `COMTRADE_KEY` 🔒, `COMTRADE_KEY_SECONDARY` 🔒 | UN Comtrade |
| `USDA_API_KEY` 🔒 | USDA FoodData Central |
| `OFF_CATEGORIES`, `OFF_COUNTRIES`, `OFF_ONLY_FLAVOR_MATCHES` | périmètre Open Food Facts (vide = tout) |
| `LANGS`, `WIKIPEDIA_START`, `GOOGLE_TRENDS_ZONES`, `DISABLED_SOURCES` | langues, début de Wikipédia, zones Google Trends, sources désactivées |
| `RAW_RETENTION_DAYS`, `DB_SIZE_LIMIT_MB` | rétention de la couche brute, alerte de taille de la base |
| `LLM_MODEL` | modèle Ollama (`qwen2.5:7b`) |
| `OLLAMA_HOST` | adresse d'Ollama. Par défaut `http://127.0.0.1:11434` : sous Windows, `localhost` fait perdre environ 2 s |
| `LLM_KEEP_ALIVE`, `LLM_TIMEOUT`, `LLM_BUSY_WAIT` | maintien du modèle en mémoire (15 min), délai maximal d'un appel, attente si l'IA est occupée |

## 11. Tests

```bash
pytest          # environ 2 min ; plus de 200 tests, sans réseau (API simulées, IA simulée)
```

Ce que couvrent les tests, au-delà du code lui-même :

- **Aucune donnée du futur** : une prévision ou une étape ne change pas quand on ajoute des mois après l'origine.
- **Règles de publication** : une direction contraire à la prévision n'est jamais affichée, aucun niveau Google brut
  n'est publié, aucun `NaN` n'entre dans les JSON.
- **Contrôles de l'IA** : chiffres, arômes et causes inventés, recopie, renvois manquants, repli sans Ollama.

Pour le test de bout en bout sur PostgreSQL : créer une base `flavors_test`, renseigner `TEST_DATABASE_URL`, puis
lancer `pytest`.

## 12. Sécurité, RGPD et licences

- **Secrets** : uniquement dans `.env`, qui est ignoré par Git. Les clés ne sont jamais écrites dans les journaux ni
  dans la base.
- **Jamais publiés** : `capturee/` (données Discord personnelles), `data/history/` (Google Trends brut, Comtrade),
  `data/exports/`, `logs/`.
- **Avant tout `git add`**, vérifiez que `.gitignore` est bien celui du projet. Un `.gitignore` ancien laisserait
  passer ces dossiers.
- **RGPD** : auteurs pseudonymisés (HMAC-SHA256), posts Bluesky sans URL ni pseudo en couche propre, purge
  régulière de la couche brute (`flavortrends purge-raw --older-than-days 180 --families social`).
- **Licences** : voir le tableau de la section 4. Seuls nos indicateurs calculés sont publiés.

## 13. Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| Le site dit « assistant en direct indisponible » | API non lancée, ou Ollama arrêté | lancer `flavortrends serve` et Ollama, puis réessayer (le site revérifie tout seul) |
| L'assistant met plus d'une minute | autre modèle chargé ou RAM saturée | `ollama ps` pour voir les modèles chargés, `ollama stop <modèle>` ; fermer les applications gourmandes |
| Chaque appel à l'IA prend environ 2 s de trop | `OLLAMA_HOST` réglé sur `localhost` sous Windows (IPv6 tenté d'abord) | utiliser `http://127.0.0.1:11434` (valeur par défaut) |
| L'API renvoie 503 | résultats jamais calculés sur ce poste | lancer la commande citée dans `detail` (par exemple `flavortrends forecast`) |
| L'API renvoie 404 « pas de prévision » | volume de recherche trop faible dans ce pays | c'est normal : utiliser `geo=WORLD` ou un autre pays |
| L'API montre d'anciennes données | l'API garde les données chargées au démarrage | relancer `flavortrends serve` après une mise à jour |
| Collecte Google Trends bloquée (429) | trop de requêtes | rien à faire : `actualiser` reprend le lendemain (`--max-blocks`, `--interval`) |
| `Address already in use` au lancement | un autre processus occupe le port | `flavortrends serve --port 8010`, ou arrêter l'ancien processus |
| Le PC se met en veille pendant un long calcul | veille moderne de Windows | `scripts\windows\empecher_veille.ps1`, ou désactiver la veille sur secteur |

## 14. Glossaire

| Terme | Sens |
|---|---|
| Évolution | variation des recherches par rapport aux mêmes mois un an avant (0,25 = +25 %) |
| Direction « sûre » / « très sûre » | hausse ou baisse annoncée parce que la fourchette de Chronos est entièrement du même côté de zéro (avec 15 points de marge pour « très sûre ») |
| Fourchette à 80 % | intervalle qui contient la réalité 8 fois sur 10 (calibré, puis vérifié) |
| Durable / buzz | une hausse est durable si, 10 à 12 mois après l'alerte, l'arôme garde au moins la moitié de son gain |
| Indice 100 | moyenne de la série sur la période de référence : seule la forme est publiée, jamais le niveau Google |
| Test 2019-2025 | années jamais utilisées pour régler le système, testées une seule fois |
| Vérification en conditions réelles | prévisions faites depuis 2026, comparées à la réalité au fil des mois |
| Faits `[F1]` | éléments calculés que l'IA doit citer ; elle ne peut rien affirmer d'autre |
