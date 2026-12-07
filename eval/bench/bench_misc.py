"""Against the deployed backend (Railway, Singapore):
  1. GET / (no DB) vs GET /health, median of 10
  2. one list screen's pictures: thumbnail vs icon bytes (first 20 exercises)
  3. ticking a food the way the baseline app did: write, then reload the day
Read/write only on the bench account."""
import json
import statistics
import sys
import time
from datetime import date

import httpx

API = "https://bodifybackend-production.up.railway.app"
acc = json.load(open(sys.argv[1]))


def med(f, n=10):
    out = []
    for _ in range(n):
        t = time.perf_counter()
        f()
        out.append((time.perf_counter() - t) * 1000)
    return statistics.median(out)


with httpx.Client(timeout=60, http2=False) as c:
    c.get(API + "/")
    if "--tick-only" not in sys.argv:
      print(f"GET /        {med(lambda: c.get(API + '/')):.0f} ms")
    print(f"GET /health  {med(lambda: c.get(API + '/api/v1/health')):.0f} ms")

    tok = c.post(API + "/api/v1/auth/login", json={"email": acc["email"], "password": acc["password"]}).json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}

    items = c.get(API + "/api/v1/exercises?page=1&limit=20&language=vi", headers=H).json()["items"]
    thumb = icon = 0
    n_t = n_i = 0
    for it in items:
        if it.get("thumbnail_url"):
            thumb += len(c.get(it["thumbnail_url"]).content); n_t += 1
        if it.get("icon_url"):
            icon += len(c.get(it["icon_url"]).content); n_i += 1
    print(f"list pictures: thumbnails {n_t} = {thumb/1024:.0f} KB, icons {n_i} = {icon/1024:.0f} KB")

    today = str(date.today())
    meals = c.get(API + f"/api/v1/meals?date={today}", headers=H).json()
    item = next(i for m in (meals["meals"] if isinstance(meals, dict) else meals) for i in m["items"])
    iid = item["item_id"] if "item_id" in item else item["meal_item_id"]
    writes, reloads = [], []
    for k in range(10):
        t = time.perf_counter()
        r = c.put(API + f"/api/v1/meal-items/{iid}", json={"quantity": 2 if k % 2 == 0 else 1, "unit": item["unit"]}, headers=H)
        t1 = time.perf_counter()
        c.get(API + f"/api/v1/meals?date={today}", headers=H)
        t2 = time.perf_counter()
        if r.status_code >= 400:
            print("status", r.status_code, r.text[:200]); break
        writes.append((t1 - t) * 1000); reloads.append((t2 - t1) * 1000)
    if writes:
        w, rl = statistics.median(writes), statistics.median(reloads)
        print(f"edit food: write {w:.0f} ms + reload day {rl:.0f} ms = {w + rl:.0f} ms")
