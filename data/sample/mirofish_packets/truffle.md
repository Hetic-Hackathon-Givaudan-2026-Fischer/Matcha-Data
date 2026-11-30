# Fiche tendance : Truffe (Truffle)

- **Identifiant** : `truffle`
- **Famille aromatique** : umami
- **Types de produits** : Chocolats et produits chocolatés (49 %), Snacks et produits apéritifs (19 %), Sauces et condiments (11 %)
- **Zone et période** : monde entier (recherches en anglais), historique Google Trends sur 5 ans ; presse et réseaux sur les 30 derniers jours. Données au 2026-11-23.
- **Origine** : données réelles collectées par le pipeline FlavorTrends. Aucune citation n'est inventée.

## 1. Signaux quantitatifs

- Recherches Google (13 dernières semaines vs les 13 précédentes) : n.d.
- Recherches Google vs la même période l'an dernier : n.d.
- Irrégularité de la courbe (volatilité sur 26 semaines) : n.d. (0 = régulière)
- Wikipédia, croissance sur 12 mois relative aux autres arômes : -16 points
- Produits Open Food Facts citant l'arôme : 214 produits, 124 marques, 35 pays (échantillon des produits récemment mis à jour, monde entier)
- Mentions sur 30 jours : 46 dans la presse, 460 sur les réseaux (YouTube, Bluesky) ; 408 200 vues YouTube

## 2. Résultat statistique (modèle V2)

- **Statut** : Volume de recherche trop faible pour conclure
- **Probabilité que la hausse soit durable** : non calculée (arôme pas en hausse)
- Fiabilité du modèle : accuracy 78%, F1 0.85, ROC AUC 0.81 sur 172 cas réels, validation leave-one-flavor-out (chaque arôme est prédit par un modèle qui ne l'a jamais vu).

## 3. Preuves : articles et vidéos réels (30 derniers jours)

- [google_news] 2026-11-23 : « Dorset’s ‘Truffle Huntress’ finds 20kg of wild truffles a year with her dogs »
- [google_news] 2026-11-23 : « La "plus belle truffe du Périgord" ramassée cette année part à L'Élysée »
- [google_news] 2026-11-23 : « London restaurant news: An Arsenal sandwich, midnight hot chocolate and truffle fries »
- [google_news] 2026-11-23 : « Shilla Hotel Unveils 600,000-Won Truffle Cake for Holidays »
- [google_news] 2026-11-23 : « [Today's New Products] The Shilla Seoul Launches Four Holiday Cakes, Including a Truffle Cake Limited to Three a Day »
- [google_news] 2026-11-22 : « Menu tout truffe à la Ferme Chapouton de Grignan »

## 4. Points de vigilance (calculés à partir des données)

- Volume de recherche Google Trends trop faible pour mesurer une tendance fiable.
- Les vues Wikipédia baissent globalement (≈ -24 % en un an) : seule la croissance relative est interprétable.

## 5. Question de simulation

Simuler, sur 12 mois, la réaction de quatre profils de consommateurs (jeune adulte curieux de nouveautés, parent qui fait les courses de la semaine, consommateur attentif à la santé et au « clean label », acheteur de la grande distribution) au lancement de produits à l'arôme **Truffe** dans le rayon « Chocolats et produits chocolatés ». En s'appuyant sur les signaux et les points de vigilance ci-dessus, l'arôme dépasse-t-il l'effet de curiosité des premières semaines ? Quels arguments favorisent ou freinent le réachat ?
