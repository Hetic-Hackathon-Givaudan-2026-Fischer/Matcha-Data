import { Hono } from 'hono';
import type { UiResponse } from '@devvit/web/shared';
import { context } from '@devvit/web/server';
import { createPost } from '../core/post';

export const menu = new Hono();

menu.post('/post-create', async (c) => {
  try {
    const post = await createPost();

    return c.json<UiResponse>(
      {
        navigateTo: `https://reddit.com/r/${context.subredditName}/comments/${post.id}`,
      },
      200
    );
  } catch (error) {
    console.error(`Error creating post: ${error}`);
    return c.json<UiResponse>(
      {
        showToast: 'Failed to create post',
      },
      400
    );
  }
});

menu.post('/example-form', async (c) => {
  return c.json<UiResponse>(
    {
      showForm: {
        name: 'exampleForm',
        form: {
          title: 'Example form',
          fields: [{ name: 'message', label: 'Message', type: 'string' }],
        },
      },
    },
    200
  );
});

// Bouton modérateur : lance une étape de collecte FlavorTrends tout de suite (test sans attendre la tâche de nuit).
menu.post('/flavortrends-test', async (c) => {
  const { collectStep } = await import('../flavortrends/collect');
  try {
    const message = await collectStep();
    console.log(`[flavortrends] test manuel : ${message}`);
    return c.json<UiResponse>({ showToast: `FlavorTrends : ${message}` }, 200);
  } catch (error) {
    console.error(`[flavortrends] test manuel en échec : ${String(error)}`);
    return c.json<UiResponse>({ showToast: `FlavorTrends : échec (${String(error).slice(0, 80)})` }, 200);
  }
});
