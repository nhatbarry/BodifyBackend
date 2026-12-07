"""Backend optimisation staircase: the same user scenario, measured after each
optimisation is switched on, one at a time.

Every step runs from D:\\BodifyBackend-steps (a worktree), on this machine,
against the SAME database (Singapore) - so region is not a variable.
Step 0 is the `baseline` branch; each later step restores one optimisation's
files from `feat/perf-metrics` (round 1) or `perf/round2`.
"""
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import date, timedelta

import httpx

REPO = r"D:\BodifyBackend"
WT = r"D:\BodifyBackend-steps"
PY = r"D:\BodifyBackend\venv\Scripts\python.exe"
PORT = 8101
BASE = f"http://127.0.0.1:{PORT}/api/v1"
ACC = json.load(open(os.path.join(os.path.dirname(__file__), "bench_account.json")))
RUNS = 5


def git(*args, cwd=WT):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def env_from_dotenv():
    env = dict(os.environ)
    for line in open(os.path.join(REPO, ".env"), encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k] = v
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def add_gzip_etag_only():
    """Step 4: round 1's main.py plus only the two middlewares."""
    p = os.path.join(WT, "app", "main.py")
    s = open(p, encoding="utf-8").read()
    s = s.replace("from fastapi.middleware.cors import CORSMiddleware\n",
                  "from fastapi.middleware.cors import CORSMiddleware\nfrom fastapi.middleware.gzip import GZipMiddleware\nfrom app.core.etag import ETagMiddleware\n")
    s = s.replace("app.add_middleware(\n    CORSMiddleware,",
                  "app.add_middleware(ETagMiddleware)\napp.add_middleware(GZipMiddleware, minimum_size=1000)\napp.add_middleware(\n    CORSMiddleware,", 1)
    open(p, "w", encoding="utf-8", newline="\n").write(s)


STEPS = [
    ("S0", "Bản baseline (chưa tối ưu)", lambda: None, False, False),
    ("S1", "+ Kiểm tra token tại chỗ", lambda: git("checkout", "feat/perf-metrics", "--", "app/core/jwt_verify.py"), False, False),
    ("S2", "+ URL ảnh ổn định 24 giờ", lambda: git("checkout", "feat/perf-metrics", "--", "app/services/storage.py"), False, False),
    ("S3", "+ Gộp truy vấn (bỏ N+1)", lambda: git("checkout", "feat/perf-metrics", "--", "app/services/workout_plan_view.py", "app/api/endpoints/foods.py"), False, False),
    ("S4", "+ Nén gzip và ETag/304", lambda: (git("checkout", "perf/round2", "--", "app/core/etag.py"), add_gzip_etag_only()), True, False),
    ("S5", "+ Gộp 4 request Home thành /home", lambda: git("checkout", "perf/round2", "--", "app/main.py", "app/api/endpoints/home.py"), True, True),
    ("S6", "+ Chỉ ping DB khi kết nối rảnh", lambda: git("checkout", "perf/round2", "--", "app"), True, True),
]


