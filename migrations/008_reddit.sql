-- Reddit : posts publics récents via l'API officielle (application gratuite, usage non commercial).
INSERT INTO raw.source (source_id, family, description, licence, url) VALUES
  ('reddit', 'social', 'Posts publics Reddit (API officielle)', 'Reddit Data API Terms ; pas de scraping',
   'https://www.reddit.com/dev/api')
ON CONFLICT (source_id) DO NOTHING;
