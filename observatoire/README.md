# Observatoire FlavorTrends (site public)

Site statique (HTML, CSS et JavaScript, sans bibliothèque) pour 102 arômes dans 16 zones. Sections, dans l'ordre de
la page :

- **Machine à remonter le temps** : chaque date du test 2019-2025 rejouée avec les seules données de l'époque, puis
  la réalité révélée, pays par pays.
- **Demandez à FlavorTrends** : questions en français, réponses de l'IA locale appuyées sur des faits numérotés.
- **Fiabilité mesurée** : test 2019-2025 et vérification en conditions réelles depuis 2026.
- **Que faire ce mois-ci** : niveaux d'action, filtrables par marché.
- **Explorateur** : courbe (36 mois réels et 12 mois prévus, fourchette à 80 %), direction et fiabilité, verdict
  durable / buzz, trois scénarios à 12 mois, comparaison entre pays.
- **Cycle de vie** et **calendrier des arômes**, chacun avec sa fiabilité mesurée.
- **Étude de cas matcha** et **radar de diffusion**.

Aucun serveur ni clé : tout est lu dans `data/` (évolutions en %, indices base 100, verdicts, métriques ; jamais de
niveau Google Trends brut).

L'assistant fonctionne en deux modes :

- **en direct**, s'il trouve l'API locale (`flavortrends serve`, avec Ollama) sur `http://127.0.0.1:8000`. Une autre
  adresse se règle avec `?api=` dans l'URL du site ;
- **sinon**, il affiche des réponses d'exemple déjà rédigées par l'IA (`data/assistant_exemples.json`).

## Mettre à jour les données

Chaque mois, `flavortrends actualiser` fait tout. Étape par étape :

```bash
flavortrends machine          # machine à remonter le temps (data/machine/)
flavortrends verification     # prévisions faites depuis 2026, comparées à la réalité
flavortrends cycle            # cycle de vie (data/cycle.json)
flavortrends calendrier       # calendrier (data/calendrier.json)
flavortrends assistant --exemples --model qwen2.5:7b   # réponses d'exemple de l'assistant
flavortrends observatoire     # tout le reste, et meta.json
```

## Voir le site en local

```bash
python -m http.server 8001 --directory observatoire
```

puis ouvrir http://127.0.0.1:8001. Lien direct vers une fiche : `#FR/matcha`.

## En ligne

Le dossier se publie tel quel sur n'importe quel hébergement statique gratuit (GitHub Pages, Netlify, Cloudflare
Pages…), car tous les chemins sont relatifs. En ligne, l'assistant affiche ses réponses d'exemple.
