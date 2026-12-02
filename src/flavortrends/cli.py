"""Ligne de commande : flavortrends <commande> [options]. Lancez `flavortrends -h` pour l'aide."""
from __future__ import annotations

import argparse
import glob
import json
import logging
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

from . import taxonomy
from .cleaning.pipeline import retry_errors, run_cleaning
from .collectors import (Bluesky, Gdelt, GoogleNews, GoogleTrendsAuto, GoogleTrendsImport, OpenFoodFacts, OpenFoodFactsDelta,
                         OpenFoodFactsDump, PinterestManualImport, PinterestTrendsApi, Reddit, RssFeeds,
                         WikipediaPageviews, YouTube)
from .collectors.base import RunResult
from .collectors.google_trends import build_plan, explore_url
from .exports import DEFAULT_DIR as EXPORT_DIR, export_orange
from .freshness import check as check_freshness
from .config import ROOT, ConfigError, Settings, load_settings
from .db import connect, connection_options, migrate
from .maintenance import (ALL_FAMILIES, compact_raw, database_size_mb, purge_raw, purge_reddit, status,
                          table_sizes)

log = logging.getLogger("flavortrends")

SOURCES = ["wikipedia", "off", "off-api", "gdelt", "rss", "google_news", "youtube", "bluesky", "reddit", "pinterest",
           "google_trends"]
DAILY = ["wikipedia", "off", "gdelt", "rss", "google_news", "youtube", "bluesky", "reddit", "pinterest", "google_trends"]


def _setup_logging(verbose: bool) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    # httpx journalise les URL complètes, clés d'API comprises : on le fait taire.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def catchup_days(conn, source_id: str, default: int, cap: int = 30) -> int:
    """Fenêtre de collecte : au moins `default` jours, et assez pour couvrir le temps écoulé depuis la dernière
    collecte réussie. Si le PC était éteint ou en veille, les nuits manquées sont rattrapées automatiquement."""
    row = conn.execute(
        """SELECT max(finished_at) AS t FROM raw.collection_run
           WHERE source_id = %s AND status IN ('success', 'partial')""", (source_id,)).fetchone()
    if not row or not row["t"]:
        return default
    gap = (datetime.now(timezone.utc) - row["t"]).days + 1
    if gap > default:
        log.info("[%s] dernière collecte il y a %s jours : fenêtre élargie à %s jours (rattrapage)",
                 source_id, gap - 1, min(gap, cap))
    return max(default, min(gap, cap))


def collect_one(conn, settings: Settings, name: str, args: argparse.Namespace) -> RunResult | None:
    langs = args.langs.split(",") if getattr(args, "langs", None) else settings.langs
    only = args.flavors.split(",") if getattr(args, "flavors", None) else None
    needs_flavors = name in ("wikipedia", "gdelt", "google_news", "youtube", "bluesky", "reddit", "google_trends")
    flavors = taxonomy.from_db(conn, only) if needs_flavors else None
    days = getattr(args, "days", None)

    if name == "wikipedia":
        since = date.fromisoformat(args.since) if getattr(args, "since", None) else None
        return WikipediaPageviews(conn, settings).run(flavors=flavors, langs=langs, since=since,
                                                      first_start=date.fromisoformat(settings.wikipedia_start))
    if name == "off":
        return OpenFoodFactsDelta(conn, settings).run(categories=settings.off_categories,
                                                      countries=settings.off_countries,
                                                      max_files=getattr(args, "max_files", None) or 14,
                                                      matcher=_off_matcher(conn, settings))
    if name == "off-api":
        return OpenFoodFacts(conn, settings).run(categories=settings.off_categories, countries=settings.off_countries,
                                                 max_pages=getattr(args, "max_pages", None) or 20,
                                                 full=getattr(args, "full", False),
                                                 matcher=_off_matcher(conn, settings))
    if name == "gdelt":
        return Gdelt(conn, settings).run(flavors=flavors, langs=langs, timespan=f"{days or 3}d")
    if name == "rss":
        return RssFeeds(conn, settings).run()
    if name == "google_news":
        return GoogleNews(conn, settings).run(flavors=flavors, langs=langs,
                                              days=days or catchup_days(conn, "google_news", 7))
    if name == "youtube":
        if not settings.youtube_api_key:
            log.warning("YouTube ignoré : YOUTUBE_API_KEY est vide dans .env")
            return None
        return YouTube(conn, settings).run(flavors=flavors, langs=langs, days=days or catchup_days(conn, "youtube", 7))
    if name == "bluesky":
        if not (settings.bluesky_handle and settings.bluesky_app_password):
            log.warning("Bluesky ignoré : BLUESKY_HANDLE / BLUESKY_APP_PASSWORD vides dans .env")
            return None
        return Bluesky(conn, settings).run(flavors=flavors, langs=langs, days=days or catchup_days(conn, "bluesky", 2),
                                           max_pages=settings.bluesky_max_pages)
    if name == "reddit":
        if not (settings.reddit_client_id and settings.reddit_client_secret):
            if getattr(settings, "reddit_via_devvit", False):
                log.info("Reddit : comptages envoyés directement par l'application Devvit (core.reddit_daily)")
                return None
            log.info("Reddit ignoré : REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET vides dans .env "
                     "(application gratuite sur https://www.reddit.com/prefs/apps)")
            return None
        return Reddit(conn, settings).run(flavors=flavors, langs=langs, days=days or catchup_days(conn, "reddit", 3))
    if name == "google_trends":
        # Une fois par semaine : le collecteur ne fait rien si la dernière collecte auto a moins de 6 jours.
        popularity = {r["flavor_id"]: float(r["v"]) for r in conn.execute(
            """SELECT flavor_id, sum(value) AS v FROM core.search_interest WHERE source_id = 'wikipedia_pageviews'
               AND flavor_id IS NOT NULL AND day > current_date - 365 GROUP BY flavor_id""")}
        return GoogleTrendsAuto(conn, settings).run(flavors=flavors, zones=list(settings.google_trends_zones),
                                                    popularity=popularity, force=getattr(args, "full", False))
    if name == "pinterest":
        if not settings.pinterest_access_token:
            log.info("Pinterest API ignorée : pas de PINTEREST_ACCESS_TOKEN (accès réservé aux partenaires). "
                     "La veille manuelle passe par : flavortrends import-pinterest")
            return None
        return PinterestTrendsApi(conn, settings).run(regions=list(settings.pinterest_regions),
                                                      trend_types=list(settings.pinterest_trend_types),
                                                      interests=list(settings.pinterest_interests))
    raise ValueError(f"source inconnue : {name}")


def _off_matcher(conn, settings: Settings):
    """Filtre « produits qui citent un de nos arômes » si OFF_ONLY_FLAVOR_MATCHES=true, sinon aucun filtre."""
    if not settings.off_only_flavor_matches:
        return None
    return taxonomy.AliasMatcher(taxonomy.from_db(conn))


def cmd_init_db(args, settings):
    with connect(settings) as conn:
        done = migrate(conn)
        print(f"Migrations appliquées : {', '.join(done) if done else 'aucune (base déjà à jour)'}")
        n = taxonomy.sync_to_db(conn, taxonomy.read_csv(Path(args.taxonomy)))
        print(f"Taxonomie chargée : {n} arômes")


def cmd_load_taxonomy(args, settings):
    with connect(settings) as conn:
        n = taxonomy.sync_to_db(conn, taxonomy.read_csv(Path(args.file)))
        print(f"Taxonomie chargée : {n} arômes")


