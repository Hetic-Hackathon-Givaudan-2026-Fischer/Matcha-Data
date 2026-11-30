# Fiche qualité des données historiques

Générée automatiquement le 2026-11-17 par `flavortrends history report` : tous les chiffres ci-dessous sont recalculés à partir des fichiers de `data/history/`.

## 1. Sources et couverture

| Source | Ce qui est mesuré | Couverture | Période | Licence / publication |
|---|---|---|---|---|
| Google Trends (pytrends, non officiel) | intérêt de recherche 0-100, relatif à chaque requête de 5 arômes | 16 zones, 102 arômes | hebdo 2021-11 → 2026-11 ; mensuel 2004-01 → 2026-10 | conditions Google : valeurs brutes NON publiées, seulement nos indicateurs |
| Wikipédia (API Pageviews) | vues hebdomadaires des articles (robots exclus, pics isolés plafonnés) | 17 langues, 102 arômes, 1433 articles | 2015-07 → 2026-11 | CC0, publiable |
| Open Food Facts (export complet) | nouveaux produits dont le NOM cite l'arôme, part pour 1 000 | 4 916 182 produits, 15 pays + monde | 2012 → aujourd'hui (fiable dès 2014) | ODbL : publiable en citant Open Food Facts |
| USDA FoodData Central (Branded Foods) | idem, États-Unis, 1re apparition de chaque code-barres | 462 719 produits | fiable 2020 → 2023 seulement | domaine public |
| UN Comtrade | importations / exportations mensuelles (kg, USD) | 15 pays, 46 arômes avec code douanier | 2010-01 → 2026-09 | redistribution brute interdite : non publié |

Couverture Google Trends 5 ans (arômes exploitables = niveau moyen ≥ 5/100 sur la dernière année) :

| Zone | AU | BR | CA | CH | DE | ES | FR | GB | IN | IT | JP | KR | MX | TH | US | WORLD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Exploitables | 77 | 62 | 77 | 73 | 76 | 72 | 68 | 76 | 66 | 67 | 62 | 66 | 64 | 62 | 73 | 84 |

## 2. Contrôles automatiques

- **Google Trends, deux requêtes pour la même série** (hebdo 5 ans vs mensuel depuis 2004, sur 1318 couples pays x arôme) : corrélation médiane **0.98** ; 98 % des couples ≥ 0,7 ; 0 % < 0,3 (séries peu recherchées, bruit d'arrondi de Google).
- **Google Trends vs Wikipédia** (deux sources indépendantes, croissances sur 12 mois, 959 couples) : corrélation médiane **0.20** ; 68 % des couples vont dans le même sens. Accord faible à modéré : les deux mesurent l'attention, mais pas la même (recherche d'achat vs curiosité).
- **Pics artificiels Wikipédia** : 1 % des vues retirées (jours > 5 x la médiane des 29 jours autour).
- **Imports massifs Open Food Facts** (mois > 3 x la médiane des 12 mois précédents, exclus) : ALL 9 mois, FR 9 mois, US 31 mois, DE 9 mois.
- **Requêtes suspectes** (série depuis 2004 ≠ série 5 ans pour les mêmes arômes, r médian < 0,5) : aucune. Le 17/11/2026, 14 requêtes « monde » avaient reçu des données australiennes : détectées par ce contrôle, supprimées et recollectées.

Couples les moins cohérents (à surveiller) : CH/sea_buckthorn (0.32), IN/maple (0.38), ES/coriander (0.39), KR/hazelnut (0.41), KR/salted_caramel (0.43).

## 3. Table unique `panel_monthly.parquet`

447 730 lignes (pays x arôme x mois), 16 zones, 102 arômes. Colonnes : `search_monthly` (Google Trends mensuel), `search_weekly_avg` (moyenne mensuelle de l'hebdo), `wiki_share` (part des vues, pour 1 000, langue du pays), `launch_share` (part des nouveaux produits Open Food Facts, 12 mois glissants, pour 1 000), `imports_kg` (Comtrade). Non publiée (contient Google Trends et Comtrade).

Remplissage des colonnes (part des lignes non vides) : `search_monthly` 100 %, `search_weekly_avg` 22 %, `wiki_share` 42 %, `launch_share` 45 %, `imports_kg` 28 %.

## 4. Biais et limites connus

| Limite | Effet | Ce qu'on fait |
|---|---|---|
| Google Trends compare 5 arômes par requête (0-100 relatif) | niveaux non comparables entre groupes | on n'utilise que la FORME (croissances, ratios), groupes d'arômes de popularité voisine |
| Google Trends arrondit à l'entier | arômes peu recherchés = beaucoup de 0 et de 1 | seuil « exploitable » ≥ 5/100 |
| pytrends n'est pas officiel | Google bloque parfois (429) | reprise automatique, une requête toutes les 12 s |
| Wikipédia : une langue n'est pas un pays (l'espagnol couvre l'Espagne et le Mexique) | signal approximatif par pays | Wikipédia sert de 2e source d'attention, pas de mesure par pays |
| Wikipédia baisse partout (résumés IA des moteurs) | fausses baisses | part de chaque arôme dans nos 102 arômes |
| Liens Wikidata approximatifs (pomme verte = pomme, sésame noir = sésame…) | signal plus large que l'arôme | documenté ; sujets Google corrigés à la main dans `taxonomy/entity_overrides.csv` |
| Open Food Facts : date d'ajout dans la base, pas date de lancement ; contributions inégales selon les pays | à-coups | imports massifs exclus, part sur 12 mois glissants |
| USDA : chaque produit republié à chaque mise à jour ; presque plus d'ajouts après 2023 | doublons, série courte | 1re apparition du code-barres ; utilisé seulement 2020-2023 |
| Comtrade : codes douaniers partagés (citron + citron vert, tout le thé vert pour le matcha) | signal mélangé | documenté dans `trade.py` |
| Pas d'historique des réseaux sociaux (TikTok, Instagram) | le moteur de nombreux buzz manque | Reddit testé (archive Arctic Shift) : recherches trop lentes (délai dépassé dès 2024), abandonné |

