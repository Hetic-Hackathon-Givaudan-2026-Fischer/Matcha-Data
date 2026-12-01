# FlavorTrends · l'observatoire des tendances d'arômes

Projet détecteur de tendances HETIC × Givaudan.

FlavorTrends suit 102 arômes dans 16 zones (15 pays et le monde), mois par mois depuis 2004. Pour chacun, il répond à
quatre questions :

- **Où vont les recherches** dans 3, 6 et 12 mois ?
- **Que faire ce mois-ci** : agir, surveiller, être prudent, ou rien ?
- **Quand lancer** (saison) et **à quelle étape** de son cycle de vie l'arôme se trouve-t-il ?
- **À quel point peut-on s'y fier ?** Chaque chiffre publié est accompagné de sa fiabilité mesurée.

Tout est gratuit et open source. L'IA (Ollama) tourne en local, sur l'ordinateur.

| Pour… | Voir |
|---|---|
| **La documentation détaillée** (architecture, méthodes, exploitation, dépannage) | [`docs/DOCUMENTATION.md`](docs/DOCUMENTATION.md) |
| **Le guide d'intégration de l'API** (pour l'équipe tech : routes, erreurs, recettes) | [`docs/API.md`](docs/API.md) |
| Le site public | [`observatoire/`](observatoire/) |
| Le contrat de l'API (20 routes) | [`api/openapi.json`](api/openapi.json), ou `/docs` une fois l'API lancée |
| L'étude de cas matcha | [`etudes/matcha.md`](etudes/matcha.md) |
| La qualité des données | [`data/history/FICHE_QUALITE.md`](data/history/FICHE_QUALITE.md) |
| Les résultats détaillés | [`LIVRABLE.md`](LIVRABLE.md) |

## Fiabilité mesurée

Règle commune : méthodes et seuils choisis sur **2012-2018**, puis testés **une seule fois** sur **2019-2025** (des
années jamais vues pendant la mise au point). Depuis 2026, les prévisions sont aussi **vérifiées en conditions
réelles**, au fur et à mesure que la réalité est connue.

| Ce qui est affirmé | Test 2019-2025 | Vérifié sur 2026 |
|---|---|---|
| Direction annoncée à 3 mois (« sûre » ou « très sûre ») | juste **95,2 %** (3 873 annonces) | juste **96,8 %** (565 annonces) |
| … dont « très sûre » | juste 98,5 % | juste 98,8 % |
| Direction annoncée à 6 mois (« sûre ») | juste **87,3 %** (1 983 annonces) | juste **89,7 %** (116 annonces ; vraie valeur entre 83 et 94 %) |
| Erreur à 3 mois face à « comme l'an dernier » (en points d'évolution) | −43,9 % | −36,5 % |
| Fourchette à 80 % (3 mois) | contient la réalité 82,2 % du temps | 79,7 % du temps |
| « Agir maintenant » : hausse jugée durable | durable 87 à 90 % du temps (75,5 % au hasard) | vérifiable 10 à 12 mois après l'alerte |
| « Prudence » : hausse jugée passagère | passagère 63 à 66 % du temps | idem |
| Calendrier : mois de pic d'un arôme très saisonnier | retrouvé à un mois près 84 % des années (25 % au hasard) | |

Ce que le système **ne dit pas**, parce que ce n'est pas assez fiable :

- Il ne tranche une direction que dans environ 1 cas sur 4 à 3 mois. Ailleurs, il affiche « non tranchée ».
- À 12 mois, il n'annonce jamais de direction : sur le passé, aucun réglage ne dépassait 62 %.
- Au-delà de 12 mois, il ne publie aucun chiffre.
- Le cycle de vie décrit sans prédire. Il mesure en revanche le risque : chute de plus de 20 % l'année suivante dans
  14 % des cas en décollage, contre 4 % en maturité.

Testé puis écarté :

- Une hausse sûre à 3 mois ne dit presque rien de la situation un an après.
- Les hausses durables ne sont presque pas suivies de plus de produits lancés dans Open Food Facts.
- « Le Japon annonce l'Europe » : sur 2019-2025, la France suit un décollage japonais dans 6 % des cas, autant qu'au
  hasard.

## Le produit

### L'observatoire (site statique)

Il ne demande ni serveur ni clé, et se publie tel quel (GitHub Pages, Netlify…). Il comprend :

- **Machine à remonter le temps** : on choisit une date de 2019 à 2025, on voit ce que le système annonçait avec les
  seules données de l'époque, puis on révèle la réalité, pays par pays. Les « grandes vagues » proposées sont choisies
  sur la réalité, ratés compris.
