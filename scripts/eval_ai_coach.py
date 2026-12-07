"""A fixed set of coach questions, run against real Gemini, measured and scored.

    venv\\Scripts\\python.exe scripts\\eval_ai_coach.py --label before
    venv\\Scripts\\python.exe scripts\\eval_ai_coach.py --compare before after

Each question goes through exactly what the streamed chat route runs
(`coach_context.build`, `CoachToolbox`, `generate_reply` with `on_event`), for
one seeded account, inside a transaction that is rolled back: nothing is
written, no chat rows are created. The propose tool never writes anyway.

Measured per question: total time, time until the user sees the first word of
the final answer, rounds, tokens, tools called, tool errors. Scored: whether the
expected card came back and, for a schedule, whether each workout day covers
legs / push / pull / core and holds 4-6 exercises.

Every round is one request against the Gemini quota. On a 429 the run stops and
keeps what it has.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import statistics
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.models.exercise_muscles import ExerciseMuscle  # noqa: E402
from app.models.muscle_groups import MuscleGroup  # noqa: E402
from app.services import ai_trace, coach_context, coach_tools  # noqa: E402
from app.services.gemini import AiCoachQuotaExceeded, AiCoachUnavailable, generate_reply  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "eval" / "ai_coach"

# (id, question, what a good answer contains)
#   schedule_full - a proposal whose workout days are each full-body
#   schedule      - a proposal
#   cards         - exercise cards
#   text          - just words
QUESTIONS = [
    ("full_body_3", "Lên lịch tập toàn thân 3 buổi trong tuần tới cho tôi.", "schedule_full"),
    ("ppl_4", "Xếp cho tôi 4 buổi trong 7 ngày tới: đẩy, kéo, chân, rồi một buổi toàn thân.", "schedule"),
    ("back_no_gear", "Gợi ý vài bài tập lưng không cần dụng cụ.", "cards"),
    ("legs_camera", "Tôi muốn tập chân, có bài nào camera trong app đếm được không?", "cards"),
    ("week_schedule", "Tuần tới tôi có lịch tập gì?", "text"),
    ("squat_progress", "Bài squat của tôi tiến bộ thế nào rồi?", "text"),
    ("nutrition_7d", "7 ngày qua tôi ăn uống thế nào so với mục tiêu?", "text"),
    ("rest_between_sets", "Tôi nên nghỉ bao lâu giữa các hiệp?", "text"),
    ("today_workout", "Hôm nay tôi tập gì?", "text"),
]

CATEGORIES = coach_tools.MOVEMENT_GROUPS


def _default_user(db) -> str:
    """The seeded account with the most training - a coach with nothing to
    read is not the case worth measuring."""
    return uuid.UUID(str(db.execute(text(
        "select s.user_id from workout_sessions s join auth.users u on u.id = s.user_id "
        "where u.email like '%@seed.bodify.example' "
        "group by s.user_id order by count(*) desc limit 1"
    )).scalar_one()))


def _primary_muscles(db, ids: list[int]) -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    for exercise_id, name in db.execute(
        select(ExerciseMuscle.exercise_id, MuscleGroup.name)
        .join(MuscleGroup, MuscleGroup.muscle_id == ExerciseMuscle.muscle_id)
        .where(ExerciseMuscle.exercise_id.in_(ids), ExerciseMuscle.role == "primary")
    ).all():
        out.setdefault(exercise_id, set()).add(name)
    return out


def _score(db, expect: str, attachments: list[dict]) -> dict:
    schedule = next((a for a in attachments if a["type"] == "schedule"), None)
    cards = next((a for a in attachments if a["type"] == "exercises"), None)
    result: dict = {
        "has_schedule": schedule is not None,
        "cards": len(cards["exercises"]) if cards else 0,
    }
    if expect.startswith("schedule"):
        result["expected_ok"] = schedule is not None
    elif expect == "cards":
        result["expected_ok"] = bool(cards)
    else:
        result["expected_ok"] = True

    if schedule is not None:
        workout_days = [d for d in schedule["days"] if not d["rest_day"]]
        ids = [e["exercise_id"] for d in workout_days for e in d["exercises"]]
        muscles = _primary_muscles(db, ids)
        days = []
        for d in workout_days:
            covered = {
                cat for cat, names in CATEGORIES.items()
                if any(muscles.get(e["exercise_id"], set()) & names for e in d["exercises"])
            }
            days.append({
                "date": d["date"],
                "n": len(d["exercises"]),
                "covers": sorted(covered),
                "exercises": [e["name"] for e in d["exercises"]],
            })
        result["workout_days"] = days
        result["days_4_to_6"] = sum(4 <= d["n"] <= 6 for d in days)
        if expect == "schedule_full":
            result["full_body_days"] = sum(len(d["covers"]) == 4 for d in days)
    return result


# Exercises for the temporary week of --with-week: legs+push, pull, rest, ...
WEEK = [[510, 216, 4], [400, 447, 12], None, [506, 373, 324], [399, 448, 20], None, [513, 171, 8]]


def _seed_week(db, user_id) -> None:
    """Puts a week on the user's active plan inside the eval's transaction,
    through the calendar's own service; rolled back with everything else."""
    from datetime import date, timedelta

    from app.models.workout_plans import WorkoutPlan
    from app.services.workout_dates import replace_date_exercises, set_date_rest_day

    plan = db.scalar(select(WorkoutPlan).where(WorkoutPlan.user_id == user_id, WorkoutPlan.is_active.is_(True)))
    for offset, ids in enumerate(WEEK):
        on = date.today() + timedelta(days=offset)
        if ids:
            replace_date_exercises(db, plan, user_id, on, ids)
        else:
            set_date_rest_day(db, plan, user_id, on, True)