def start_server():
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
        cwd=WT, env=env_from_dotenv(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    for _ in range(120):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/", timeout=2).status_code == 200:
                return proc
        except Exception:
            pass
        time.sleep(0.5)
    proc.kill()
    raise SystemExit("server did not start: " + proc.stderr.read().decode()[-2000:])


SERVER_TIMING = re.compile(r"(\w+);dur=([\d.]+)(?:;desc=\"(\d+)\")?")


def timing(resp):
    app = db = 0.0
    sql = 0
    for m in SERVER_TIMING.finditer(resp.headers.get("server-timing", "")):
        if m.group(1) == "app":
            app = float(m.group(2))
        elif m.group(1) == "db":
            db = float(m.group(2))
            sql = int(m.group(3) or 0)
    return app, db, sql


def scenario(client, token, use_etag, use_home, etags, pass_no):
    """One visit to the main screens, as the app of that step would make it.
    Returns totals and per-screen detail."""
    H = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
    today = date.today()
    plan_id = ACC["plan_id"]
    calls = [("Mở app", "/auth/me")]
    if use_home:
        calls.append(("Home", f"/home?activity_days=182&history_from={today - timedelta(days=6)}&history_to={today}"))
    else:
        calls += [("Home", "/profile"), ("Home", "/body-metrics/latest"),
                  ("Home", "/progress/activity?days=182"),
                  ("Home", f"/workout-history?from={today - timedelta(days=6)}&to={today}&limit=50")]
    calls += [("Danh sách bài tập", "/exercises/filters?language=vi"),
              ("Danh sách bài tập", "/exercises?page=1&limit=20&language=vi"),
              ("Lịch tập (48 bài)", f"/workout-plans/{plan_id}?language=vi"),
              ("Tìm món ăn", "/foods?search=pho&page=1&limit=25"),
              ("Nhật ký ăn", f"/meals?date={today}")]
    tot = dict(requests=0, wall_ms=0.0, server_ms=0.0, db_ms=0.0, sql=0, bytes=0, not_modified=0)
    per = {}
    urls = []
    for screen, path in calls:
        h = dict(H)
        if use_etag and path in etags:
            h["If-None-Match"] = etags[path]
        t = time.perf_counter()
        r = client.get(BASE + path, headers=h)
        wall = (time.perf_counter() - t) * 1000
        if r.status_code not in (200, 304):
            raise SystemExit(f"{path} -> {r.status_code} {r.text[:200]}")
        if use_etag and r.headers.get("etag"):
            etags[path] = r.headers["etag"]
        app, db, sql = timing(r)
        size = r.num_bytes_downloaded + sum(len(k) + len(v) + 4 for k, v in r.headers.items())
        tot["requests"] += 1
        tot["wall_ms"] += wall
        tot["server_ms"] += app
        tot["db_ms"] += db
        tot["sql"] += sql
        tot["bytes"] += size
        tot["not_modified"] += r.status_code == 304
        s = per.setdefault(screen, dict(requests=0, wall_ms=0.0, sql=0, bytes=0))
        s["requests"] += 1
        s["wall_ms"] += wall
        s["sql"] += sql
        s["bytes"] += size
        if r.status_code == 200 and "/exercises?" in path:
            urls = [i.get("thumbnail_url") for i in r.json()["items"]]
    return tot, per, urls


def main():
    if not os.path.isdir(WT):
        git("worktree", "add", "--detach", WT, "baseline", cwd=REPO)
    git("checkout", "--detach", "baseline")
    git("checkout", "baseline", "--", ".")
    results = []
    for sid, label, apply, use_etag, use_home in STEPS:
        apply()
        proc = start_server()
        try:
            with httpx.Client(timeout=60) as client:
                login = client.post(BASE + "/auth/login", json={"email": ACC["email"], "password": ACC["password"]})
                token = login.json()["access_token"]
                # One warm-up visit so connection pools and key caches are as
                # they would be in a running service.
                scenario(client, token, use_etag, use_home, {}, 0)
                cold, warm, same_urls = [], [], []
                for run in range(RUNS):
                    etags = {}
                    c_tot, c_per, u1 = scenario(client, token, use_etag, use_home, etags, 1)
                    time.sleep(1.2)  # a signature is per second: a revisit is never the same second
                    w_tot, w_per, u2 = scenario(client, token, use_etag, use_home, etags, 2)
                    cold.append((c_tot, c_per))
                    warm.append((w_tot, w_per))
                    same_urls.append(sum(1 for a, b in zip(u1, u2) if a and a == b) if u2 else len(u1))
        finally:
            proc.kill()
            proc.wait()

        def med(rows, key):
            return statistics.median(r[0][key] for r in rows)

        def med_screen(rows, screen, key):
            return statistics.median(r[1][screen][key] for r in rows)

        row = dict(
            step=sid, label=label,
            cold={k: med(cold, k) for k in cold[0][0]},
            warm={k: med(warm, k) for k in warm[0][0]},
            screens={s: {k: med_screen(cold, s, k) for k in cold[0][1][s]} for s in cold[0][1]},
            same_urls=statistics.median(same_urls),
        )
        results.append(row)
        c = row["cold"]
        print(f"{sid} {label}: req {c['requests']:.0f}, {c['wall_ms']:.0f} ms, server {c['server_ms']:.0f} ms, "
              f"SQL {c['sql']:.0f}, {c['bytes']/1024:.1f} KB | revisit {row['warm']['bytes']/1024:.1f} KB, "
              f"304s {row['warm']['not_modified']:.0f} | same URLs {row['same_urls']}/20", flush=True)
    json.dump(results, open(os.path.join(os.path.dirname(__file__), "bench_steps_result.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
