# Fiche tendance : Piment (Chili pepper)

- **Identifiant** : `chili`
- **Famille aromatique** : epice
- **Types de produits** : Plats préparés et produits traiteur (40 %), Sauces et condiments (32 %), Snacks et produits apéritifs (15 %)
- **Zone et période** : monde entier (recherches en anglais), historique Google Trends sur 5 ans ; presse et réseaux sur les 30 derniers jours. Données au 2026-11-23.
- **Origine** : données réelles collectées par le pipeline FlavorTrends. Aucune citation n'est inventée.

## 1. Signaux quantitatifs

- Recherches Google (13 dernières semaines vs les 13 précédentes) : +22 %
- Recherches Google vs la même période l'an dernier : +0 %
- Irrégularité de la courbe (volatilité sur 26 semaines) : 0.15 (0 = régulière)
- Wikipédia, croissance sur 12 mois relative aux autres arômes : -0 points
- Produits Open Food Facts citant l'arôme : 2383 produits, 1242 marques, 90 pays (échantillon des produits récemment mis à jour, monde entier)
- Mentions sur 30 jours : 78 dans la presse, 1679 sur les réseaux (YouTube, Bluesky) ; 1 489 155 vues YouTube

## 2. Résultat statistique (modèle V2)

- **Statut** : En hausse saisonnière (niveau proche de l'an dernier)
- **Probabilité que la hausse soit durable** : non calculée (arôme pas en hausse)
- Fiabilité du modèle : accuracy 78%, F1 0.85, ROC AUC 0.81 sur 172 cas réels, validation leave-one-flavor-out (chaque arôme est prédit par un modèle qui ne l'a jamais vu).

## 3. Preuves : articles et vidéos réels (30 derniers jours)

- [youtube] 2026-11-23 : « BBQ mutton boti #shorts#trends#food##cooking#everyone »
- [youtube] 2026-11-23 : « fish with garlic-chili sambal. simple steps. unforgettable flavor. by you. »
- [youtube] 2026-11-23 : « GIANT CHILI-COATED PORK BELLY SLAB THICK, JUICY & FULL OF FLAVOR #asmr #mukbang #pork #porkbelly »
- [google_news] 2026-11-23 : « Attention, ce plat de légumes « Comme j’aime » présente une « teneur en piment non conforme » »
- [youtube] 2026-11-23 : « 🌿 Unlock Secret Flavors With These Indian Spices »
- [google_news] 2026-11-23 : « «Le plat peut être très relevé» : rappel d’un repas Comme J’aime à la «teneur en piment non conforme» »

## 4. Points de vigilance (calculés à partir des données)

- Les vues Wikipédia baissent globalement (≈ -24 % en un an) : seule la croissance relative est interprétable.

## 5. Question de simulation

Simuler, sur 12 mois, la réaction de quatre profils de consommateurs (jeune adulte curieux de nouveautés, parent qui fait les courses de la semaine, consommateur attentif à la santé et au « clean label », acheteur de la grande distribution) au lancement de produits à l'arôme **Piment** dans le rayon « Plats préparés et produits traiteur ». En s'appuyant sur les signaux et les points de vigilance ci-dessus, l'arôme dépasse-t-il l'effet de curiosité des premières semaines ? Quels arguments favorisent ou freinent le réachat ?