async def _ask(user_id: str, question: str, expect: str, with_week: bool = False) -> dict:
    db = SessionLocal()
    if with_week:
        _seed_week(db, user_id)
    tool_errors: list[str] = []
    tool_log: list[dict] = []
    try:
        with ai_trace.trace("eval") as trace:
            with ai_trace.timed("context_ms"):
                context = coach_context.build(db, user_id, "vi")
                toolbox = coach_tools.CoachToolbox(db, user_id, "vi")

            original_call = toolbox.call

            def call(name: str, args: dict) -> dict:
                out = original_call(name, args)
                tool_log.append({
                    "name": name,
                    "args": args,
                    "result_size": len(json.dumps(out, ensure_ascii=False)),
                    "empty": out in ({"results": []},) or (
                        "by_muscle_group" in out and not any(out["by_muscle_group"].values())
                    ),
                })
                if isinstance(out, dict) and "error" in out:
                    tool_errors.append(f"{name}: {out['error']}")
                return out

            toolbox.call = call  # type: ignore[method-assign]

            # The user sees the answer from the first delta after the last
            # reset (a reset clears text written before a tool round).
            first_visible: list[float] = []

            async def on_event(kind: str, _text: str) -> None:
                if kind == "reset":
                    first_visible.clear()
                elif kind == "delta" and not first_visible:
                    first_visible.append(time.perf_counter())

            error = None
            reply = ""
            try:
                reply = await generate_reply(
                    [], question, context=context, tools=toolbox, on_event=on_event
                )
            except AiCoachQuotaExceeded:
                raise
            except AiCoachUnavailable as exc:
                error = str(exc)
            except Exception as exc:  # a crash is a result worth recording
                error = repr(exc)

        summary = trace.summary()
        summary["first_text_ms"] = (
            round((first_visible[0] - trace.started) * 1000, 1) if first_visible else None
        )
        return {
            **summary,
            "error": error,
            "tool_errors": tool_errors,
            "tool_log": tool_log,
            "reply": reply or toolbox.fallback_text(),
            "score": _score(db, expect, toolbox.attachments),
        }
    finally:
        db.rollback()
        db.close()