def cmd_collect(args, settings):
    names = DAILY if args.source == "all" else [args.source]
    if args.source == "all" and settings.disabled_sources:
        skipped = [n for n in names if n in settings.disabled_sources]
        names = [n for n in names if n not in settings.disabled_sources]
        if skipped:
            log.info("Sources désactivées (DISABLED_SOURCES) : %s", ", ".join(skipped))
    results, lost = [], []
    todo = list(names)
    for attempt in range(3):          # connexion Supabase coupée : on se reconnecte et on continue avec la suite
        if not todo:
            break
        try:
            with connect(settings) as conn:
                while todo:
                    name = todo[0]
                    try:
                        res = collect_one(conn, settings, name, args)
                    except ConfigError as exc:
                        log.warning("%s : %s", name, exc)
                        res = None
                    todo.pop(0)
                    if res:
                        results.append(res)
        except psycopg.OperationalError as exc:
            name = todo.pop(0)        # la source en cours est comptée en échec (son verrou expirera seul)
            lost.append(name)
            log.error("[%s] connexion à la base perdue (%s) : reconnexion et suite de la collecte", name,
                      str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
    if todo:
        log.error("Collecte arrêtée après 3 coupures : non traitées : %s", ", ".join(todo))
    _print_runs(results)
    if lost:
        print("Sources interrompues par une coupure de connexion : " + ", ".join(lost))
    return 1 if lost or todo or any(r.status == "failed" for r in results) else 0


def cmd_import_trends(args, settings):
    paths = sorted({Path(p) for pattern in args.files for p in glob.glob(pattern)})
    if not paths:
        print("Aucun fichier trouvé. Déposez les exports CSV dans data/manual/google_trends/.")
        return 1
    with connect(settings) as conn:
        res = GoogleTrendsImport(conn, settings).run(paths=paths)
    _print_runs([res])
    return 0 if res.status != "failed" else 1


def cmd_import_pinterest(args, settings):
    paths = sorted({Path(p) for pattern in args.files for p in glob.glob(pattern)})
    if not paths:
        print("Aucun fichier trouvé. Déposez la veille Pinterest (CSV) dans data/manual/pinterest/.")
        return 1
    with connect(settings) as conn:
        res = PinterestManualImport(conn, settings).run(paths=paths)
    _print_runs([res])
    print("Étape suivante : flavortrends clean, puis flavortrends candidats")
    return 0 if res.status != "failed" else 1


def cmd_candidats(args, settings):
    """Mots-clés en tendance (Pinterest…) qui ne correspondent à aucun de nos arômes : à examiner pour la liste."""
    with connect(settings) as conn:
        rows = conn.execute(
            """SELECT keyword, string_agg(DISTINCT region, ',') AS regions, count(*) AS fois,
                      max(observed_on) AS derniere_fois, max(pct_growth_mom) AS croissance_mois_max
               FROM core.external_trend
               WHERE flavor_id IS NULL AND observed_on >= current_date - %s
               GROUP BY keyword ORDER BY fois DESC, derniere_fois DESC LIMIT 50""",
            (args.days,),
        ).fetchall()
    if not rows:
        print("Aucun mot-clé inconnu : tout ce qui a été vu correspond déjà à un arôme de la liste.")
        return 0
    print(f"Mots-clés en tendance absents de taxonomy/flavors.csv ({args.days} derniers jours) :")
    print("Si c'est un arôme, ajoutez-le au fichier puis lancez : flavortrends load-taxonomy\n")
    for r in rows:
        growth = f"  +{r['croissance_mois_max']:.0f} %/mois" if r["croissance_mois_max"] is not None else ""
        print(f"  {r['keyword']:<35} vu {r['fois']} fois ({r['regions']}), dernière fois {r['derniere_fois']}{growth}")
    return 0


def cmd_export_orange(args, settings):
    with connect(settings) as conn:
        counts = export_orange(conn, Path(args.out))
    print(f"Fichiers pour Orange Data Mining, dans {args.out} :")
    for name, n in counts.items():
        print(f"  {name:<32} {n} lignes")
    print("Dans Orange : widget « File » > ouvrir le fichier.")
    return 0


def cmd_spike2_build(args, settings):
    from .spike2 import OUT_DIR, build
    with connect(settings) as conn:
        res = build(conn, Path(args.out) if args.out else OUT_DIR)
    m = res["model"]
    print(f"Cas de référence réels : {res['cases']}  (pérennes : {m.get('n_perenne')}, buzz : {m.get('n_buzz')}, "
          f"arômes : {m.get('n_flavors')})")
    if "accuracy" in m:
        print(f"Modèle V2 ({m['validation']}) :")
        print(f"  {'':<28}{'accuracy':>9}{'équilibrée':>11}{'buzz détectés':>15}")
        print(f"  {'V2 (régression logistique)':<28}{m['accuracy']:>9.0%}{m['balanced_accuracy']:>11.0%}{m['buzz_detectes']:>15.0%}"
              f"   (F1 pérenne {m['f1_perenne']:.2f}, ROC AUC {m['roc_auc']:.2f})")
        for name, v in m["baselines"].items():
            print(f"  {name:<28}{v['accuracy']:>9.0%}{v['balanced_accuracy']:>11.0%}{v['buzz_detectes']:>15.0%}")
    else:
        print("Modèle V2 :", m.get("warning"))
    print(f"Fiches MiroFish : {res['packets_ok']}/{res['trends']} valides | données API : data/sample/trends_scored.json")
    return 0


def cmd_serve(args, settings):
    import uvicorn
    print(f"API sur http://localhost:{args.port}/docs  (Ctrl+C pour arrêter)")
    uvicorn.run("flavortrends.api:app", host=args.host, port=args.port)
    return 0


def cmd_insights(args, settings):
    """Pré-génère les explications LLM (cache) pour que l'API réponde instantanément en démo."""
    from . import analyst
    data = analyst.load_trends()
    trends = data["trends"]
    ids = [t["trend_id"] for t in trends] if args.all else [x.strip() for x in args.ids.split(",") if x.strip()]
    status = analyst.ollama_status()
    print(f"Ollama : {'OK' if status['reachable'] else 'INJOIGNABLE'} | modèle {status['model']} "
          f"{'installé' if status['model_installed'] else 'ABSENT'}")
    by_id = {t["trend_id"]: t for t in trends}
    for fid in ids:
        if fid not in by_id:
            print(f"  {fid:<20} arôme inconnu")
            continue
        r = analyst.insight(by_id[fid], trends, data["generated_at"], focus=args.focus, refresh=args.refresh)
        how = "cache" if r["cached"] else f"{r['generated_by']} {r['llm_seconds'] or 0:.0f}s"
        print(f"  {fid:<20} {r['trend_status']:<18} {how:<14} {r['trend_summary'][:90]}")
        for w in r["warnings"]:
            print(f"  {'':<20} ⚠ {w}")
        if r["llm_error"]:
            print(f"  {'':<20} ⚠ repli : {r['llm_error']}")
    return 0


def cmd_history(args, settings):
    """Historique long multi-pays en fichiers Parquet (data/history/), sans passer par Supabase."""
    import pandas as pd

    from . import history as h
    from .http import HttpClient
    flavors = taxonomy.read_csv()
    if args.flavors:
        wanted = {x.strip() for x in args.flavors.split(",")}
        flavors = [f for f in flavors if f.flavor_id in wanted]
    http = HttpClient(settings.user_agent, min_interval=0.05)
    wiki_path = h.HISTORY_DIR / "wikipedia_weekly.parquet"

    if args.step in ("entities", "all"):
        ent = h.resolve_entities(http, flavors)
        h.save_entities(ent)
        with_mid = sum(1 for e in ent.values() if e["mid"])
        langs = {lg: sum(1 for e in ent.values() if lg in e["titles"]) for lg in h.WIKI_LANGS}
        print(f"Entités : {len(ent)} arômes, {with_mid} avec un sujet Google (/m/…)")
        print("  articles par langue : " + ", ".join(f"{k} {v}" for k, v in langs.items()))

    if args.step in ("wiki", "all"):
        ent = h.load_entities()
        weekly = h.collect_wikipedia(http, {k: v for k, v in ent.items() if k in {f.flavor_id for f in flavors}},
                                     on_progress=lambda n, t: print(f"  Wikipédia : {n}/{t} articles", flush=True))
        weekly.to_parquet(wiki_path, index=False)
        print(f"Wikipédia : {len(weekly)} semaines-articles, {weekly['flavor_id'].nunique()} arômes, "
              f"{weekly['week'].min():%Y-%m-%d} -> {weekly['week'].max():%Y-%m-%d} | {wiki_path}")

    if args.step in ("trends", "all"):
        ent = h.load_entities()
        wiki = pd.read_parquet(wiki_path) if wiki_path.exists() else pd.DataFrame()
        geos = [g.strip().upper() for g in args.geos.split(",")] if args.geos else list(h.COUNTRIES)
        th = h.TrendsHistory(flavors, ent, wiki, min_interval=args.interval, gprop=args.gprop,
                             max_blocks=args.max_blocks)
        only = [x.strip() for x in args.refetch.split(",")] if args.refetch else None
        rep = th.run(geos, [t.strip() for t in args.timeframes.split(",")],
                     on_progress=lambda m: print("  " + m, flush=True), only=only)
        print(f"Google Trends : {rep.done} requêtes réussies, {rep.skipped} déjà faites, {rep.failed} en échec")
        if rep.stopped:
            print("  " + rep.stopped)
        for tf, df in th.combine().items():
            path = h.HISTORY_DIR / f"trends_{tf}{'_' + args.gprop if args.gprop else ''}.parquet"
            df.to_parquet(path, index=False)
            print(f"  {tf} : {len(df)} valeurs | {path}")
        if rep.stopped:
            return 1

    if args.step == "trade":
        import os

        from . import trade
        key = os.getenv("COMTRADE_KEY", "")
        if not key:
            print("COMTRADE_KEY manquante dans .env (clé gratuite sur comtradedeveloper.un.org).")
            return 2
        years = range(args.start_year, date.today().year + 1)
        df = trade.collect(HttpClient(settings.user_agent, min_interval=2.0, timeout=180.0), key, years,
                           on_progress=lambda m: print("  Comtrade " + m, flush=True))
        df.to_parquet(trade.OUT, index=False)
        ser = trade.flavor_series(df)
        print(f"Comtrade : {len(df)} lignes, {df['country'].nunique()} pays, {ser['flavor_id'].nunique()} arômes, "
              f"{df['month'].min():%Y-%m} -> {df['month'].max():%Y-%m} | {trade.OUT}")

    if args.step == "launches":
        import re as _re

        import httpx

        from . import launches as la
        from .collectors.openfoodfacts import DUMP_CSV
        counts = la.Counts()
        all_flavors = taxonomy.read_csv()
        raw_dir = h.HISTORY_DIR / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        if "usda" in args.sources:
            page = httpx.get("https://fdc.nal.usda.gov/download-datasets.html", follow_redirects=True, timeout=60).text
            links = sorted(set(_re.findall(r"fdc-datasets/FoodData_Central_branded_food_csv_[0-9-]+\.zip", page)))
            zpath = raw_dir / Path(links[-1]).name
            if not zpath.exists():
                print(f"  USDA : téléchargement de {zpath.name}…", flush=True)
                la.download("https://fdc.nal.usda.gov/" + links[-1], zpath, settings.user_agent)
            la.count_usda(zpath, all_flavors, counts,
                          on_progress=lambda n, k: print(f"  USDA : {n} produits lus, {k} citent un arôme", flush=True))
        if "off" in args.sources:
            off_path = raw_dir / "off_products.csv.gz"
            if not off_path.exists():
                print("  Open Food Facts : téléchargement de l'export complet (≈1,5 Go, reprise possible)…", flush=True)
                la.download(DUMP_CSV, off_path, settings.user_agent,
                            on_progress=lambda d, t: print(f"  OFF : {d / 1e6:.0f} / {t / 1e6:.0f} Mo", flush=True))
            la.count_off(la.file_lines(off_path), all_flavors, counts,
                         on_progress=lambda n, k: print(f"  OFF : {n} produits lus, {k} citent un arôme", flush=True))
        n, t = counts.frames()
        ran = set(n["source"]) | set(t["source"])
        if la.OUT_COUNTS.exists():          # on garde les sources qui n'ont pas été relancées
            old_n, old_t = pd.read_parquet(la.OUT_COUNTS), pd.read_parquet(la.OUT_TOTALS)
            n = pd.concat([old_n[~old_n["source"].isin(ran)], n], ignore_index=True)
            t = pd.concat([old_t[~old_t["source"].isin(ran)], t], ignore_index=True)
        n.to_parquet(la.OUT_COUNTS, index=False)
        t.to_parquet(la.OUT_TOTALS, index=False)
        print(f"Lancements : {len(n)} comptages, {n['flavor_id'].nunique()} arômes | {la.OUT_COUNTS}")

    if args.step == "report":
        from . import quality
        res = quality.report()
        cons, agree, panel = res["consistency"], res["agreement"], res["panel"]
        print(f"Cohérence Google Trends (hebdo vs mensuel, {len(cons)} couples) : médiane r = {cons['r'].median():.2f}, "
              f"{(cons['r'] >= 0.7).mean():.0%} ≥ 0,7")
        print(f"Accord Google Trends / Wikipédia ({len(agree)} couples) : médiane r = {agree['r'].median():.2f}, "
              f"même sens {(agree['r'] > 0).mean():.0%}")
        print(f"Table unique : {len(panel)} lignes | {quality.PANEL}")
        print(f"Fiche qualité : {quality.CARD}")

    if args.step == "status":
        if wiki_path.exists():
            w = pd.read_parquet(wiki_path)
            print(f"Wikipédia : {w['flavor_id'].nunique()} arômes, {w['lang'].nunique()} langues, "
                  f"{w['week'].min():%Y-%m-%d} -> {w['week'].max():%Y-%m-%d}")
        for tf in h.TIMEFRAMES:
            path = h.HISTORY_DIR / f"trends_{tf}.parquet"
            if path.exists():
                cov = h.coverage(pd.read_parquet(path))
                print(f"Google Trends {tf} :")
                print(cov.to_string(index=False))
    return 0


def cmd_backtest(args, settings):
    """Rejoue l'histoire : avance de détection et verdict V2 dès la première alerte."""
    import pandas as pd

    from . import backtest as bt
    from . import history as h
    from . import spike2
    if args.source == "db":
        with connect(settings) as conn:
            raw, _ = spike2.load_trends(conn)
        series = {k: s for k, (s, _) in raw.items()}
    elif args.source == "wiki":
        df = pd.read_parquet(h.HISTORY_DIR / "wikipedia_weekly.parquet")
        if args.geos:
            df = df[df["lang"].isin([g.strip().lower() for g in args.geos.split(",")])]
        series = bt.series_from_wiki(df)
    else:
        path = h.HISTORY_DIR / "trends_5y.parquet"
        if not path.exists():
            print(f"{path} absent : lancez d'abord « flavortrends history trends ».")
            return 1
        df = pd.read_parquet(path)
        if args.geos:
            df = df[df["geo"].isin([g.strip().upper() for g in args.geos.split(",")])]
        series = bt.series_from_history(df)
    res = bt.run(series)
    zones = sorted({z for z, _ in series})
    if not series:
        print("Aucune série exploitable.")
        return 1
    print(f"Backtest sur {len(series)} séries ({len(zones)} zones : {', '.join(zones)})")
    for line in bt.fmt_summary(res.summary):
        print("  " + line)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    res.episodes.to_csv(out / f"backtest_episodes_{args.source}.csv", index=False)
    res.peaks.to_csv(out / f"backtest_peaks_{args.source}.csv", index=False)
    (out / f"backtest_summary_{args.source}.json").write_text(
        json.dumps(res.summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"Détails : {out}")
    return 0


def cmd_discover(args, settings):
    """Nouveaux arômes candidats : recherches en hausse sur Google Trends (à valider par un humain)."""
    import itertools

    from . import discovery
    from . import history as h
    flavors = taxonomy.read_csv()
    entities = h.load_entities()
    previous = json.loads(discovery.OUT.read_text(encoding="utf-8")) if discovery.OUT.exists() else None
    if args.from_cache and previous:
        res = discovery.rebuild(previous, flavors, entities)
    else:
        seeds = discovery.SEEDS_LOCAL if args.local else discovery.SEEDS
        res = discovery.collect(flavors, interval=args.interval, seeds=seeds, entities=entities, previous=previous,
                                on_progress=lambda m: print("  " + m, flush=True))
    names = []
    usda = sorted((h.HISTORY_DIR / "raw").glob("FoodData_Central_branded_food_csv_*.zip"))
    off = h.HISTORY_DIR / "raw" / "off_products.csv.gz"
    if usda:
        names.append(discovery.usda_names(usda[-1]))
    if off.exists():
        names.append(discovery.off_names(off))
    if names:
        print("  validation sur les noms de produits réels (quelques minutes)…", flush=True)
        res = discovery.validate(res, itertools.chain(*names))
    discovery.save(res)
    shown = res.get("shortlist", res["candidates"])
    print(f"Liste courte ({res.get('validation', 'non validée')} ; {res.get('shortlist_rule', '')}) :")
    for c in shown[:args.top]:
        ex = max(c["hits"], key=lambda x: x["rising"])
        rise = "Breakout" if ex["rising"] >= discovery.BREAKOUT else f"+{ex['rising']} %"
        rel = f" [variante de {', '.join(c['related'])}]" if c.get("related") else ""
        print(f"  {c['candidate']:<24} {c.get('products', 0):>5} produits | {c['n_hits']} fois ({', '.join(c['geos'])}) "
              f"ex. « {ex['query']} » {rise}{rel}")
    if res.get("asian_watchlist"):
        print("À surveiller en Asie (non validé : trop peu de noms de produits en japonais / coréen) :")
        for c in res["asian_watchlist"][:15]:
            ex = max(c["hits"], key=lambda x: x["rising"])
            rel = f" [variante de {', '.join(c['related'])}]" if c.get("related") else ""
            print(f"  {c['candidate']:<16} {c['n_hits']} fois ({', '.join(c['geos'])}) ex. « {ex['query']} »{rel}")
    print(f"Arômes déjà suivis qui ressortent en hausse : {', '.join(res['known_flavors_rising']) or 'aucun'}")
    print(f"Détails : {discovery.OUT}")
    return 0


def cmd_leadlag(args, settings):
    """Les recherches Google précèdent-elles les lancements de produits ou le commerce ? De combien de mois ?"""
    import pandas as pd

    from . import history as h
    from . import leadlag as ll
    tr = pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet")
    tr = tr[tr["geo"] != "WORLD"]
    search = {(g, f): ll.monthly(sub.set_index("date")["value"]) for (g, f), sub in tr.groupby(["geo", "flavor_id"])
              if sub["value"].mean() >= 2}
    if args.target == "trade":
        from . import trade
        ser = trade.flavor_series(pd.read_parquet(trade.OUT), flow="M", measure="kg")
        target = {(c, f): sub.set_index("month")["value"] for (c, f), sub in ser.groupby(["country", "flavor_id"])}
        label = "importations (kg, UN Comtrade)"
    else:
        from . import launches as la
        n, t = pd.read_parquet(la.OUT_COUNTS), pd.read_parquet(la.OUT_TOTALS)
        n = n[n["source"] == args.target]
        start = pd.Timestamp(la.USDA_RELIABLE_FROM if args.target == "usda" else "2014-01-01")
        target = {}
        for (c, f), sub in n.groupby(["country", "flavor_id"]):
            if c == "ALL" or sub["n"].sum() < 50:
                continue
            s = la.share_series(n, t, args.target, c, f)
            target[(c, f)] = s[s.index >= start].fillna(0)
        label = f"part des nouveaux produits ({args.target})"
    res = ll.analyse(search, target)
    print(f"Recherches Google -> {label} : {res['paires']} paires (pays x arôme), pays {', '.join(res['pays'])}")
    if res["meilleur_decalage_mois"] is None:
        print("  pas assez de données communes")
        return 1
    d = res["meilleur_decalage_mois"]
    sens = (f"les recherches PRÉCÈDENT de {d} mois" if d > 0 else
            f"les recherches SUIVENT de {-d} mois" if d < 0 else "simultané")
    print(f"  meilleur décalage : {d:+d} mois ({sens})")
    print(f"  corrélation des croissances à ce décalage : {res['r_au_meilleur_decalage']:+.2f} "
          f"(hasard : {res['r_hasard_au_meilleur_decalage']:+.2f}) ; au même mois : {res['r_simultane']:+.2f}")
    print("  décalage (mois) : r réel / r hasard")
    for row in res["courbe"]:
        if row["lag_months"] % 3 == 0:
            print(f"    {row['lag_months']:+3d} : {row['r']:+.2f} / {row['r_hasard']:+.2f}")
    out = ROOT / "data" / "sample" / "leadlag"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"leadlag_{args.target}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def cmd_v3(args, settings):
    """Modèle V3 : cas mensuels depuis 2004, validation dans le temps, score des hausses en cours."""
    import pandas as pd

    from . import history as h
    from . import trend_persistence
    panel_path = h.HISTORY_DIR / "panel_monthly.parquet"
    if not panel_path.exists():
        print("Table unique absente : lancez d'abord « flavortrends history report ».")
        return 1
    panel = pd.read_parquet(panel_path)
    cases = trend_persistence.build_cases(panel)
    cases.to_parquet(h.HISTORY_DIR / "v3_cases.parquet", index=False)
    lab = cases[cases["label"].notna()]
    print(f"Épisodes de hausse : {len(cases)} ({len(lab)} avec un an de recul : "
          f"{(lab['label'] == 'durable').sum()} durables, {(lab['label'] == 'buzz').sum()} buzz), "
          f"{cases['flavor_id'].nunique()} arômes, {cases['geo'].nunique()} zones")
    res = trend_persistence.evaluate(cases)
    st = trend_persistence.evaluate_strict(cases)
    wf = trend_persistence.evaluate_walk_forward(cases)
    print(f"Validation dans le temps : apprend {res['train']['periode'][0]} -> {res['train']['periode'][1]} "
          f"({res['train']['cas']} cas), teste {res['test']['periode'][0]} -> {res['test']['periode'][1]} ({res['test']['cas']} cas)")
    print(f"  {'':<44}{'précision équilibrée':>22}{'buzz détectés':>15}{'AUC':>7}")
    for k, s in res["modeles"].items():
        ic = s.get("balanced_accuracy_ic95")
        print(f"  {k:<44}{s['balanced_accuracy']:>8.0%} {('[' + format(ic[0], '.0%') + '-' + format(ic[1], '.0%') + ']') if ic else '':<13}"
              f"{s['buzz_detectes']:>15.0%}{s['roc_auc']:>7.2f}")
    for title, r in (("Validation stricte (arômes ET années jamais vus)", st),
                     ("Validation glissante (réentraîné chaque année, comme en production)", wf)):
        print(title + " : " + " | ".join(f"{k.split(' (')[0]} {s['balanced_accuracy']:.0%} (AUC {s['roc_auc']:.2f})"
                                         for k, s in r["modeles"].items()))
    # cas d'étude : arômes vedettes, prédits par le modèle réentraîné chaque année (jamais vu l'année prédite)
    lab = cases[cases["label"].notna()].reset_index(drop=True)
    star = ["matcha", "pistachio", "hot_honey", "ube", "yuzu", "speculoos"]
    case_rows = []
    for year in range(2019, 2026):
        start = pd.Timestamp(f"{year}-01-01")
        tr = lab["month"] <= start - pd.DateOffset(months=13)
        te = (lab["month"] >= start) & (lab["month"] < start + pd.DateOffset(years=1)) & lab["flavor_id"].isin(star)
        if te.sum() == 0:
            continue
        cols = trend_persistence.usable(lab[tr], trend_persistence.FINAL)
        m = trend_persistence.make_model(trend_persistence.FINAL_KIND).fit(*trend_persistence._xy(lab[tr], cols))
        sub = lab[te].copy()
        sub["p"] = m.predict_proba(trend_persistence._xy(sub, cols)[0])[:, 1]
        case_rows.append(sub)
    if case_rows:
        cs = pd.concat(case_rows)
        cs["ok"] = (cs["p"] >= trend_persistence.THRESHOLD) == (cs["label"] == "durable")
        print("Cas d'étude 2019-2025 (verdicts justes / alertes) : " + ", ".join(
            f"{f} {int(g['ok'].sum())}/{len(g)}" for f, g in cs.groupby("flavor_id")))
    Path(args.out).mkdir(parents=True, exist_ok=True)
    model, cols = res["_fitted"][trend_persistence.V3_NAME]
    imp = trend_persistence.importance(model, res["_test"], cols)
    bench = trend_persistence.benchmark(cases)
    bench.to_csv(out_dir_bench := Path(args.out) / "v3_benchmark_interne.csv", index=False)
    print(f"Benchmark interne : {len(bench)} combinaisons, gagnant « {bench.iloc[0]['modele']} » "
          f"({bench.iloc[0]['variables']}) | {out_dir_bench}")
    final, fcols = trend_persistence.fit_final(cases)
    cur = trend_persistence.score_current(panel, final, fcols)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = json.loads(trend_persistence.to_json(res))
    report.update({"validation_stricte": st, "validation_glissante": wf,
                   "benchmark": "36 combinaisons (9 familles de modèles x 4 ensembles de variables) comparées en "
                                "validation interne ; gagnant : extra-trees (voir v3_benchmark_interne.csv)",
                   "variables": {c: trend_persistence.FEATURE_HELP[c] for c in fcols},
                   "importance_test": imp, "choix": "variables et modèle figés sur la validation interne "
                   "(2005-2014 -> 2015-2018) avant de regarder le test 2019-2025"})
    (out / "v3_metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    cols_out = ["geo", "flavor_id", "month", "p_durable_v3", "verdict_v3", "g3", "yoy", "seasonality", "record"]
    if len(cur):
        cur[cols_out].to_csv(out / "v3_hausses_en_cours.csv", index=False)
        print(f"Hausses en cours (alerte dans les 3 derniers mois) : {len(cur)}")
        for r in cur.head(args.top).itertuples():
            print(f"  {r.geo:<6} {r.flavor_id:<16} {r.month:%Y-%m}  durable à {r.p_durable_v3:.0%}  ({r.verdict_v3})")
    print(f"Détails : {out}")
    return 0


def cmd_v4(args, settings):
    """V4 : verdict avec niveau de confiance (durable / incertain / buzz), réévalué à +3 et +6 mois."""
    import pandas as pd

    from . import history as h
    from . import trend_persistence, confidence_verdict
    panel = pd.read_parquet(h.HISTORY_DIR / "panel_monthly.parquet")
    use_chronos = not args.no_chronos
    pipe, cases_by_h = None, {}
    for hz in confidence_verdict.HORIZONS:
        cache = h.HISTORY_DIR / f"v3_cases_h{hz}{'_chronos' if use_chronos else ''}.parquet"
        if cache.exists() and not args.rebuild:
            cases = pd.read_parquet(cache)
        else:
            print(f"  cas à +{hz} mois : construction…", flush=True)
            cases = trend_persistence.build_cases(panel, horizon=hz)
            if use_chronos:
                from . import foundation
                pipe = pipe or foundation.load_pipeline()
                cases = foundation.chronos_features(cases, panel, pipeline=pipe)
            cases.to_parquet(cache, index=False)
        cases_by_h[hz] = cases
    extra = None
    if use_chronos:
        from . import foundation
        extra = foundation.CHRONOS
    rep = confidence_verdict.run(cases_by_h, extra=extra)
    print(f"Objectif : verdicts « durable » justes à {confidence_verdict.TARGET_DURABLE:.0%}, « buzz » à {confidence_verdict.TARGET_BUZZ:.0%} "
          "(seuils choisis en validation interne, jamais sur le test)")
    for hz, r in rep["horizons"].items():
        for title, key in (("test 2019-2025", "test_2019_2025"), ("glissante", "validation_glissante")):
            t = r[key]
            d, b = t["durable"], t["buzz"]
            dj = f"{d['justes']:.0%}" if d["justes"] is not None else "-"
            bj = f"{b['justes']:.0%}" if b["justes"] is not None else "-"
            print(f"  +{hz} mois [{title:<14}] {r['modele']:<10} ({r['choix_variables']}) AUC {t['auc']:.2f} | "
                  f"« durable » {d['couverture']:.0%} des alertes, justes {dj} {d.get('justes_ic95', '')} | "
                  f"« buzz » {b['couverture']:.0%}, justes {bj} | incertain {t['incertain']['couverture']:.0%} | "
                  f"durables en tout : {t['taux_durables']:.0%}")
    latest = panel.loc[panel["search_monthly"].notna(), "month"].max()
    cur = confidence_verdict.current(cases_by_h, rep, latest)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    clean = {"objectif": rep["objectif"], "horizons": {
        hz: {k: v for k, v in r.items() if not k.startswith("_")} for hz, r in rep["horizons"].items()}}
    (out / "v4_metrics.json").write_text(json.dumps(clean, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if len(cur):
        cur[["geo", "flavor_id", "alert_month", "avis", "p_durable", "verdict"]].to_csv(out / "v4_hausses_en_cours.csv", index=False)
        print(f"Hausses en cours ({latest:%Y-%m}) : {len(cur)} | " + ", ".join(
            f"{k} {v}" for k, v in cur["verdict"].value_counts().items()))
        for r in cur.head(args.top).itertuples():
            print(f"  {r.geo:<6} {r.flavor_id:<16} alerte {r.alert_month:%Y-%m} ({r.avis:<10}) "
                  f"durable à {r.p_durable:.0%} -> {r.verdict}")
    print(f"Détails : {out}")
    return 0


def cmd_reddit_token(args, settings):
    """Crée (ou remplace) le jeton secret que l'application Devvit utilise pour envoyer ses comptages.
    Le jeton est affiché UNE fois ; seule son empreinte SHA-256 est enregistrée en base."""
    import hashlib
    import re
    import secrets
    token = secrets.token_urlsafe(32)
    with connect(settings) as conn:
        migrate(conn)
        conn.execute("""INSERT INTO core.ingest_token (name, token_sha256) VALUES ('reddit', %s)
                        ON CONFLICT (name) DO UPDATE SET token_sha256 = EXCLUDED.token_sha256, created_at = now()""",
                     (hashlib.sha256(token.encode("utf-8")).digest(),))
        conn.commit()
    m = re.search(r"//postgres\.([a-z0-9]+)[:@]", settings.database_url)
    ref = m.group(1) if m else "<id-du-projet>"
    print("Jeton Reddit créé (l'ancien ne fonctionne plus). À copier MAINTENANT, il ne sera plus affiché :")
    print(f"  {token}")
    print(f"Domaine à autoriser dans devvit.json : {ref}.supabase.co")
    print(f"Adresse d'envoi : https://{ref}.supabase.co/rest/v1/rpc/ingest_reddit_daily")
    return 0


def _forecast_curves(args) -> int:
    """Courbes mois par mois (36 mois réels + 12 prévus, base 100), avec les poids et la zone de forecast_metrics.json.
    Ne touche pas à previsions.json (les scénarios en cache restent valables)."""
    import pandas as pd

    from . import forecast as fc
    from . import foundation
    from . import history as h
    out = Path(args.out)
    m = json.loads((out / "forecast_metrics.json").read_text(encoding="utf-8"))
    weights = {w: [m["poids_par_horizon"][w][b] for b in fc.BLEND] for w in fc.WINDOWS}
    series = fc.load_series(pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet"))
    cv = fc.curves(series, weights, pipeline=foundation.load_pipeline(), band_scale=m["elargissement_zone"],
                   band_table=(m.get("zone_ajustee") or {}).get("facteurs"))
    (out / "courbes.json").write_text(json.dumps(cv, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    prev = out / "previsions.json"
    if prev.exists() and cv:
        last = pd.read_json(prev)["last_month"].max()
        if (pd.Timestamp(last) + pd.DateOffset(months=1)).strftime("%Y-%m") != cv[0]["debut_prevision"]:
            print("Attention : courbes et previsions.json ne partent pas du même mois (relancer flavortrends forecast)")
    print(f"Courbes mois par mois : {len(cv)} (pays x arôme) | {out / 'courbes.json'}")
    return 0


def cmd_update(args, settings):
    """Mise à jour mensuelle de bout en bout (données Google Trends -> modèles -> site). Ne fait rien si les données
    sont déjà à jour, sauf --force ; --sans-collecte recalcule seulement modèles et site."""
    from . import update as up
    month = up.latest_complete_month()
    last = up.data_month()
    print(f"Données jusqu'à {last:%Y-%m}" if last is not None else "Aucun historique", "| dernier mois complet :",
          f"{month:%Y-%m}")
    if not args.sans_collecte:
        if not up.needs_update() and not args.force:
            print("Déjà à jour : rien à faire.")
            return 0
        res = up.refresh_trends(month, interval=args.interval, max_blocks=args.max_blocks,
                                on_progress=lambda m: print("  " + m, flush=True))
        chk = res["check"]
        if chk is not None:
            print(f"Contrôle : {chk.series_new} séries (avant : {chk.series_old}), cohérence avec l'ancienne version "
                  f"r médian {chk.median_r}, dernier mois {chk.last_month}")
        print(res["message"])
        if not res["complet"]:
            return 1                # reprise à la prochaine exécution (lots déjà collectés gardés)
    steps = [["history", "report"], ["v4", "--rebuild"], ["forecast"], ["diffusion"], ["niveaux"],
             ["etude-de-cas", "--flavor", "matcha"], ["machine"], ["verification"], ["cycle"], ["calendrier"]]
    if args.llm:
        steps += [["scenarios", "--geo", g, "--all", "--model", args.llm] for g in ("WORLD", "FR")]
    steps.append(["observatoire"])
    for st in steps:
        print(f"== flavortrends {' '.join(st)}", flush=True)
        code = main(st)
        if code:
            print(f"Échec de « {' '.join(st)} » (code {code}) : arrêt, le site garde la version précédente.")
            return code
    print("Mise à jour terminée : modèles, prévisions et site recalculés.")
    return 0


def cmd_llm_texts(args, settings):
    """Rédaction IA reprenable (scénarios monde + France, explications, site) : reprend après un arrêt du PC."""
    from . import analyst, llmjob
    model = args.model or os.getenv("LLM_MODEL") or llmjob.DEFAULT_MODEL
    month = llmjob.data_month()
    state = llmjob.read_state()
    if llmjob.done(state, month, model) and not args.force:
        print(f"Rien à faire : tout est déjà rédigé par {model} pour les données jusqu'à {month}.")
        return 0
    other = llmjob.other_llm_job()
    if other:
        print(f"Une autre rédaction IA tourne déjà ({other[:120]}) : rien lancé, elle s'en charge.")
        return 0
    analyst.LLM_MODEL = model                       # explications : même modèle que les scénarios
    os.environ["LLM_MODEL"] = model
    analyst.LLM_TIMEOUT = max(analyst.LLM_TIMEOUT, 300.0)
    st = analyst.ollama_status()
    if not st["reachable"] or not st["model_installed"]:
        print(f"Ollama injoignable ou modèle {model} absent : nouvel essai à la prochaine exécution.")
        return 1
    llmjob.write_state({"mois_donnees": month, "modele": model, "termine": False,
                        "debut": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    for st in llmjob.steps(model):
        print(f"== flavortrends {' '.join(st)}", flush=True)
        code = main(st)
        if code:
            print(f"Échec de « {' '.join(st)} » (code {code}) : reprise à la prochaine exécution.")
            return code
    llmjob.write_state({**llmjob.read_state(), "termine": True,
                        "fin": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    print(f"Rédaction IA terminée ({model}, données jusqu'à {month}).")
    return 0


def cmd_levels(args, settings):
    """Niveaux d'action : preuves sur l'historique et contexte « produits lancés » (data/sample/actions)."""
    from . import actions
    res = actions.run()
    pv = res["preuves"]
    h = pv["hausse_3_mois_vers_12_mois"]
    print(f"Hausse très sûre à 3 mois -> plus haut à 12 mois : "
          f"{h['apres_hausse_très_sûre_3_mois']['plus_haut_a_12_mois']:.0%} (au hasard {h['plus_haut_a_12_mois_au_hasard']:.0%})")
    for src, r in pv["hausses_durables_vers_lancements"].items():
        print(f"Hausses durables -> plus de lancements ({src}) : {r['hausses_durables']['plus_de_lancements']:.0%} "
              f"sur {r['hausses_durables']['cas']} cas (au hasard {r['temoin_hasard']['plus_de_lancements']:.0%})")
    print(f"Produits lancés ({res['produits_lances']['periode']}) : "
          f"{len(res['produits_lances']['par_pays_arome'])} couples pays x arôme | {actions.OUT}")
    return 0


def cmd_casestudy(args, settings):
    """Jour 5 : étude de cas d'un arôme (rejeu du test 2019-2025 avec la règle publiée)."""
    from . import casestudy
    res = casestudy.run(args.flavor)
    rs = res["resume_test"]
    n = sum(v["avec_direction"] for v in rs.values())
    ok = sum(v["directions_justes"] for v in rs.values())
    print(f"Étude de cas {res['aroma_name']} : {n} directions tranchées sur 2019-2025, {ok} justes | "
          f"{casestudy.OUT_MD / (args.flavor + '.md')}")
    return 0


def cmd_observatoire(args, settings):
    """Jour 5 : exporte les données de l'observatoire public (site statique, dossier observatoire/)."""
    from . import outlook
    out = Path(args.out)
    meta = outlook.export_site(out)
    total = sum(g["aromes"] for g in meta["pays"])
    ia = sum(g["textes_ia"] for g in meta["pays"])
    print(f"Observatoire : {len(meta['pays'])} pays, {total} fiches (dont {ia} scénarios rédigés par l'IA locale), "
          f"données jusqu'à {meta['donnees_jusqu_a']} | {out}")
    print("Aperçu local : python -m http.server 8000 --directory observatoire  puis http://localhost:8000")
    return 0


def cmd_machine(args, settings):
    """Machine à remonter le temps : tout le test 2019-2025 rejoué avec la règle publiée (site : data/machine)."""
    from . import taxonomy, timemachine as tm
    names = {f.flavor_id: f.name_fr for f in taxonomy.read_csv()}
    idx = tm.export(Path(args.out), names=names)
    for w in ("3 mois", "6 mois"):
        g = idx["global"][w]
        print(f"  {w} : {g['annoncees']} directions annoncées sur {g['previsions']} prévisions, {g['justes']} justes "
              f"({g['justes'] / max(g['annoncees'], 1):.1%})")
    for v in idx["vagues"]:
        print(f"  vague {v['sens']} {v['nom']} {v['origine']} : {v['pays_en_vague']} pays, {v['vus_a_l_avance']} vus "
              f"à l'avance ; {v['justes']}/{v['annoncees']} directions justes ce jour-là")
    print(f"Machine à remonter le temps : {len(idx['aromes'])} arômes, {len(idx['origines'])} dates | {args.out}")
    return 0


def cmd_assistant(args, settings):
    """« Demandez à FlavorTrends » : réponse de l'IA locale appuyée sur des faits numérotés, contrôlée."""
    from . import analyst, assistant
    model = args.model or os.getenv("LLM_MODEL") or analyst.LLM_MODEL
    if args.exemples:
        rows = assistant.export_examples(model=model, on_progress=lambda m: print(m, flush=True))
        n = sum(r["generated_by"] == "llm" for r in rows)
        print(f"Exemples : {n}/{len(rows)} rédigés par {model}, les autres calculés | {assistant.EXAMPLES_OUT}")
        return 0
    if not args.question:
        print("Posez une question, par exemple : flavortrends assistant \"Le matcha en France ?\"")
        return 1
    r = assistant.ask(args.question, model=model, use_llm=not args.sans_ia)
    print(r["reponse"])
    print(f"\n({'IA locale ' + r['model'] if r['generated_by'] == 'llm' else 'réponse calculée'}, {r['secondes']} s"
          + (f" ; {r['probleme']}" if r["probleme"] else "") + ")")
    for f in r["faits"]:
        print(f"  [F{f['id']}] {f['texte']}")
    return 0


def cmd_verification(args, settings):
    """Prévisions faites après le test (depuis 2026), comparées à la réalité dès qu'elle est connue."""
    from . import verification as ve
    res = ve.run(on_progress=lambda m: print("  " + m, flush=True))
    span = " → ".join(res["mois_verifies"]) or "aucun mois encore observé"
    print(f"Vérification en conditions réelles (origines {', '.join(res['origines']) or '—'} ; mois vérifiés {span}) :")
    for w, v in res["apres_test"].items():
        t = res["test_2019_2025"].get(w, {})
        ic = v["ic95"] or [0, 0]
        print(f"  {w} : {v['annoncees']} directions annoncées, {v['taux']:.1%} justes (IC 95 % {ic[0]:.0%}-{ic[1]:.0%}) "
              f"| test 2019-2025 : {t.get('taux', 0):.1%} | fourchette 80 % : {v['dans_fourchette_80']:.0%} "
              f"| erreur −{v['erreur_en_moins']:.0%} vs « comme l'an dernier »")
    print(f"Détails : {ve.OUT}")
    return 0


def cmd_calendar(args, settings):
    """Calendrier des arômes : mois de pic des recherches, pays par pays, et sa fiabilité mesurée."""
    from . import seasonality as se, taxonomy
    names = {f.flavor_id: f.name_fr for f in taxonomy.read_csv()}
    res = se.export(Path(args.out), names=names)
    p = res["preuves"]
    print(f"Test 2019-2025 ({p['annees_test']} années-séries, profil appris sur 2010-2018) ; hasard : pic exact "
          f"{p['hasard']['exact']:.0%}, à un mois près {p['hasard']['un_mois']:.0%}")
    for c in se.CLASSES:
        v = p[c]
        print(f"  {c:<16} {v['annees_test']:>5} années | pic exact {v['pic_exact']:.0%} | à un mois près "
              f"{v['pic_a_un_mois']:.0%}")
    n = {}
    for a in res["aromes"].values():
        for g, x in a["pays"].items():
            if g != "WORLD":
                n[x["classe"]] = n.get(x["classe"], 0) + 1
    print(f"Calendrier {res['periode']} : " + ", ".join(f"{k} {v}" for k, v in n.items()) + f" | {args.out}")
    return 0


def cmd_cycle(args, settings):
    """Cycle de vie des arômes (décollage, croissance, maturité, reprise, déclin), pays par pays depuis 2007."""
    from . import lifecycle as lc, taxonomy
    names = {f.flavor_id: f.name_fr for f in taxonomy.read_csv()}
    res = lc.export(Path(args.out), names=names)
    for per, p in res["preuves"].items():
        t = p["tous"]
        print(f"{per} : {t['cas']} cas, hausse l'année suivante {t['hausse_an_suivant']:.1%}, "
              f"chute de plus de 20 % {t['chute_20']:.1%}")
        for lab in lc.STAGES.values():
            v = p[lab]
            if v["cas"]:
                print(f"  {lab:<11} {v['cas']:>6} cas | hausse {v['hausse_an_suivant']:.1%} | médiane "
                      f"{v['mediane']:+.1%} | chute > 20 % {v['chute_20']:.1%}")
    now = {}
    for a in res["aromes"].values():
        for g, c in a["codes"].items():
            if g != "WORLD":
                now[c[-1]] = now.get(c[-1], 0) + 1
    print(f"Aujourd'hui ({res['fin']}) : " + ", ".join(f"{lc.STAGES.get(k, 'trop faible')} {v}" for k, v in
                                                       sorted(now.items(), key=lambda kv: -kv[1])))
    print(f"Cycle de vie : {len(res['aromes'])} arômes | {args.out}")
    return 0


def cmd_forecast(args, settings):
    """Jour 3 : prévision des courbes (3, 6, 12 mois). Méthode choisie sur 2012-2018, testée une fois sur 2019-2025."""
    import numpy as np
    import pandas as pd

    from . import forecast as fc
    from . import history as h
    if getattr(args, "courbes_seules", False):
        return _forecast_curves(args)
    paths = {k: h.HISTORY_DIR / f"forecast_backtest_{k}.parquet" for k in ("interne", "test")}
    if not all(p.exists() for p in paths.values()):
        print("Rejeu du passé absent : lancez-le d'abord (voir forecast.py, fonction run).")
        return 1
    inner, test = (pd.read_parquet(paths[k]) for k in ("interne", "test"))
    s_in = fc.summarize(inner)
    rank = s_in.groupby("methode")["MASE"].mean().sort_values()
    best = rank.index[0]
    k = fc.calibrate_band(inner)
    print("Choix sur 2012-2018 (erreur moyenne MASE, plus bas = mieux ; 1 = erreur typique de « comme l'an dernier ») :")
    for m, v in rank.items():
        print(f"  {m:<22} {v:.3f}" + ("   <- choisie" if m == best else ""))
    print(f"Zone d'incertitude : élargissement x{k} pour couvrir 80 % des cas (mesuré sur 2012-2018)")
    s_te = fc.summarize(test)
    print("Test unique 2019-2025 :")
    print(f"  {'méthode':<22}" + "".join(f"{w:>24}" for w in fc.WINDOWS))
    for m in rank.index:
        cells = []
        for w in fc.WINDOWS:
            r = s_te[(s_te["methode"] == m) & (s_te["fenetre"] == w)].iloc[0]
            cells.append(f"MASE {r['MASE']:.2f} sens {r['sens_juste']:.0%}")
        print(f"  {m:<22}" + "".join(f"{c:>24}" for c in cells))
    # couverture réelle sur le test de la zone recentrée sur la méthode choisie
    ch = test[test["methode"] == "chronos"].set_index(["geo", "flavor_id", "origin", "fenetre"])
    pt = test[test["methode"] == best].set_index(["geo", "flavor_id", "origin", "fenetre"])["prevu"]
    lo = pt + (ch["prevu"] - k * (ch["prevu"] - ch["bas"])) - ch["prevu"]
    hi = pt + (ch["prevu"] + k * (ch["haut"] - ch["prevu"])) - ch["prevu"]
    cov = ((ch["reel"] >= lo.clip(lower=0)) & (ch["reel"] <= hi)).groupby(level="fenetre").mean()
    print("  couverture de la zone à 80 % sur le test : " + ", ".join(f"{w} {cov.get(w, np.nan):.0%}" for w in fc.WINDOWS))
    weights = fc.optimize_weights(inner)
    ev_in, ev_te = fc.evaluate_weights(inner, weights), fc.evaluate_weights(test, weights)
    in_mase = float(np.mean([v["MASE"] for v in ev_in.values()]))
    print(f"Combinaison pondérée (poids par horizon choisis sur 2012-2018) : MASE interne {in_mase:.3f}")
    print("  test 2019-2025 : " + " | ".join(
        f"{w} MASE {v['MASE']:.2f} ({v['gain']:+.0%} vs « comme l'an dernier »)" for w, v in ev_te.items()))
    if in_mase < rank.iloc[0]:
        best = fc.WEIGHTED
        print("  -> retenue (meilleure que les autres méthodes sur 2012-2018)")
    series = fc.load_series(pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet"))
    band_table, band_eval = None, {}
    if best == fc.WEIGHTED:
        # zone ajustée à l'évolution prévue : facteurs choisis sur 2012-2018, test unique 2019-2025
        f_in, f_te = fc.band_frame(inner, weights, series), fc.band_frame(test, weights, series)
        band_table = fc.calibrate_band_by_level(f_in, default=k)
        band_eval = {"avant": fc.evaluate_band(f_te, None, k), "apres": fc.evaluate_band(f_te, band_table, k)}
        print("Zone à 80 % ajustée à l'évolution prévue (réglée sur 2012-2018) — test 2019-2025 :")
        for w in fc.WINDOWS:
            a, b = band_eval["avant"][w], band_eval["apres"][w]
            print(f"  {w:<8} couverture {a['couverture']:.0%} -> {b['couverture']:.0%} | largeur médiane "
                  f"{a['largeur_mediane']:.0%} -> {b['largeur_mediane']:.0%} | fortes baisses annoncées "
                  f"{a['par_classe'].get('0', float('nan')):.0%} -> {b['par_classe'].get('0', float('nan')):.0%}")
        cov = pd.Series({w: band_eval["apres"][w]["couverture"] for w in fc.WINDOWS})
    yoy = (fc.yoy_direction_weighted(test, series, weights) if best == fc.WEIGHTED
           else fc.yoy_direction(test, series, methods=(best,)).get(best, {}))
    print("  sens juste d'une année sur l'autre (vs mêmes mois un an avant, mouvements ≥ 10 %) : " +
          ", ".join(f"{w} {v:.0%}" for w, v in yoy.items()))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {"confiance_direction": {w: [{"niveau": n, "marge": m, "justesse_test_2019_2025": a} for n, m, a in v]
                                      for w, v in fc.CONFIDENCE.items()},
              "methode_choisie": best, "poids_par_horizon": dict(zip(weights, [dict(zip(fc.BLEND, w)) for w in weights.values()])),
              "combinaison_ponderee_test": ev_te, "sens_annee_sur_annee_test": yoy, "classement_interne_MASE": rank.round(4).to_dict(), "elargissement_zone": k,
              "test_2019_2025": s_te.round(4).to_dict(orient="records"),
              "couverture_zone_80_test": {w: round(float(v), 3) for w, v in cov.items()},
              "zone_ajustee": {"bornes_classes": list(fc.LEVEL_EDGES), "facteurs": band_table, **band_eval}
              if band_table else None,
              "regle": "méthode et zone choisies sur 2012-2018, test unique sur 2019-2025"}
    (out / "forecast_metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if args.no_current:
        return 0
    from . import foundation
    cur = fc.current(series, best, pipeline=foundation.load_pipeline(), band_scale=k, weights=weights,
                     band_table=band_table)
    cur.to_json(out / "previsions.json", orient="records", date_format="iso", force_ascii=False, indent=1)
    _forecast_curves(args)
    print(f"Prévisions actuelles : {len(cur)} (pays x arôme) | {out / 'previsions.json'}")
    sure = cur[cur["confiance_3 mois"] != "incertaine"]
    print(f"Directions à 3 mois avec verdict : {len(sure)} sur {len(cur)} "
          f"({(cur['confiance_3 mois'] == 'très sûre').sum()} très sûres, justes à 98 % sur le passé ; "
          f"{(cur['confiance_3 mois'] == 'sûre').sum()} sûres, justes à 95 %)")
    vs = sure[sure["confiance_3 mois"] == "très sûre"].sort_values("evol_3 mois", ascending=False)
    for _, r in vs.head(args.top).iterrows():
        print(f"  {r['geo']:<6} {r['flavor_id']:<16} {r['direction_3 mois']:<7} dans 3 mois : {r['evol_3 mois']:+.0%} "
              f"vs l'an dernier (très sûre)")
    world = cur[cur["geo"] == "WORLD"].sort_values("evol_12 mois", ascending=False)
    print("Monde, plus fortes hausses prévues (vs les mêmes mois un an avant) :")
    for _, r in world.head(args.top).iterrows():
        band = (f" [{r['bas_12 mois']:+.0%} ; {r['haut_12 mois']:+.0%}]" if "bas_12 mois" in r and pd.notna(r["bas_12 mois"])
                else "")
        print(f"  {r['flavor_id']:<16} 3 mois {r['evol_3 mois']:+.0%} | 6 mois {r['evol_6 mois']:+.0%} | "
              f"12 mois {r['evol_12 mois']:+.0%}{band}")
    return 0


def cmd_diffusion(args, settings):
    """Jour 4 : diffusion entre pays (carte des pays en avance, testée sur 2019-2025) et radar de veille."""
    import pandas as pd

    from . import diffusion as dif
    from . import history as h
    panel, months = dif.growth_panel(pd.read_parquet(h.HISTORY_DIR / "trends_all.parquet"))
    train = slice(0, int((months < "2019-01-01").sum()))
    lead = dif.lead_matrix(panel, t_slice=train)
    pairs = dif.leader_pairs(lead)
    take = dif.takeoffs(panel, months)
    rows = []
    for p in pairs.itertuples():
        te = dif.follow_rate(take, p.meneur, p.suiveur, "2019-01-01", "2025-10-01")
        rows.append({"meneur": p.meneur, "suiveur": p.suiveur, "avance": p.avance,
                     "n": te["decollages_meneur"], "suivi": te["suivis_12_mois"], "base": te["taux_de_base"]})
    rates = pd.DataFrame(rows).dropna()
    solde = pairs.groupby("meneur").size().sub(pairs.groupby("suiveur").size(), fill_value=0).sort_values(ascending=False)
    print(f"Carte établie sur 2004-2018 : {len(panel)} séries, {len(pairs)} paires meneur -> suiveur")
    print("  pays en avance (solde meneur - suiveur) : " + ", ".join(f"{g} {int(v):+d}" for g, v in solde.items()))
    hits = (rates["suivi"] * rates["n"]).sum() / rates["n"].sum()
    base = (rates["base"] * rates["n"]).sum() / rates["n"].sum()
    print(f"Test 2019-2025 : quand un meneur décolle, le suiveur décolle dans les 12 mois dans {hits:.0%} des cas "
          f"(taux de base {base:.0%}, x{hits / base:.1f})")
    robust = rates[(rates["n"] >= 10) & (rates["suivi"] >= 2 * rates["base"])].sort_values("suivi", ascending=False)
    for r in robust.head(8).itertuples():
        print(f"  {r.meneur} -> {r.suiveur} : {r.suivi:.0%} des décollages suivis en 12 mois (base {r.base:.0%}, {r.n} cas)")
    latest = months[-1]
    rad = dif.radar(take, pairs, rates, latest)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {"pays_en_avance": {g: int(v) for g, v in solde.items()},
              "test_2019_2025": {"suivi_12_mois": round(float(hits), 3), "taux_de_base": round(float(base), 3)},
              "paires": rates.round(3).to_dict(orient="records"),
              "methode": "carte des avances sur 2004-2018 (corrélation des croissances vs hasard), test 2019-2025"}
    (out / "diffusion.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if len(rad):
        rad.to_json(out / "radar.json", orient="records", date_format="iso", force_ascii=False, indent=1)
        good = rad[rad["gain"] >= 2]
        print(f"Radar ({latest:%Y-%m}) : {len(rad)} pistes, dont {len(good)} sur des paires fiables (x2 ou plus) :")
        for r in good.head(args.top).itertuples():
            print(f"  {r.flavor_id:<16} a décollé en {r.decollage} ({r.date_decollage:%Y-%m}) -> surveiller {r.a_surveiller} "
                  f"({r.suivi_12_mois_mesure:.0%} de suivi mesuré, x{r.gain:.1f})")
    print(f"Détails : {out}")
    return 0


def cmd_scenarios(args, settings):
    """Jour 4 : trois scénarios à 12 mois par arôme (haut, central, bas), chiffrés par nos prévisions, rédigés en local."""
    from . import scenarios as scn
    fc, v4, radar = scn.load_inputs()
    names = {f.flavor_id: f.name_fr for f in taxonomy.read_csv()}
    from .outlook import GEO_LABELS as geo_labels
    rows = fc[fc["geo"] == args.geo]
    if args.ids:
        rows = rows[rows["flavor_id"].isin([x.strip() for x in args.ids.split(",")])]
    elif not args.all:
        rows = rows.sort_values("evol_12 mois", ascending=False).head(args.top)
    print(f"Scénarios {args.geo} : {len(rows)} arômes | IA : {'non' if args.no_llm else (args.model or 'modèle par défaut')}")
    done = []
    for _, r in rows.iterrows():
        res = scn.scenario(r, names.get(r["flavor_id"], r["flavor_id"]), geo_labels.get(args.geo, args.geo), v4, radar,
                           use_llm=not args.no_llm, model=args.model, refresh=args.refresh)
        done.append(res)
        how = "cache" if res["cached"] else f"{res['generated_by']} {res['secondes']:.0f}s"
        ch = res["chiffres"]
        print(f"  {res['aroma_name']:<18} haut {scn._pct(ch['haut'])} | central {scn._pct(ch['central'])} | "
              f"bas {scn._pct(ch['bas'])}  ({how})")
        if args.show:
            for k in ("haut", "central", "bas", "a_surveiller"):
                print(f"      {k:<12} {res['textes'][k]}")
        if res["llm_error"]:
            print(f"      ⚠ {res['llm_error'][:150]}")
    scn.OUT_DIR.mkdir(parents=True, exist_ok=True)
    (scn.OUT_DIR / f"index_{args.geo}.json").write_text(json.dumps(
        [{k: v for k, v in d.items() if k != "facts"} for d in done], ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def cmd_import_off_dump(args, settings):
    with connect(settings) as conn:
        res = OpenFoodFactsDump(conn, settings).run(categories=settings.off_categories,
                                                    countries=settings.off_countries,
                                                    path=Path(args.file) if args.file else None, limit=args.limit,
                                                    matcher=_off_matcher(conn, settings))
    _print_runs([res])
    print("Étape suivante : flavortrends clean --source open_food_facts")
    return 0 if res.status != "failed" else 1


def cmd_clean(args, settings):
    with connect(settings) as conn:
        if args.retry_errors:
            print(f"{retry_errors(conn, args.source)} lignes en erreur remises en file")
        stats = run_cleaning(conn, settings, source=args.source, batch_size=args.batch_size)
    if stats.get("locked"):
        print("Un nettoyage est déjà en cours : rien à faire.")
        return 0
    if not stats:
        print("Rien à nettoyer : toutes les données brutes sont déjà traitées.")
        return 0
    print("Nettoyage terminé :")
    for k in ["raw_read", "documents", "products", "interest_points", "external_trends", "skipped", "errors",
              "exact_duplicates", "near_duplicates"]:
        print(f"  {k:<18} {stats.get(k, 0)}")
    return 0


def cmd_run(args, settings):
    """Collecte quotidienne complète puis nettoyage : c'est la commande à planifier."""
    args.source = "all"
    code = cmd_collect(args, settings)
    args.source, args.retry_errors, args.batch_size = None, False, 2000
    cmd_clean(args, settings)
    if settings.raw_retention_days > 0:
        with connect(settings) as conn:
            n = purge_raw(conn, settings.raw_retention_days, ALL_FAMILIES)
        print(f"Couche brute : {n} lignes nettoyées depuis plus de {settings.raw_retention_days} jours supprimées")
    if settings.reddit_retention_days > 0:
        with connect(settings) as conn:
            n = purge_reddit(conn, settings.reddit_retention_days)
        if n:
            print(f"Reddit : {n} posts de plus de {settings.reddit_retention_days} jours supprimés (engagement API Reddit)")
    if settings.db_size_limit_mb:
        # La purge libère de la place, mais Supabase ne la compte qu'après compactage (VACUUM FULL, sans
        # suppression de données). On ne compacte que si la base dépasse 80 % : l'opération bloque les tables.
        with connect(settings) as conn:
            mb = database_size_mb(conn)
        if mb >= 0.8 * settings.db_size_limit_mb:
            print(f"Base à {mb:.0f} Mo sur {settings.db_size_limit_mb} Mo : compactage…")
            try:
                compact_raw(settings.database_url, {k: v for k, v in connection_options(settings.database_url).items()
                                                    if k != "row_factory"})
                with connect(settings) as conn:
                    print(f"Taille après compactage : {database_size_mb(conn):.0f} Mo")
            except Exception as exc:   # ne doit jamais faire échouer la collecte quotidienne
                log.warning("Compactage impossible : %s", exc)
    # Rafraîchit l'échantillon SPIKE-2 et les données de l'API avec les données du jour
    try:
        cmd_spike2_build(argparse.Namespace(out=None), settings)
    except Exception as exc:   # ne doit jamais faire échouer la collecte quotidienne
        log.warning("SPIKE-2 non reconstruit : %s", exc)
    return code


def cmd_status(args, settings):
    with connect(settings) as conn:
        rows = status(conn)
        size, tables = database_size_mb(conn), table_sizes(conn)
    cols = [("source_id", 20), ("family", 7), ("raw_rows", 9), ("pending", 8), ("skipped", 8), ("errors", 7),
            ("clean_rows", 10), ("duplicates", 10), ("sponsored", 9), ("last_status", 11), ("last_run_at", 16)]
    print(" ".join(f"{c:<{w}}" for c, w in cols))
    for r in rows:
        vals = []
        for c, w in cols:
            v = r[c]
            if c == "last_run_at" and v:
                v = v.strftime("%Y-%m-%d %H:%M")
            vals.append(f"{'' if v is None else v!s:<{w}}")
        print(" ".join(vals))
    limit = ""
    if settings.db_size_limit_mb:
        limit = f" sur {settings.db_size_limit_mb} Mo autorisés ({size / settings.db_size_limit_mb:.0%})"
    print(f"\nTaille de la base : {size:.0f} Mo{limit}")
    print("  " + " | ".join(f"{t['table_name']} {t['mb']} Mo" for t in tables[:5]))


LEVEL_LABEL = {"ok": "OK", "info": "INFO", "warning": "ATTENTION", "alert": "ALERTE"}


def cmd_freshness(args, settings):
    """Code de sortie 1 s'il y a au moins une alerte : le Planificateur de tâches l'affiche comme un échec."""
    with connect(settings) as conn:
        items = check_freshness(conn, settings)
    if args.json:
        print(json.dumps({"checked_at": datetime.now(timezone.utc).isoformat(), "sources": items},
                         ensure_ascii=False, indent=2))
    else:
        for it in items:
            until = f"  données jusqu'au {it['data_until'][:10]}" if it["data_until"] else ""
            print(f"{LEVEL_LABEL[it['level']]:<10} {it['source_id']:<20} {it['message']}{until}")
        n_alert = sum(it["level"] == "alert" for it in items)
        print(f"\n{n_alert} alerte(s)." if n_alert else "\nAucune alerte.")
    return 1 if any(it["level"] == "alert" for it in items) else 0


def cmd_trends_plan(args, settings):
    with connect(settings) as conn:
        flavors = taxonomy.from_db(conn)
    plan = build_plan(flavors, args.lang, args.anchor)
    anchor_term = next(f.term(args.lang) for f in flavors if f.flavor_id == args.anchor)
    print(f"{len(plan)} exports à faire (zone {args.geo}, 5 ans, terme d'ancrage « {anchor_term} » dans chacun).")
    print("Pour chaque lien : ouvrir, vérifier la période « 5 dernières années », puis télécharger le CSV")
    print("« Intérêt au fil du temps » dans data/manual/google_trends/. Ensuite : flavortrends import-trends\n")
    for i, terms in enumerate(plan, 1):
        print(f"{i:>2}. {', '.join(terms)}\n    {explore_url(terms, args.geo, args.lang)}")


def cmd_purge_raw(args, settings):
    with connect(settings) as conn:
        families = ALL_FAMILIES if args.families == "all" else args.families.split(",")
        deleted = purge_raw(conn, args.older_than_days, families)
    print(f"Couche brute : {deleted} lignes déjà nettoyées supprimées ({', '.join(families)})")
    if args.vacuum_full:
        print("Compactage de la table brute (VACUUM FULL)…")
        compact_raw(settings.database_url, {k: v for k, v in connection_options(settings.database_url).items()
                                            if k != "row_factory"})
        with connect(settings) as conn:
            print(f"Taille de la base après compactage : {database_size_mb(conn):.0f} Mo")


def _print_runs(results: list[RunResult]) -> None:
    if not results:
        return
    print("\nRésumé de la collecte :")
    for r in results:
        line = f"  {r.source_id:<20} {r.status:<8} reçus={r.n_fetched:<7} nouveaux={r.n_inserted:<7} erreurs={r.n_errors}"
        print(line + (f"  ({r.error})" if r.error else ""))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flavortrends", description="Collecte et nettoyage des signaux de tendances aromatiques")
    p.add_argument("-v", "--verbose", action="store_true", help="journal détaillé")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init-db", help="crée les tables et charge la taxonomie")
    s.add_argument("--taxonomy", default=str(taxonomy.DEFAULT_FILE))
    s.set_defaults(func=cmd_init_db)

    s = sub.add_parser("load-taxonomy", help="recharge taxonomy/flavors.csv en base")
    s.add_argument("--file", default=str(taxonomy.DEFAULT_FILE))
    s.set_defaults(func=cmd_load_taxonomy)

    def common(sp):
        sp.add_argument("--flavors", help="liste d'arômes, ex. yuzu,matcha (défaut : tous)")
        sp.add_argument("--langs", help="langues, ex. fr,en (défaut : LANGS du .env)")
        sp.add_argument("--days", type=int, help="fenêtre de collecte en jours (gdelt, google_news, youtube, bluesky)")
        sp.add_argument("--since", help="wikipedia : date de début AAAA-MM-JJ (défaut : reprise automatique)")
        sp.add_argument("--max-files", type=int, help="off : nombre maximum de fichiers delta à importer (défaut 14)")
        sp.add_argument("--max-pages", type=int, help="off-api : nombre maximum de pages de 100 produits")
        sp.add_argument("--full", action="store_true", help="off-api : ignore la reprise et repart du plus récent")

    s = sub.add_parser("collect", help="lance un collecteur")
    s.add_argument("source", choices=SOURCES + ["all"])
    common(s)
    s.set_defaults(func=cmd_collect)

    s = sub.add_parser("import-trends", help="importe des exports CSV Google Trends")
    s.add_argument("files", nargs="*", default=[str(ROOT / "data" / "manual" / "google_trends" / "*.csv")])
    s.set_defaults(func=cmd_import_trends)

    s = sub.add_parser("import-pinterest", help="importe la veille Pinterest (CSV dans data/manual/pinterest/)")
    s.add_argument("files", nargs="*", default=[str(ROOT / "data" / "manual" / "pinterest" / "*.csv")])
    s.set_defaults(func=cmd_import_pinterest)

    s = sub.add_parser("candidats", help="mots-clés en tendance qui ne sont pas encore dans la liste des arômes")
    s.add_argument("--days", type=int, default=30)
    s.set_defaults(func=cmd_candidats)

    s = sub.add_parser("export-orange", help="exporte les données en CSV pour Orange Data Mining")
    s.add_argument("--out", default=str(EXPORT_DIR))
    s.set_defaults(func=cmd_export_orange)

    s = sub.add_parser("spike2-build", help="SPIKE-2 : cas de référence réels, modèles V1/V2, fiches MiroFish, données API")
    s.add_argument("--out", help="dossier de sortie (défaut : data/sample)")
    s.set_defaults(func=cmd_spike2_build)

    s = sub.add_parser("serve", help="lance l'API Data (FastAPI) pour l'équipe Tech")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("insights", help="AI Trend Analyst : pré-génère les explications LLM (Ollama) en cache")
    s.add_argument("--ids", default="curry,matcha,vanilla,pistachio,yuzu",
                   help="arômes séparés par des virgules (défaut : 5 exemples)")
    s.add_argument("--all", action="store_true", help="les 102 arômes (≈ 30 s chacun sur CPU)")
    s.add_argument("--focus", default="complete", choices=["complete", "trend", "buzz", "emerging", "business"])
    s.add_argument("--refresh", action="store_true", help="ignore le cache")
    s.set_defaults(func=cmd_insights)

    s = sub.add_parser("history", help="historique long multi-pays (Wikipédia 10 langues, Google Trends 16 zones) "
                                       "en fichiers Parquet")
    s.add_argument("step", choices=["entities", "wiki", "trends", "trade", "launches", "report", "all", "status"])
    s.add_argument("--sources", default="usda,off", help="launches : usda, off ou les deux")
    s.add_argument("--start-year", type=int, default=2010, help="trade : première année (défaut 2010)")
    s.add_argument("--flavors", help="liste d'arômes (défaut : tous)")
    s.add_argument("--geos", help="zones Google Trends, ex. FR,JP (défaut : les 16)")
    s.add_argument("--timeframes", default="5y,all", help="5y (hebdomadaire), all (mensuel depuis 2004)")
    s.add_argument("--interval", type=float, default=12.0, help="secondes entre deux requêtes Google Trends")
    s.add_argument("--refetch", help="trends : recollecter seulement ces arômes (ex. après correction du sujet Google)")
    s.add_argument("--gprop", default="", choices=["", "youtube"], help="trends : youtube = recherches sur YouTube")
    s.add_argument("--max-blocks", type=int, default=3, help="trends : arrêt après N refus 429 d'affilée")
    s.set_defaults(func=cmd_history)

    s = sub.add_parser("backtest", help="rejoue l'histoire : avance de détection, verdict V2 dès la 1re alerte")
    s.add_argument("--source", choices=["history", "wiki", "db"], default="history",
                   help="history = Google Trends multi-pays (défaut), wiki = Wikipédia 10 langues depuis 2015, "
                        "db = Google Trends de Supabase (monde + France)")
    s.add_argument("--geos", help="zones à inclure (défaut : toutes)")
    s.add_argument("--out", default=str(ROOT / "data" / "sample" / "backtest"))
    s.set_defaults(func=cmd_backtest)

    s = sub.add_parser("discover", help="nouveaux arômes candidats (recherches en hausse sur Google Trends)")
    s.add_argument("--top", type=int, default=30)
    s.add_argument("--interval", type=float, default=12.0)
    s.add_argument("--from-cache", action="store_true", help="recalcule depuis discovery.json sans réinterroger Google")
    s.add_argument("--local", action="store_true", help="interroge les mots porteurs en japonais, coréen, allemand, "
                                                       "espagnol, italien et portugais (ajoutés aux résultats existants)")
    s.set_defaults(func=cmd_discover)

    s = sub.add_parser("leadlag", help="les recherches précèdent-elles les lancements / le commerce ? (décalage en mois)")
    s.add_argument("--target", choices=["trade", "off", "usda"], default="trade")
    s.set_defaults(func=cmd_leadlag)

    s = sub.add_parser("v3", help="modèle V3 : durable ou buzz, validé dans le temps (historique mensuel depuis 2004)")
    s.add_argument("--out", default=str(ROOT / "data" / "sample" / "v3"))
    s.add_argument("--top", type=int, default=15)
    s.set_defaults(func=cmd_v3)

    s = sub.add_parser("v4", help="V4 : verdict avec niveau de confiance, réévalué à +3 et +6 mois")
    s.add_argument("--out", default=str(ROOT / "data" / "sample" / "v4"))
    s.add_argument("--top", type=int, default=20)
    s.add_argument("--no-chronos", action="store_true", help="sans les prévisions Chronos")
    s.add_argument("--rebuild", action="store_true", help="recalcule les cas (après une mise à jour des données)")
    s.set_defaults(func=cmd_v4)

    s = sub.add_parser("reddit-token", help="crée le jeton secret de l'application Reddit (Devvit)")
    s.set_defaults(func=cmd_reddit_token)

    s = sub.add_parser("forecast", help="jour 3 : prévision des courbes à 3, 6 et 12 mois (rejeu du passé + actuelles)")
    s.add_argument("--out", default=str(ROOT / "data" / "sample" / "forecast"))
    s.add_argument("--top", type=int, default=15)
    s.add_argument("--no-current", action="store_true", help="seulement l'évaluation, sans les prévisions actuelles")
    s.add_argument("--courbes-seules", action="store_true",
                   help="seulement les courbes mois par mois (courbes.json), sans toucher à previsions.json")
    s.set_defaults(func=cmd_forecast)

    s = sub.add_parser("actualiser", help="mise à jour mensuelle de bout en bout (Google Trends -> modèles -> site)")
    s.add_argument("--force", action="store_true", help="recollecter même si les données semblent à jour")
    s.add_argument("--sans-collecte", action="store_true", help="recalculer seulement modèles, prévisions et site")
    s.add_argument("--llm", default="", help="modèle Ollama pour rédiger les scénarios monde et France (ex. qwen2.5:7b)")
    s.add_argument("--interval", type=float, default=12.0, help="secondes entre deux requêtes Google Trends")
    s.add_argument("--max-blocks", type=int, default=3, help="arrêt après N refus 429 d'affilée (reprise le lendemain)")
    s.set_defaults(func=cmd_update)

    s = sub.add_parser("redaction-ia", help="textes IA reprenables (scénarios, explications, site) : reprend où le "
                                             "PC s'était arrêté, ne fait rien si tout est à jour")
    s.add_argument("--model", default="", help="modèle Ollama (défaut : LLM_MODEL, sinon qwen2.5:7b)")
    s.add_argument("--force", action="store_true", help="relancer même si tout est marqué terminé")
    s.set_defaults(func=cmd_llm_texts)

    s = sub.add_parser("niveaux", help="niveaux d'action (agir / surveiller / prudence / recul) : preuves et "
                                        "produits lancés")
    s.set_defaults(func=cmd_levels)

    s = sub.add_parser("etude-de-cas", help="jour 5 : étude de cas d'un arôme (le système avait-il raison ?)")
    s.add_argument("--flavor", default="matcha")
    s.set_defaults(func=cmd_casestudy)

    s = sub.add_parser("observatoire", help="jour 5 : données du site public (observatoire/data)")
    s.add_argument("--out", default=str(ROOT / "observatoire" / "data"))
    s.set_defaults(func=cmd_observatoire)

    s = sub.add_parser("machine", help="machine à remonter le temps : test 2019-2025 rejoué (observatoire/data/machine)")
    s.add_argument("--out", default=str(ROOT / "observatoire" / "data" / "machine"))
    s.set_defaults(func=cmd_machine)

    s = sub.add_parser("assistant", help="« Demandez à FlavorTrends » : question en français, réponse appuyée sur des faits")
    s.add_argument("question", nargs="?")
    s.add_argument("--exemples", action="store_true", help="rédiger les réponses d'exemple du site")
    s.add_argument("--model", default=None)
    s.add_argument("--sans-ia", action="store_true", help="réponse calculée seulement")
    s.set_defaults(func=cmd_assistant)

    s = sub.add_parser("verification", help="prévisions faites après le test (depuis 2026) comparées à la réalité")
    s.set_defaults(func=cmd_verification)

    s = sub.add_parser("calendrier", help="calendrier des arômes : mois de pic par pays (observatoire/data/calendrier.json)")
    s.add_argument("--out", default=str(ROOT / "observatoire" / "data" / "calendrier.json"))
    s.set_defaults(func=cmd_calendar)

    s = sub.add_parser("cycle", help="cycle de vie des arômes pays par pays (observatoire/data/cycle.json)")
    s.add_argument("--out", default=str(ROOT / "observatoire" / "data" / "cycle.json"))
    s.set_defaults(func=cmd_cycle)

    s = sub.add_parser("diffusion", help="jour 4 : diffusion entre pays (pays en avance, radar de veille)")
    s.add_argument("--out", default=str(ROOT / "data" / "sample" / "diffusion"))
    s.add_argument("--top", type=int, default=15)
    s.set_defaults(func=cmd_diffusion)

    s = sub.add_parser("scenarios", help="jour 4 : 3 scénarios à 12 mois par arôme, rédigés par l'IA locale")
    s.add_argument("--geo", default="WORLD")
    s.add_argument("--ids", help="arômes séparés par des virgules")
    s.add_argument("--all", action="store_true", help="tous les arômes de la zone")
    s.add_argument("--top", type=int, default=10, help="sinon : les N plus fortes hausses prévues")
    s.add_argument("--model", help="modèle Ollama (ex. qwen2.5:7b ; défaut : celui de l'analyste)")
    s.add_argument("--no-llm", action="store_true", help="texte calculé, sans IA")
    s.add_argument("--refresh", action="store_true")
    s.add_argument("--show", action="store_true", help="affiche les textes")
    s.set_defaults(func=cmd_scenarios)

    s = sub.add_parser("import-off-dump", help="import unique de l'export complet Open Food Facts (historique)")
    s.add_argument("--file", help="fichier .csv.gz déjà téléchargé (défaut : téléchargement en continu)")
    s.add_argument("--limit", type=int, help="nombre maximum de produits (pour un essai)")
    s.set_defaults(func=cmd_import_off_dump)

    s = sub.add_parser("clean", help="nettoie les données brutes non traitées")
    s.add_argument("--source", choices=["wikipedia_pageviews", "open_food_facts", "gdelt", "rss", "google_news",
                                        "youtube", "bluesky", "reddit", "google_trends"])
    s.add_argument("--retry-errors", action="store_true", help="retraite les lignes en erreur")
    s.add_argument("--batch-size", type=int, default=2000)
    s.set_defaults(func=cmd_clean)

    s = sub.add_parser("run", help="collecte quotidienne de toutes les sources puis nettoyage")
    common(s)
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("status", help="état des données par source")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("freshness", help="vérifie que chaque source est à jour (code 1 si alerte)")
    s.add_argument("--json", action="store_true", help="sortie JSON (pour le dashboard ou une supervision)")
    s.set_defaults(func=cmd_freshness)

    s = sub.add_parser("trends-plan", help="liste les exports Google Trends à faire, avec les liens")
    s.add_argument("--geo", default="FR", help="zone Google Trends, ex. FR, US, GB")
    s.add_argument("--lang", default="fr", choices=["fr", "en"])
    s.add_argument("--anchor", default="vanilla", help="arôme d'ancrage présent dans chaque export")
    s.set_defaults(func=cmd_trends_plan)

    s = sub.add_parser("purge-raw", help="purge RGPD de la couche brute")
    s.add_argument("--older-than-days", type=int, default=180)
    s.add_argument("--families", default="social", help="familles concernées, ex. social,news, ou all")
    s.add_argument("--vacuum-full", action="store_true",
                   help="rend la place au disque après la purge (utile sur Supabase, où la taille est comptée)")
    s.set_defaults(func=cmd_purge_raw)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    try:
        return args.func(args, load_settings()) or 0
    except ConfigError as exc:
        print(f"Configuration : {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
