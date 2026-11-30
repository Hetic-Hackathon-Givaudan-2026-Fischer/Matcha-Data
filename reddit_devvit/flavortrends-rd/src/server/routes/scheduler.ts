import { Hono } from 'hono';
import type { TaskRequest, TaskResponse } from '@devvit/web/server';
import { collectStep } from '../flavortrends/collect';

export const scheduler = new Hono();

// Appelée chaque minute entre 1 h et 3 h UTC (devvit.json > scheduler) : une étape de collecte FlavorTrends.
scheduler.post('/flavortrends-collect', async (c) => {
  await c.req.json<TaskRequest>();
  try {
    console.log(`[flavortrends] ${await collectStep()}`);
  } catch (error) {
    console.error(`[flavortrends] étape en échec : ${String(error)}`);
  }
  return c.json<TaskResponse>({ status: 'ok' }, 200);
});