async def run(
    label: str, only: list[str] | None, user: str | None, pause: float, with_week: bool = False
) -> None:
    db = SessionLocal()
    user_id = uuid.UUID(user) if user else _default_user(db)
    db.close()

    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{label}.json"
    results = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    for i, (qid, question, expect) in enumerate(QUESTIONS):
        if only and qid not in only:
            continue
        if i and pause:
            await asyncio.sleep(pause)
        print(f"-> {qid} ...", flush=True)
        out = None
        for attempt in range(3):
            try:
                out = await _ask(user_id, question, expect, with_week)
                break
            except AiCoachQuotaExceeded:
                # The free tier's per-minute allowance refills; the daily one
                # does not. Waiting tells the two apart.
                print(f"   429 - waiting 65 s (attempt {attempt + 1}/3)", flush=True)
                await asyncio.sleep(65)
        if out is None:
            print("   still 429 - daily quota spent, stopping; results so far kept")
            break
        out["question"] = question
        results[qid] = out
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"   {out['total_ms']:.0f} ms, first text {out['first_text_ms']} ms, "
            f"{out['rounds']} rounds, tools {[r['tools'] for r in out['per_round']]}, "
            f"ok={out['score']['expected_ok']} err={out['error'] or out['tool_errors'] or '-'}"
        )
    print(f"saved {path}")


def _fmt(v) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v / 1000:.1f}s"
    return str(v)


def compare(labels: list[str]) -> None:
    runs = {lb: json.loads((RESULTS / f"{lb}.json").read_text(encoding="utf-8")) for lb in labels}
    cols = [
        ("total", lambda r: _fmt(r["total_ms"])),
        ("first text", lambda r: _fmt(r["first_text_ms"] or r["total_ms"])),
        ("rounds", lambda r: r["rounds"]),
        ("prompt tok", lambda r: r["prompt_tokens"]),
        ("ok", lambda r: "yes" if r["score"]["expected_ok"] and not r["error"] else "NO"),
        ("full-body days", lambda r: _fmt(
            f"{r['score']['full_body_days']}/{len(r['score']['workout_days'])}"
            if "full_body_days" in r["score"] else None)),
        ("tool err", lambda r: len(r["tool_errors"])),
    ]
    head = "| question | " + " | ".join(f"{n} ({lb})" for n, _ in cols for lb in labels) + " |"
    print(head)
    print("|" + "---|" * (1 + len(cols) * len(labels)))
    for qid, *_ in QUESTIONS:
        cells = []
        for _, get in cols:
            for lb in labels:
                r = runs[lb].get(qid)
                cells.append(str(get(r)) if r else "-")
        print(f"| {qid} | " + " | ".join(cells) + " |")

    for lb in labels:
        rs = [r for r in runs[lb].values()]
        if not rs:
            continue
        tot = [r["total_ms"] for r in rs]
        print(
            f"\n{lb}: {len(rs)} questions, median total {statistics.median(tot) / 1000:.2f}s, "
            f"rounds {sum(r['rounds'] for r in rs)}, "
            f"prompt tokens {sum(r['prompt_tokens'] for r in rs)}, "
            f"ok {sum(bool(r['score']['expected_ok'] and not r['error']) for r in rs)}/{len(rs)}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label")
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--user")
    parser.add_argument("--pause", type=float, default=3.0)
    parser.add_argument("--compare", nargs="+")
    parser.add_argument("--with-week", action="store_true", help="a planned week, rolled back")
    args = parser.parse_args()
    if args.compare:
        compare(args.compare)
    else:
        if not args.label:
            parser.error("--label is required")
        asyncio.run(run(args.label, args.only, args.user, args.pause, args.with_week))


if __name__ == "__main__":
    main()
