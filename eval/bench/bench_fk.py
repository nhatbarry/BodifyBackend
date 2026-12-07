"""The three foreign-key checks Postgres runs when a set is deleted, timed with
EXPLAIN ANALYZE on the main database (indexed) and the baseline copy (not).
Read-only. Median of 7 runs after one warm-up."""
import re
import statistics
import sys

import psycopg2


def url_of(env_path):
    for line in open(env_path, encoding="utf-8"):
        if line.startswith("DATABASE_URL="):
            return re.sub(r"^postgresql\+\w+://", "postgresql://", line.split("=", 1)[1].strip())


CHECKS = [
    ("personal_records.set_id", "SELECT 1 FROM personal_records WHERE set_id = %s", "ss"),
    ("personal_bests.session_set_id", "SELECT 1 FROM personal_bests WHERE session_set_id = %s", "ss"),
    ("session_sets.workout_exercise_set_id", "SELECT 1 FROM session_sets WHERE workout_exercise_set_id = %s", "wes"),
]


def measure(name, url):
    c = psycopg2.connect(url, connect_timeout=20)
    c.set_session(readonly=True)
    cur = c.cursor()
    cur.execute("select count(*) from session_sets")
    n = cur.fetchone()[0]
    cur.execute("select max(session_set_id) from session_sets")
    ss = cur.fetchone()[0]
    cur.execute("select max(workout_exercise_set_id) from workout_exercise_sets")
    wes = cur.fetchone()[0]
    cur.execute("select indexname from pg_indexes where indexname in "
                "('idx_session_sets_planned_set','idx_personal_records_set','idx_personal_bests_session_set')")
    idx = [r[0] for r in cur.fetchall()]
    print(f"\n{name}: session_sets={n}, indexes={idx}")
    total = 0.0
    for label, sql, kind in CHECKS:
        arg = ss if kind == "ss" else wes
        times = []
        for i in range(8):
            cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, (arg,))
            plan = cur.fetchone()[0][0]
            if i:
                times.append(plan["Execution Time"])
        node = plan["Plan"]
        while node.get("Plans"):
            node = node["Plans"][0]
        med = statistics.median(times)
        total += med
        print(f"  {label:40s} {med:9.3f} ms  ({node['Node Type']})")
    print(f"  {'tổng mỗi lần xoá':40s} {total:9.3f} ms")
    c.close()


measure("main (Singapore)", url_of(sys.argv[1]))
measure("baseline", url_of(sys.argv[2]))
