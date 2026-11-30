# Bodify baseline backend

Branch `baseline`. Same features and routes as `main`, with the performance work
taken out, so the app's Settings -> Performance screen can measure what that work
is worth. Deployed as its own Railway service with its own Supabase project, in a
different region from the main stack.

## What is removed

| Optimisation in `main` | Baseline |
| --- | --- |
| Signed media URLs reused for 24 h (`services/storage.py`) | signed again on every call, so no cache downstream can hit |
| Tokens verified locally against the JWKS (`core/jwt_verify.py`) | GoTrue `/auth/v1/user` called on every request |
| Plan tree loaded in 4 queries (`services/workout_plan_view.py`) | 4 queries per planned exercise (N+1) |
| Food list ingredient names in 1 query (`endpoints/foods.py`) | 1 query per row of the page |
| Admin analytics cached 5 min (`services/admin_analytics.py`) | computed on every request |
| Avatars 512 px webp, meal photos 1280 px webp | full resolution JPEG q95 |
| FK indexes from `add_fk_indexes_for_set_deletes.sql` | not created (drop them on the baseline DB) |

Kept on purpose, because they are correctness or privacy rather than speed:
ownership checks, row locks, the PR/achievement rules, EXIF/GPS removal from
uploads, PII masking, `pool_pre_ping`.

`Server-Timing` (handler time, SQL time, statement count) is on both builds, so
the app can split each request into network / server / database.

## Deploying

1. New Supabase project in the chosen region. Copy the schema and data from the
   main project as in `CLAUDE.md` §6 ("The database moved to Singapore too"):
   `supabase db dump` (schema, then `--data-only --use-copy`), restored with
   `psql --single-transaction` and `SET session_replication_role = replica`.
   Turn off "Confirm email" (Authentication -> Sign In / Providers -> Email),
   and enable TOTP MFA if the admin console will be used against it.
2. On the new database:
   ```sql
   DROP INDEX IF EXISTS idx_session_sets_planned_set;
   DROP INDEX IF EXISTS idx_personal_records_set;
   DROP INDEX IF EXISTS idx_personal_bests_session_set;
   ```
3. New Railway service from this repo, branch `baseline`, region of choice,
   public domain under Settings -> Networking. Variables:
   `DATABASE_URL` (session pooler, port 5432), `SUPABASE_URL`,
   `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `STORAGE_ENDPOINT`,
   `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, `STORAGE_BUCKET`, and optionally
   `STORAGE_WRITE_*`, `GEMINI_API_KEY`, `GOOGLE_OAUTH_CLIENT_ID`,
   `ADMIN_CORS_ORIGINS`.
4. Put the service's URL into the baseline app's `lib/core/api_config.dart`.