- **Demandez à FlavorTrends** : on pose une question en français. L'IA locale répond en citant des faits numérotés,
  tirés des résultats du projet.
- **Fiabilité mesurée** : test 2019-2025 et vérification en conditions réelles.
- **Que faire ce mois-ci** : chaque arôme dans un seul niveau d'action, avec un filtre par marché (boissons, laitier,
  sucré, salé, nutrition) et par région.
- **Explorateur** : courbe sur 36 mois réels et 12 mois prévus, fourchette à 80 %, scénarios à 12 mois et comparaison
  entre pays.
- **Cycle de vie** : décollage, croissance, maturité, reprise ou déclin, pays par pays depuis 2008.
- **Calendrier** : le mois de pic de chaque arôme dans chaque pays, tendance de fond retirée.
- **Étude de cas matcha** et **radar de diffusion**.

### L'API (FastAPI)

Elle expose les mêmes résultats, chacun avec sa fiabilité mesurée. Le guide d'intégration
([`docs/API.md`](docs/API.md)) détaille chaque route, les valeurs acceptées et toutes les erreurs, avec les réponses
réelles et la conduite à tenir côté application :

| Route | Ce qu'elle donne |
|---|---|
| `GET /api/v2/flavors` | les 102 arômes, chacun avec son `id` entier (à utiliser dans les autres routes) |
| `GET /api/v2/priorities?geo=FR&segment=boissons` | les niveaux d'action d'un pays |
| `GET /api/v2/regions/{region}/priorities` | une région d'un coup (Europe, Amériques, Asie-Pacifique) |
| `GET /api/v2/flavors/{flavor_id}/forecast?geo=FR` | la fiche prévision d'un arôme |
| `GET /api/v2/flavors/{flavor_id}/scenarios?geo=FR` | trois scénarios à 12 mois |
| `GET /api/v2/reliability` | toute la fiabilité mesurée, vérification 2026 comprise |
| `POST /api/v2/ask` | l'assistant : une question en français, une réponse appuyée sur des faits |

Contrat **v2** (ID entiers, clés anglaises, erreurs `{detail, code}`) : la v1 est retirée, voir `docs/API.md` §6.

### L'IA locale (Ollama, modèle open source)

L'IA **ne fait aucune prévision** : les chiffres viennent des modèles de prévision (lissage exponentiel, Theta,
Chronos-Bolt, « comme l'an dernier »). L'IA rédige seulement les textes : scénarios, explications et réponses de
l'assistant. Chaque texte est contrôlé, et il est refusé s'il contient :

- un chiffre ou un arôme absent des faits ;
- une cause inventée ;
- une hausse ou une baisse qu'aucune prévision sûre n'annonce.

