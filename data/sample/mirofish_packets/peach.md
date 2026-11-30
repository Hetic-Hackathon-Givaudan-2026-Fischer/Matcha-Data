# Fiche tendance : Pêche (Peach)

- **Identifiant** : `peach`
- **Famille aromatique** : fruits_noyau
- **Types de produits** : Boissons (59 %), Produits laitiers (14 %)
- **Zone et période** : monde entier (recherches en anglais), historique Google Trends sur 5 ans ; presse et réseaux sur les 30 derniers jours. Données au 2026-11-23.
- **Origine** : données réelles collectées par le pipeline FlavorTrends. Aucune citation n'est inventée.

## 1. Signaux quantitatifs

- Recherches Google (13 dernières semaines vs les 13 précédentes) : -19 %
- Recherches Google vs la même période l'an dernier : -0 %
- Irrégularité de la courbe (volatilité sur 26 semaines) : 0.16 (0 = régulière)
- Wikipédia, croissance sur 12 mois relative aux autres arômes : +3 points
- Produits Open Food Facts citant l'arôme : 668 produits, 357 marques, 63 pays (échantillon des produits récemment mis à jour, monde entier)
- Mentions sur 30 jours : 38 dans la presse, 1293 sur les réseaux (YouTube, Bluesky) ; 332 892 vues YouTube

## 2. Résultat statistique (modèle V2)

- **Statut** : Stable
- **Probabilité que la hausse soit durable** : non calculée (arôme pas en hausse)
- Fiabilité du modèle : accuracy 78%, F1 0.85, ROC AUC 0.81 sur 172 cas réels, validation leave-one-flavor-out (chaque arôme est prédit par un modèle qui ne l'a jamais vu).

## 3. Preuves : articles et vidéos réels (30 derniers jours)

- [youtube] 2026-11-23 : « Burnt cheesecake with Lager? How dies it taste? #ticsandthoughts #weird #tourettesyndrome »
- [google_news] 2026-11-23 : « In 1989, a Nantucket boat-store owner blended peach juice he tasted in Spain; 8 years later, Ocean Spray paid $70 million for a stake in Nantucket Nectars »
- [youtube] 2026-11-22 : « Mocktail Pop’s saveur Grenade🌹😋 Produit offert, Merci @… »
- [youtube] 2026-11-22 : « Mocktail Pop’s saveur Grenade 😋 Produit offert, Merci @… »
- [youtube] 2026-11-22 : « Which Tea Mood Are You Today? | Trishnna Tea »
- [google_news] 2026-11-21 : « Holiday Dessert Boxes: The Peach Cobbler Factory Expands Its Holiday Catering Range »

## 4. Points de vigilance (calculés à partir des données)

- Les vues Wikipédia baissent globalement (≈ -24 % en un an) : seule la croissance relative est interprétable.

## 5. Question de simulation

Simuler, sur 12 mois, la réaction de quatre profils de consommateurs (jeune adulte curieux de nouveautés, parent qui fait les courses de la semaine, consommateur attentif à la santé et au « clean label », acheteur de la grande distribution) au lancement de produits à l'arôme **Pêche** dans le rayon « Boissons ». En s'appuyant sur les signaux et les points de vigilance ci-dessus, l'arôme dépasse-t-il l'effet de curiosité des premières semaines ? Quels arguments favorisent ou freinent le réachat ?
