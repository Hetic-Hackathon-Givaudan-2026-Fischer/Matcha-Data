-- Robustesse de l'entrée Reddit : une valeur hors limites ou une date mal formée ne doit écarter QUE sa ligne,
-- pas tout le lot (vu en test le 18/11/2026 : 10^12 faisait échouer la conversion en entier avant le bornage).
CREATE OR REPLACE FUNCTION public.ingest_reddit_daily(p_token text, p_rows jsonb)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = core, raw, pg_temp
AS $$
DECLARE
    n integer;
BEGIN
    IF p_token IS NULL OR NOT EXISTS (
        SELECT 1 FROM core.ingest_token
        WHERE name = 'reddit' AND token_sha256 = sha256(convert_to(p_token, 'UTF8'))) THEN
        RAISE EXCEPTION 'jeton invalide' USING ERRCODE = '28000';
    END IF;
    IF jsonb_typeof(p_rows) <> 'array' OR jsonb_array_length(p_rows) > 500 THEN
        RAISE EXCEPTION 'lot invalide (tableau de 500 lignes au maximum)' USING ERRCODE = '22023';
    END IF;

    WITH valid AS MATERIALIZED (          -- filtre appliqué AVANT toute conversion
        SELECT r->>'day' AS day_txt, r->>'flavor_id' AS flavor_id, left(r->>'keyword', 80) AS keyword,
               r->>'posts' AS posts, r->>'score_sum' AS score_sum, r->>'comments_sum' AS comments_sum,
               r->>'subreddits' AS subreddits
        FROM jsonb_array_elements(p_rows) AS r
        WHERE jsonb_typeof(r) = 'object'
          AND coalesce(r->>'day', '') ~ '^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$'
          AND coalesce(r->>'keyword', '') <> ''
          AND coalesce(r->>'posts', '') ~ '^-?\d{1,18}$' AND coalesce(r->>'score_sum', '') ~ '^-?\d{1,18}$'
          AND coalesce(r->>'comments_sum', '') ~ '^-?\d{1,18}$' AND coalesce(r->>'subreddits', '') ~ '^-?\d{1,18}$'
    )
    INSERT INTO core.reddit_daily (day, flavor_id, keyword, posts, score_sum, comments_sum, subreddits)
    SELECT v.day_txt::date, v.flavor_id, v.keyword,
           least(greatest(v.posts::numeric, 0), 100000)::integer,
           least(greatest(v.score_sum::numeric, 0), 100000000)::integer,
           least(greatest(v.comments_sum::numeric, 0), 100000000)::integer,
           least(greatest(v.subreddits::numeric, 0), 100000)::integer
    FROM valid v
    WHERE v.day_txt::date BETWEEN current_date - 7 AND current_date + 1
      AND EXISTS (SELECT 1 FROM core.flavor f WHERE f.flavor_id = v.flavor_id)
    ON CONFLICT (day, flavor_id, keyword) DO UPDATE
      SET posts = EXCLUDED.posts, score_sum = EXCLUDED.score_sum, comments_sum = EXCLUDED.comments_sum,
          subreddits = EXCLUDED.subreddits, received_at = now();
    GET DIAGNOSTICS n = ROW_COUNT;

    INSERT INTO raw.collection_run (source_id, params, finished_at, status, n_fetched, n_inserted)
    VALUES ('reddit', '{"via": "devvit"}'::jsonb, now(), 'success', jsonb_array_length(p_rows), n);
    RETURN n;
END
$$;
