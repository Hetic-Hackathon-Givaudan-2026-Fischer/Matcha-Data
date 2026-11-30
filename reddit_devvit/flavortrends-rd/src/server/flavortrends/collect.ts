// FlavorTrends sur Reddit (Devvit) : compte chaque jour les posts publics qui citent un arôme, et n'envoie à notre
// base QUE des comptages (nombre de posts, score total, commentaires, nombre de subreddits). Aucun texte, aucun pseudo,
// aucun lien ne quitte Reddit. Les données ne servent pas à entraîner un modèle (règles Devvit).
//
// Fonctionnement : la tâche planifiée appelle collectStep() une fois par minute entre 1 h et 3 h UTC. Chaque appel
// traite BATCH mots-clés (limite Devvit : 30 s par exécution). Quand les 178 mots-clés sont faits, les comptages de
// la veille sont envoyés à Supabase, puis les données temporaires sont effacées de Redis.
import { reddit, redis, settings } from "@devvit/web/server";

import { KEYWORDS } from "./keywords";

const BATCH = 6;                 // mots-clés par exécution (≈ 6 x 3 s < 30 s)
const MAX_POSTS = 300;           // au-delà, le comptage du jour est plafonné (indiqué par « capped »)
const SUPABASE_URL = "https://mntipmfymocblpgnujse.supabase.co/rest/v1/rpc/ingest_reddit_daily";
const TTL_SECONDS = 3 * 24 * 3600; // données temporaires effacées au plus tard après 3 jours

type Counts = { posts: number; score_sum: number; comments_sum: number; subreddits: number; capped: boolean };

/** Jour à collecter : la veille (UTC), complète. */
export function targetDay(now: Date = new Date()): { day: string; start: number; end: number } {
  const end = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const start = end - 24 * 3600 * 1000;
  return { day: new Date(start).toISOString().slice(0, 10), start, end };
}

/** Comptages agrégés d'un mot-clé pour la journée [start, end[ (contenus adultes exclus). */
async function countKeyword(keyword: string, start: number, end: number): Promise<Counts> {
  const listing = reddit.searchPosts({ query: keyword.includes(" ") ? `"${keyword}"` : keyword,
                                       sort: "new", timeframe: "week", limit: MAX_POSTS, pageSize: 100 });
  const posts = await listing.all();
  const subs = new Set<string>();
  let n = 0, score = 0, comments = 0;
  for (const p of posts) {
    const t = p.createdAt.getTime();
    if (t < start || t >= end || p.nsfw) continue;
    n += 1;
    score += Math.max(0, p.score);
    comments += Math.max(0, p.numberOfComments);
    subs.add(p.subredditName);
  }
  // Plafond atteint et le plus ancien post est encore dans la journée : il en manque probablement.
  const oldest = posts.length ? Math.min(...posts.map((p) => p.createdAt.getTime())) : end;
  return { posts: n, score_sum: score, comments_sum: comments, subreddits: subs.size,
           capped: posts.length >= MAX_POSTS && oldest >= start };
}

/** Une étape de collecte. Renvoie un message de suivi (journal Devvit). */
export async function collectStep(now: Date = new Date()): Promise<string> {
  const { day, start, end } = targetDay(now);
  const doneKey = `ft:sent:${day}`, cursorKey = `ft:cursor:${day}`, aggKey = `ft:agg:${day}`;
  // Rattrapage : journées précédentes complètes mais pas encore envoyées (ex. domaine pas encore autorisé)
  for (const back of [2, 1]) {
    const prev = new Date(start - back * 24 * 3600 * 1000).toISOString().slice(0, 10);
    const complete = Number((await redis.get(`ft:cursor:${prev}`)) ?? "0") >= KEYWORDS.length;
    if (complete && !(await redis.get(`ft:sent:${prev}`))) {
      const msg = await sendDay(prev);
      if (!msg.startsWith(prev)) return `rattrapage ${prev} : ${msg}`;
    }
  }
  if (await redis.get(doneKey)) return `déjà envoyé pour ${day}`;

  // Verrou : deux exécutions simultanées (clic + tâche planifiée) ne doivent pas traiter les mêmes mots-clés.
  const lockKey = `ft:lock:${day}`;
  if ((await redis.incrBy(lockKey, 1)) > 1) return "une étape est déjà en cours";
  await redis.expire(lockKey, 60);
  try {
    return await step(day, start, end, cursorKey, aggKey);
  } finally {
    await redis.del(lockKey);
  }
}

