"""Génère reddit_devvit/flavortrends-rd/src/server/flavortrends/keywords.ts (mots-clés Reddit par arôme) à partir de taxonomy/flavors.csv.
À relancer après chaque modification de la taxonomie : python scripts/generate_devvit_keywords.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flavortrends.taxonomy import read_csv  # noqa: E402

pairs = sorted({(f.term(lang), f.flavor_id) for f in read_csv() for lang in ("fr", "en")})
lines = ["// Généré par scripts/generate_devvit_keywords.py depuis taxonomy/flavors.csv : ne pas modifier à la main.",
         "export const KEYWORDS: ReadonlyArray<{ keyword: string; flavorId: string }> = ["]
lines += [f"  {{ keyword: {json.dumps(k, ensure_ascii=False)}, flavorId: {json.dumps(f)} }}," for k, f in pairs]
lines += ["];", ""]
out = Path(__file__).resolve().parents[1] / "reddit_devvit" / "flavortrends-rd" / "src" / "server" / "flavortrends" / "keywords.ts"
out.write_text("\n".join(lines), encoding="utf-8")
print(f"{len(pairs)} mots-clés -> {out}")
