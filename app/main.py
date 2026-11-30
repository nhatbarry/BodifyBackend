from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.core.config import settings
from app.core.etag import ETagMiddleware
from app.core.server_timing import ServerTimingMiddleware
from app.api.endpoints import (
    admin_analytics,
    admin_catalog,
    admin_exercises,
    admin_foods,
    admin_mfa,
    admin_roles,
    admin_users,
    ai_coach,
    auth,
    body_metrics,
    equipment,
    exercises,
    foods,
    health,
    home,
    health_data,
    meals,
    muscle_groups,
    nutrition,
    profile,
    schedules,
    session_sets,
    workout_days,
    workout_exercise_sets,
    workout_exercises,
    workout_plans,
    progress,
    workout_sessions,
)

API_V1_PREFIX = "/api/v1"

app = FastAPI(
    title="Bodify API",
    version="1.0.0",
)

# Innermost first. ETag sees the plain body; GZip then compresses it (JSON
# lists shrink 70-85%, the largest cost on a phone connection).
app.add_middleware(ETagMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Only the admin console runs in a browser. Bearer tokens, no cookies, so no
# credentials mode: an origin outside the list simply cannot read responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.admin_cors_origin_list,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600,
)
# Handler time, SQL time and statement count, read by the app's performance screen.
app.add_middleware(ServerTimingMiddleware)

app.include_router(health.router, prefix=API_V1_PREFIX)
# The home screen's four reads in one request.
app.include_router(home.router, prefix=API_V1_PREFIX)
app.include_router(auth.router, prefix=API_V1_PREFIX)
app.include_router(profile.router, prefix=API_V1_PREFIX)
app.include_router(body_metrics.router, prefix=API_V1_PREFIX)
app.include_router(exercises.router, prefix=API_V1_PREFIX)
app.include_router(muscle_groups.router, prefix=API_V1_PREFIX)
app.include_router(equipment.router, prefix=API_V1_PREFIX)

# Phase 2 - workout planning. workout_plans owns both /workout-plans and the
# nested /workout-plans/{id}/days routes, so it carries no router prefix.
app.include_router(workout_plans.router, prefix=API_V1_PREFIX)
app.include_router(workout_days.router, prefix=API_V1_PREFIX)
app.include_router(workout_exercises.router, prefix=API_V1_PREFIX)
app.include_router(workout_exercise_sets.router, prefix=API_V1_PREFIX)
app.include_router(schedules.router, prefix=API_V1_PREFIX)

# Phase 3 - what was actually performed. workout_sessions owns /workout-history
# too, and session_sets owns both /session-exercises/{id}/sets and
# /session-sets/{id}, so neither carries a router prefix.
app.include_router(workout_sessions.router, prefix=API_V1_PREFIX)
app.include_router(session_sets.router, prefix=API_V1_PREFIX)

# Phase 4: what the record adds up to.
app.include_router(progress.router, prefix=API_V1_PREFIX)

# Phase 6: the AI coach. The model is called from here, never from the app -
# the key lives in this server's environment and the conversation history is
# read from the database rather than taken from the request.
app.include_router(ai_coach.router, prefix=API_V1_PREFIX)

# Phase 7: the food catalog and the diary logged against it. meals owns
# both /meal-items and /meals, and nutrition owns /nutrition-targets and
# /nutrition/summary, so neither carries a router prefix.
app.include_router(foods.router, prefix=API_V1_PREFIX)
app.include_router(meals.router, prefix=API_V1_PREFIX)
app.include_router(health_data.router, prefix=API_V1_PREFIX)
app.include_router(nutrition.router, prefix=API_V1_PREFIX)

# Admin dashboard: analytics and operating costs, admin role only.
app.include_router(admin_analytics.router, prefix=API_V1_PREFIX)
# Its second factor: a code from an authenticator app, required by every
# other admin route.
app.include_router(admin_mfa.router, prefix=API_V1_PREFIX)
# Catalog maintenance and accounts. Every route requires an admin at aal2.
app.include_router(admin_catalog.router, prefix=API_V1_PREFIX)
app.include_router(admin_exercises.router, prefix=API_V1_PREFIX)
app.include_router(admin_foods.router, prefix=API_V1_PREFIX)
app.include_router(admin_users.router, prefix=API_V1_PREFIX)
# Roles and permissions: the caller's own (/admin/me), and for superadmins the rest.
app.include_router(admin_roles.router, prefix=API_V1_PREFIX)


@app.get("/")
def read_root():
    return {"message": "Welcome to the Bodify API!"}