async function step(day: string, start: number, end: number, cursorKey: string,
                    aggKey: string): Promise<string> {
  const cursor = Number((await redis.get(cursorKey)) ?? "0");
  if (cursor < KEYWORDS.length) {
    const batch = KEYWORDS.slice(cursor, cursor + BATCH);
    const fields: Record<string, string> = {};
    let found = 0;
    for (const { keyword, flavorId } of batch) {
      try {
        const counts = await countKeyword(keyword, start, end);
        found += counts.posts;
        fields[`${flavorId}|${keyword}`] = JSON.stringify(counts);
      } catch (e) {
        console.error(`[flavortrends] ${keyword} : ${String(e)}`);   // un mot-clé en échec n'arrête pas la journée
      }
    }
    if (Object.keys(fields).length) await redis.hSet(aggKey, fields);
    await redis.set(cursorKey, String(cursor + batch.length));
    await redis.expire(aggKey, TTL_SECONDS);
    await redis.expire(cursorKey, TTL_SECONDS);
    return `${day} : mots-clés ${cursor + 1}-${cursor + batch.length} sur ${KEYWORDS.length}, ${found} posts trouvés`;
  }

  return sendDay(day);
}

/** Parse un comptage stocké dans Redis (sans conversion de type forcée). */
function parseCounts(value: string): Counts | null {
  const o: unknown = JSON.parse(value);
  if (typeof o !== 'object' || o === null) return null;
  const get = (k: string): number => { const v: unknown = Reflect.get(o, k); return typeof v === 'number' ? v : 0; };
  return { posts: get('posts'), score_sum: get('score_sum'), comments_sum: get('comments_sum'),
           subreddits: get('subreddits'), capped: Reflect.get(o, 'capped') === true };
}

/** Envoie les comptages d'une journée complète à Supabase, puis efface ses données temporaires. */
async function sendDay(day: string): Promise<string> {
  const doneKey = `ft:sent:${day}`, cursorKey = `ft:cursor:${day}`, aggKey = `ft:agg:${day}`;
  const all = await redis.hGetAll(aggKey);
  const rows = Object.entries(all ?? {}).flatMap(([field, value]) => {
    const [flavor_id, keyword] = field.split('|');
    const c = parseCounts(value);
    return c ? [{ day, flavor_id, keyword, posts: c.posts, score_sum: c.score_sum,
                  comments_sum: c.comments_sum, subreddits: c.subreddits }] : [];
  });
  const token = await settings.get<string>("ingestToken");
  const key = await settings.get<string>("supabaseKey");
  if (!token || !key) return "secrets ingestToken / supabaseKey manquants : envoi impossible";
  const headers: Record<string, string> = { "Content-Type": "application/json", apikey: key };
  if (key.startsWith("eyJ")) headers.Authorization = `Bearer ${key}`;   // ancienne clé « anon » (JWT)
  let saved = 0;
  for (let i = 0; i < rows.length; i += 500) {
    const res = await fetch(SUPABASE_URL, { method: "POST", headers,
                                            body: JSON.stringify({ p_token: token, p_rows: rows.slice(i, i + 500) }) });
    if (!res.ok) return `envoi refusé (HTTP ${res.status}) : nouvel essai à la prochaine exécution`;
    saved += Number(await res.json());
  }
  await redis.set(doneKey, "1");
  await redis.expire(doneKey, TTL_SECONDS);
  await redis.del(aggKey, cursorKey);
  return `${day} : ${rows.length} comptages envoyés, ${saved} enregistrés`;
}
