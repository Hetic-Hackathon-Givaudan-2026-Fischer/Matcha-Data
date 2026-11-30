-- Reddit via Devvit (plateforme officielle de Reddit) : l'application tourne chez Reddit, compte les posts récents
-- par arôme, et n'envoie ici QUE des comptages agrégés par jour (aucun texte, aucun pseudo, aucun lien).
-- Règles Devvit respectées : pas de contenu exporté, pas d'entraînement de modèle sur ces données.

CREATE TABLE IF NOT EXISTS core.reddit_daily (
    day           date NOT NULL,
    flavor_id     text NOT NULL REFERENCES core.flavor,
    keyword       text NOT NULL,
    posts         integer NOT NULL CHECK (posts >= 0),
    score_sum     integer NOT NULL CHECK (score_sum >= 0),
    comments_sum  integer NOT NULL CHECK (comments_sum >= 0),
    subreddits    integer NOT NULL CHECK (subreddits >= 0),
    received_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (day, flavor_id, keyword)
);

-- Jetons d'envoi : seule l'empreinte SHA-256 est stockée (le jeton lui-même n'est jamais en base).
CREATE TABLE IF NOT EXISTS core.ingest_token (
    name          text PRIMARY KEY,
    token_sha256  bytea NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE core.ingest_token ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.reddit_daily ENABLE ROW LEVEL SECURITY;

-- Seule porte d'entrée depuis Internet (API REST Supabase) : vérifie le jeton, valide chaque ligne, ne fait
-- qu'ajouter / mettre à jour des comptages, et journalise l'envoi comme une collecte (contrôle de fraîcheur).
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

    INSERT INTO core.reddit_daily (day, flavor_id, keyword, posts, score_sum, comments_sum, subreddits)
    SELECT (r->>'day')::date, r->>'flavor_id', left(r->>'keyword', 80),
           least(greatest((r->>'posts')::integer, 0), 100000),
           least(greatest((r->>'score_sum')::integer, 0), 100000000),
           least(greatest((r->>'comments_sum')::integer, 0), 100000000),
           least(greatest((r->>'subreddits')::integer, 0), 100000)
    FROM jsonb_array_elements(p_rows) AS r
    WHERE (r->>'day')::date BETWEEN current_date - 7 AND current_date + 1
      AND EXISTS (SELECT 1 FROM core.flavor f WHERE f.flavor_id = r->>'flavor_id')
    ON CONFLICT (day, flavor_id, keyword) DO UPDATE
      SET posts = EXCLUDED.posts, score_sum = EXCLUDED.score_sum, comments_sum = EXCLUDED.comments_sum,
          subreddits = EXCLUDED.subreddits, received_at = now();
    GET DIAGNOSTICS n = ROW_COUNT;

    INSERT INTO raw.collection_run (source_id, params, finished_at, status, n_fetched, n_inserted)
    VALUES ('reddit', '{"via": "devvit"}'::jsonb, now(), 'success', jsonb_array_length(p_rows), n);
    RETURN n;
END
$$;

-- Par défaut, PostgreSQL autorise tout le monde à exécuter une fonction : on retire ce droit, puis on ne l'accorde
-- qu'au rôle « anon » de l'API REST Supabase (le jeton reste obligatoire). Hors Supabase, ce rôle n'existe pas.
REVOKE ALL ON FUNCTION public.ingest_reddit_daily(text, jsonb) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON FUNCTION public.ingest_reddit_daily(text, jsonb) FROM authenticated;
    END IF;
END
$$;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        GRANT EXECUTE ON FUNCTION public.ingest_reddit_daily(text, jsonb) TO anon;
    END IF;
END
$$;