Après trois refus (deux pour l'assistant, qui doit répondre vite), un texte calculé sans IA le remplace. Textes acceptés : 98 % des scénarios monde, 97 % des scénarios
France, et les 102 explications sur 102.

## Essayer en 5 minutes (sans base ni clé)

Les résultats publiés dans `data/sample/` et `observatoire/data/` suffisent.

```bash
python -m venv .venv
.venv\Scripts\activate                 # macOS / Linux : source .venv/bin/activate
pip install -e ".[spike]"
flavortrends serve                     # API : http://127.0.0.1:8000/docs
python -m http.server 8001 --directory observatoire    # site : http://127.0.0.1:8001
```

Pour l'**assistant en direct** :

1. Installez [Ollama](https://ollama.com).
2. Lancez `ollama pull qwen2.5:7b`.
3. Mettez `LLM_MODEL=qwen2.5:7b` dans `.env`.
4. Relancez `flavortrends serve`.

La réponse calculée s'affiche tout de suite, puis la version rédigée par l'IA en 10 à 25 secondes sur processeur (médiane mesurée : 14 s). Sans Ollama, le site affiche des réponses d'exemple,
déjà rédigées par l'IA et soumises aux mêmes contrôles.

Lien direct vers une fiche : `http://127.0.0.1:8001/#FR/matcha`.

## Mettre à jour chaque mois

Une seule commande, de la collecte au site :

```bash
pip install -e ".[spike,foundation]"   # une fois : Chronos, lissage exponentiel, Theta
flavortrends actualiser --llm qwen2.5:7b
```

Dans l'ordre, elle :

1. collecte le nouveau mois Google Trends, puis le contrôle ;
2. recalcule les verdicts durable / buzz, les prévisions, la diffusion et les niveaux d'action ;
3. recalcule l'étude de cas, la machine à remonter le temps, la **vérification en conditions réelles**, le cycle de vie
   et le calendrier ;
4. fait rédiger les scénarios par l'IA locale ;
5. régénère le site.

Si une étape échoue, la commande s'arrête et le site garde sa version précédente.

| Commande | Rôle |
|---|---|
| `flavortrends forecast` | prévisions à 3, 6 et 12 mois (rejeu du passé et prévisions actuelles) |
| `flavortrends v4` | durable ou buzz, à l'alerte, à +3 et à +6 mois |
| `flavortrends niveaux` | niveaux d'action et leurs preuves |
| `flavortrends machine` | machine à remonter le temps (test 2019-2025 rejoué) |
| `flavortrends verification` | prévisions faites depuis 2026, comparées à la réalité |
| `flavortrends cycle` | cycle de vie, pays par pays |
| `flavortrends calendrier` | calendrier des arômes et sa fiabilité |
| `flavortrends scenarios --geo FR --all --model qwen2.5:7b` | trois scénarios à 12 mois par arôme |
| `flavortrends redaction-ia` | tous les textes IA, reprenable après un arrêt du PC |
| `flavortrends assistant "Le matcha en France ?"` | l'assistant en ligne de commande (`--sans-ia` : réponse calculée) |
| `flavortrends observatoire` | données du site (`observatoire/data/`) |

Sous Windows, `scripts\windows\install_tasks.ps1` planifie tout cela automatiquement (voir plus bas).

## Image Docker publiée (GHCR)

Chaque push sur `main` publie l'API Data sur GHCR (workflow `.github/workflows/docker.yml`), pour amd64 et arm64 :

| Tag | Quand |
| --- | --- |
| `ghcr.io/hetic-hackathon-givaudan-2026-fischer/matcha-data:latest` | Dernier commit de `main` |
| `…:sha-<commit>` | Chaque commit de `main` (pour revenir en arrière) |
| `…:2.0.0` | Tag git `v2.0.0` (contrat v2 ; version figée par hackathon-app) |

hackathon-app la tire dans son `compose.yml` (service `data`) : `docker compose up` côté app lance aussi cette API, sans cloner ce dépôt.
Les données servies sont celles de `data/sample` au moment du build : pour mettre à jour l'app, commitez `data/sample` sur `main`.
Dans l'image, Ollama n'est pas installé : l'assistant (`POST /api/v2/ask`) y donne sa réponse calculée (hackathon-app fournit un service `ollama`).

## Méthode

- **Décider sur le passé, tester une fois.** Choix des méthodes, poids, fourchettes et seuils sur 2012-2018 ; un seul
  test sur 2019-2025 ; un résultat de test ne sert jamais à changer une règle. Depuis 2026 : vérification en
  conditions réelles.
- **Prévision** : combinaison pondérée de quatre méthodes. Chaque évolution compare les mois prévus aux mêmes mois un
  an avant, pour retirer la saison. La confiance (« sûre », « très sûre ») vient de la fourchette du modèle Chronos.
- **Niveaux d'action** : construits avec les seuls signaux validés. « Agir » signifie qu'une hausse est en cours et
  jugée durable : 10 à 12 mois après l'alerte, l'arôme garde au moins la moitié de son gain.
- **Google Trends** : seule la forme des courbes est utilisée (croissances, rapports, indices 100). Les valeurs brutes
  ne sont jamais publiées, conformément aux conditions de Google.

## Données et licences

| Source | Mesure | Publication |
|---|---|---|
| Google Trends | intérêt de recherche, 16 zones, mensuel depuis 2004 | valeurs brutes non publiées, seulement nos indicateurs |
| Wikipédia (Pageviews) | vues des articles, 17 langues | CC0 |
| Open Food Facts | nouveaux produits dont le nom cite l'arôme (4,9 M produits) | ODbL, en citant Open Food Facts |
| USDA FoodData Central | idem, États-Unis | domaine public |
| UN Comtrade | importations et exportations mensuelles | redistribution brute interdite : non publié |
| YouTube, Bluesky, presse, Reddit | comptages seulement | aucun texte publié |

Contrôle principal : deux collectes Google indépendantes (hebdomadaire et mensuelle) donnent les mêmes courbes, avec
une corrélation médiane de **0,98**. Les anomalies sont détectées automatiquement. Détails :
[`FICHE_QUALITE.md`](data/history/FICHE_QUALITE.md).

## Organisation du dépôt

| Dossier | Contenu |
|---|---|
| `src/flavortrends/` | le code : collecte, nettoyage, modèles, prévisions, IA, API (`api.py`), commande `flavortrends` (`cli.py`) |
| `observatoire/` | le site statique et ses données (`data/`, régénérées par `flavortrends observatoire`) |
| `data/sample/` | les résultats publiables : prévisions, métriques, verdicts, scénarios et explications IA |
| `data/history/` | l'historique brut (non publié, sauf la fiche qualité) |
| `api/openapi.json` | le contrat de l'API |
| `taxonomy/` | les 102 arômes et leurs synonymes |
| `migrations/` | le schéma de la base PostgreSQL |
| `scripts/windows/` | les tâches planifiées |
| `reddit_devvit/` | l'application Reddit (comptages de mentions) |
| `tests/` | les tests (`pytest`) |

## Collecte et base de données (phase 1)

La phase 1 collecte les signaux quotidiens, les conserve bruts, puis les nettoie :

```
Sources publiques ──► Collecte ──► Brut (raw) ──► Nettoyage (core) ──► Modèles validés ──► API + site public
```

| Étape | Ce qui se passe | Où |
|---|---|---|
| **Sources** | Wikipédia, Open Food Facts, Google Trends (automatique), YouTube, Bluesky, Google News, flux RSS, GDELT, Pinterest (veille manuelle) | `src/flavortrends/collectors/` |
| **Collecte** | Un collecteur par source : respect des quotas, reprises automatiques en cas d'erreur, collecte incrémentale, journal de chaque exécution | `src/flavortrends/collectors/` |
| **Stockage brut** | La réponse de l'API est gardée telle quelle (JSONB). Chaque version distincte est conservée une seule fois : relancer une collecte n'insère que ce qui a changé | `raw.raw_document`, `raw.collection_run` |
| **Nettoyage** | HTML retiré, Unicode normalisé, dates en UTC, langue (déclarée ou détectée), auteurs pseudonymisés, contenus sponsorisés repérés, doublons exacts et quasi-doublons marqués, documents inutilisables écartés avec leur raison | `src/flavortrends/cleaning/` → `core.document`, `core.product`, `core.search_interest` |

### Installation complète

Prérequis : Python 3.11 ou plus, et une base PostgreSQL. **L'équipe utilise Supabase** (base en ligne partagée) :
mettez son adresse « Session pooler » (port 5432, pas 6543) dans `DATABASE_URL`.

```bash
# 1. Base de données
#    Supabase : créer le projet et copier l'adresse « Session pooler » dans DATABASE_URL
#    ou en local : un PostgreSQL 16 installé sur le PC

# 2. Environnement Python
python -m venv .venv
.venv\Scripts\activate            # Windows   (macOS / Linux : source .venv/bin/activate)
pip install -e ".[dev,spike,foundation]"

# 3. Configuration
copy .env.example .env            # macOS / Linux : cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
#   -> collez le résultat dans PSEUDONYMIZATION_SALT du fichier .env
#   -> optionnel : YOUTUBE_API_KEY, BLUESKY_HANDLE, BLUESKY_APP_PASSWORD, LLM_MODEL=qwen2.5:7b

# 4. Création des tables et chargement des 102 arômes
flavortrends init-db
```

Sans Docker : installez PostgreSQL 16, créez une base `flavors`, puis mettez son adresse dans `DATABASE_URL`.

### Utilisation

```bash
flavortrends collect wikipedia            # 1er passage : historique depuis 2016 (quelques minutes)
flavortrends import-off-dump              # UNE SEULE FOIS : export complet Open Food Facts (≈4 M produits, 30-60 min)
flavortrends collect off                  # chaque jour : produits modifiés dans le monde (fichiers delta officiels)
flavortrends collect rss
flavortrends collect google_news
flavortrends collect gdelt                # lent exprès : 8 s entre deux requêtes
flavortrends collect youtube              # si YOUTUBE_API_KEY est renseignée
flavortrends collect bluesky              # si le compte Bluesky est renseigné
flavortrends import-trends                # lit data/manual/google_trends/*.csv
flavortrends import-pinterest             # lit data/manual/pinterest/*.csv (veille hebdomadaire)
flavortrends candidats                    # mots-clés en tendance absents de notre liste d'arômes
flavortrends export-orange                # fichiers CSV pour Orange Data Mining (data/exports/)
flavortrends collect google_trends        # Google Trends automatique (pytrends), une fois par semaine
flavortrends history status               # historique Google Trends (16 zones), Wikipédia, Open Food Facts, USDA, Comtrade

flavortrends clean                        # nettoie tout ce qui n'a pas encore été traité
flavortrends status                       # état par source
```

Options utiles : `--flavors yuzu,matcha` pour cibler quelques arômes, `--langs fr`, `--days 3`, `-v` pour un journal
détaillé.

**Commande quotidienne** (toutes les sources, puis nettoyage) : `flavortrends run`.

### Planification automatique (Windows)

Une fois le fichier `.env` rempli :

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install_tasks.ps1
```

Cela crée cinq tâches dans le Planificateur de tâches (dossier « FlavorTrends ») :

| Tâche | Heures | Ce qu'elle fait |
|---|---|---|
| Collecte quotidienne | 03:00 | Toutes les sources, puis nettoyage |
| Presse toutes les 4 h | 07:00, 11:00, 15:00, 19:00, 23:00 | Flux RSS et Google News, puis nettoyage (les flux ne gardent que leurs 10 à 30 derniers articles) |
| Contrôle de fraîcheur | 08:30 | Écrit le bilan dans `logs\freshness_latest.log` |
| Actualisation mensuelle | 04:30 | `flavortrends actualiser` ; ne fait rien tant qu'un nouveau mois n'est pas complet |
| Rédaction IA | 10 min après l'ouverture de session, et 12:30 | Textes IA ; reprend là où le PC s'était arrêté, et ne fait plus rien une fois tout rédigé |

Quelques règles de fonctionnement :

- Si le PC est éteint à l'heure prévue, la tâche se lance dès qu'il redémarre.
- Les tâches tournent quand vous êtes connecté à votre session Windows.
- Deux exécutions de la même tâche ne tournent jamais en même temps : la seconde est ignorée.
- Les journaux sont dans `logs\` (30 jours conservés).
- Pour supprimer les tâches, ajoutez `-Uninstall` à la commande ci-dessus.

Sur macOS ou Linux, planifiez `flavortrends run` et `flavortrends actualiser` avec cron.

### Contrôle de fraîcheur

```bash
flavortrends freshness          # tableau lisible ; code de sortie 1 s'il y a une alerte
flavortrends freshness --json   # même chose en JSON
```

Délais tolérés : 6 h pour RSS et Google News, 30 h pour les sources quotidiennes, 8 jours pour Google Trends.

### Quotas et espace disque

- **YouTube** : le budget par défaut (`YOUTUBE_UNIT_BUDGET=9000`) permet 89 recherches par jour. Avec 102 arômes × 2
  langues, une rotation s'active : chaque arôme est couvert une fois tous les 3 jours.
- **Supabase** : l'offre gratuite est limitée à 500 Mo. `OFF_ONLY_FLAVOR_MATCHES`, `WIKIPEDIA_START`,
  `RAW_RETENTION_DAYS`, `BLUESKY_MAX_PAGES` et `DB_SIZE_LIMIT_MB` (dans `.env`) permettent de tenir dans cette limite.
  `flavortrends freshness` prévient à 80 % et à 95 %.

### Tables produites

| Table | Une ligne = | Champs clés |
|---|---|---|
| `core.document` | une vidéo, un post ou un article | `published_at` (UTC), `lang`, `text_clean`, `engagement`, `flavor_hint`, `dup_of` (NULL = document de référence), `is_sponsored`, `author_hash` |
| `core.product` | un produit Open Food Facts | `name`, `brands`, `ingredients_text`, `ingredients_tags`, `categories`, `added_at` |
| `core.search_interest` | un point de série (terme × zone × jour) | `source_id`, `term`, `geo`, `day`, `value`, `flavor_id`, `batch_id` |
| `core.flavor`, `core.flavor_alias` | un arôme et ses synonymes FR/EN | chargés depuis `taxonomy/flavors.csv` |

Pour compter les mentions, ne gardez que `dup_of IS NULL` et pondérez `is_sponsored` à la baisse.

Pour modifier la liste des arômes, éditez `taxonomy/flavors.csv`, puis lancez `flavortrends load-taxonomy`. Un arôme
retiré du fichier passe en statut `retired` sans être supprimé.

## Tests

```bash
pytest                       # tests unitaires, collecteurs (API simulées), modèles, IA (réponses simulées)
```

Pour inclure le test de bout en bout sur PostgreSQL, créez une base `flavors_test`, renseignez `TEST_DATABASE_URL`
avec son adresse, puis lancez `pytest`.

## RGPD et bonnes pratiques

- Les auteurs sont pseudonymisés en couche propre (HMAC-SHA256 avec `PSEUDONYMIZATION_SALT`). Ne changez plus ce
  secret une fois choisi.
- Les posts Bluesky n'ont ni URL ni pseudo en couche propre.
- La couche brute contient des données personnelles (posts sociaux). Purgez-la régulièrement :
  `flavortrends purge-raw --older-than-days 180 --families social`
- Les clés d'API ne sont jamais écrites dans le journal ni dans la base.
- `.env` est ignoré par Git : ne le commitez jamais.
