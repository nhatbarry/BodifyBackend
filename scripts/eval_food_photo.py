"""Meal-photo recognition at Gemini's three media resolutions, side by side.

    venv\\Scripts\\python.exe scripts\\eval_food_photo.py --n 8

On Gemini 3 an image's token cost follows `mediaResolution`, not its pixel
size (countTokens: 1081 HIGH = default, 545 MEDIUM, 265 LOW, for 512 px and
1280 px alike). This measures what the cheaper settings cost in answers.

The photos are the dish half of the Institute's own information cards
(`data/nin/images`), cut above the ingredient table and the kcal badge and
scaled to 1280 px like a phone photo after `process_photo`. They are studio
shots, easier than a real plate, and the card's name is the ground truth -
so read the result as "does a lower resolution change the answer", not as
the accuracy on users' photos. That still needs real photos.

Every analysis is one Gemini request; 429s wait out the minute.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import ai_trace, food_photo  # noqa: E402
from app.services.gemini import FoodPhotoQuotaExceeded, analyze_food_photo  # noqa: E402
from app.services.meal_photo import PHOTO_CONTENT_TYPE, process_photo  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "eval" / "food_photo"
LEVELS = ["HIGH", "MEDIUM", "LOW"]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace(",", " ").strip()


def _photo(path: Path) -> bytes:
    card = Image.open(path).convert("RGB")
    w, h = card.size
    # The dish photo sits top-left; the table starts about half-way down and
    # the kcal badge just above it.
    dish = card.crop((0, 0, w, int(h * 0.5)))
    scale = 1280 / max(dish.size)
    dish = dish.resize((round(dish.width * scale), round(dish.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    dish.save(buf, "JPEG", quality=92)
    return process_photo(buf.getvalue())


def _dishes(n: int) -> list[tuple[int, str, float, Path]]:
    db = SessionLocal()
    rows = db.execute(text(
        "select f.food_id, t.name, f.energy_kcal, f.image_key from foods f "
        "join food_translations t on t.food_id = f.food_id and t.language_code = 'vi' "
        "where f.image_key is not null and not f.is_hidden and f.basis = 'per_serving' "
        "order by md5(f.food_id::text) limit :n"
    ), {"n": n * 2}).all()
    db.close()
    out = []
    for food_id, name, kcal, key in rows:
        path = ROOT / "data" / "nin" / "images" / key.split("/")[-1]
        if path.exists():
            out.append((food_id, name, float(kcal), path))
    return out[:n]


async def _analyze(photo: bytes) -> dict:
    for _ in range(3):
        try:
            with ai_trace.trace("eval_photo") as t:
                raw = await analyze_food_photo(photo, PHOTO_CONTENT_TYPE)
            ok, items = food_photo.clean(raw)
            r = t.rounds[0]
            return {
                "ms": round(r.ms),
                "prompt_tokens": r.prompt_tokens,
                "names": [i.name for i in items],
                "kcal": float(sum(i.energy_kcal for i in items)),
            }
        except FoodPhotoQuotaExceeded:
            print("   429 - waiting 65 s", flush=True)
            await asyncio.sleep(65)
    raise SystemExit("still 429 - daily quota spent")


async def run(n: int, pause: float) -> None:
    dishes = _dishes(n)
    RESULTS.mkdir(parents=True, exist_ok=True)
    out: dict = {}
    for food_id, name, kcal, path in dishes:
        photo = _photo(path)
        row = {"truth": name, "truth_kcal": kcal, "levels": {}}
        for level in LEVELS:
            settings.gemini_vision_media_resolution = level
            r = await _analyze(photo)
            r["name_ok"] = any(_norm(name) in _norm(x) or _norm(x) in _norm(name) for x in r["names"])
            row["levels"][level] = r
            print(f"{name} [{level}] {r['ms']} ms, {r['prompt_tokens']} tok, {r['names']} {r['kcal']:.0f} kcal", flush=True)
            await asyncio.sleep(pause)
        out[str(food_id)] = row
        (RESULTS / "levels.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n| level | median ms | prompt tokens | name right | same first dish as HIGH | kcal off truth (median) |")
    print("|---|---|---|---|---|---|")
    for level in LEVELS:
        rows = [v["levels"][level] for v in out.values()]
        ms = sorted(r["ms"] for r in rows)
        same = sum(
            bool(r["names"]) and bool(v["levels"]["HIGH"]["names"])
            and _norm(r["names"][0]) == _norm(v["levels"]["HIGH"]["names"][0])
            for v, r in zip(out.values(), rows)
        )
        off = sorted(abs(r["kcal"] - v["truth_kcal"]) / v["truth_kcal"] for v, r in zip(out.values(), rows))
        print(
            f"| {level} | {ms[len(ms) // 2]} | {rows[0]['prompt_tokens']} | "
            f"{sum(r['name_ok'] for r in rows)}/{len(rows)} | {same}/{len(rows)} | {off[len(off) // 2]:.0%} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=8)
    parser.add_argument("--pause", type=float, default=4.5)
    args = parser.parse_args()
    asyncio.run(run(args.n, args.pause))


if __name__ == "__main__":
    main()
