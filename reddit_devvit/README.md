# FlavorTrends sur Reddit (Devvit)

Application Devvit (plateforme officielle de Reddit) qui compte chaque nuit les posts publics citant un des
102 arômes (178 mots-clés FR/EN) et envoie **uniquement des comptages** à Supabase
(fonction `public.ingest_reddit_daily`, protégée par un jeton). Aucun texte, pseudo ou lien ne quitte Reddit ;
les données ne servent pas à entraîner de modèle (règles Devvit).

## Fichiers (projet `flavortrends-rd/`, créé avec l'assistant Devvit)
- `src/server/flavortrends/collect.ts` : la logique (une étape par minute, 6 mots-clés, envoi en fin de liste).
- `src/server/flavortrends/keywords.ts` : généré par `python scripts/generate_devvit_keywords.py`.
- `src/server/routes/scheduler.ts` : la route appelée par la tâche planifiée.
- `devvit.json` : permissions (reddit, redis, http vers Supabase), tâche planifiée, secrets.

## Branchement dans le serveur du modèle Devvit
Hono :
```ts
import { collectStep } from "./flavortrends/collect";
app.post("/internal/scheduler/flavortrends-collect", async (c) => {
  console.log(await collectStep());
  return c.json({ status: "ok" }, 200);
});
```

## Secrets (après un premier `npm run dev`)
```
npx devvit settings set ingestToken     # jeton affiché par : flavortrends reddit-token
npx devvit settings set supabaseKey     # Supabase > Project Settings > API Keys > clé publique
```
Le domaine Supabase est validé par Reddit au premier `npm run dev` ou à la publication (1 à 2 jours ouvrés).

## Publier une nouvelle version (après une modification)
```
cd reddit_devvit/flavortrends-rd
npx devvit upload                              # nouvelle version (numéro augmenté automatiquement)
npx devvit install r/flavortrends_rd_dev       # remplace la version installée
```
Tester sans attendre la nuit : menu modérateur du subreddit > « FlavorTrends : tester la collecte ».
Statut de l'app et de l'autorisation du domaine Supabase : https://developers.reddit.com/apps/flavortrends-rd
