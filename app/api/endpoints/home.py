"""`GET /home` - everything the home screen draws, in one round trip.

The home screen used to make four requests on open: the profile, the latest
weigh-in, the activity grid and the recent workouts. Each paid the network to
Railway and the token check on its own; together they are one request, and the
four answers are exactly what the four routes return, so the app hands each
one to the widget that used to fetch it.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.api.dependencies import CurrentUserDep, DbSession
from app.api.endpoints.body_metrics import get_latest_body_metric
from app.api.endpoints.profile import get_profile
from app.api.endpoints.progress import get_recent_activity
from app.api.endpoints.workout_sessions import get_workout_history
from app.schemas.body_metrics import BodyMetricRead
from app.schemas.profile import ProfileRead
from app.schemas.progress import ActivityDayRead
from app.schemas.workout_sessions import WorkoutHistoryResponse

router = APIRouter(tags=["home"])


class HomeRead(BaseModel):
    profile: ProfileRead
    latest_metric: BodyMetricRead | None
    activity: list[ActivityDayRead]
    history: WorkoutHistoryResponse


@router.get("/home", response_model=HomeRead)
def get_home(
    current_user: CurrentUserDep,
    db: DbSession,
    activity_days: int = Query(default=182, ge=1, le=366),
    history_from: date | None = Query(None),
    history_to: date | None = Query(None),
    history_limit: int = Query(50, ge=1, le=200),
) -> HomeRead:
    try:
        latest = get_latest_body_metric(current_user, db)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        latest = None
    return HomeRead(
        profile=get_profile(current_user, db),
        latest_metric=latest,
        activity=get_recent_activity(current_user, db, activity_days),
        history=get_workout_history(
            current_user, db, history_from, history_to, history_limit
        ),
    )
