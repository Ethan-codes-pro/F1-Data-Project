# Migrate from hosted Supabase to local Supabase

This guide moves the F1 data project from a hosted Supabase project to a local Supabase stack running in Docker. It does not change application code. The notebook, the three Python servers, and the ontology app keep reading `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` from `.env`.

Local Supabase is the right local target because this repo does not talk to Postgres directly. The notebook and servers use the Supabase client or PostgREST at `/rest/v1`, and the ingest worker calls the SQL function `claim_next_openf1_job`. A plain Postgres container would not be enough.

## What this repo expects

| Piece | File | Address |
| --- | --- | --- |
| Environment | `.env` at the repo root, copied from `.env.example` | `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` |
| Ingest notebook | `notebooks/openf1_backfill.ipynb` | writes through the service role key |
| Ingest progress | `scripts/ingest_progress.py` | http://127.0.0.1:8765 |
| Race debrief | `scripts/debrief_server.py` | http://127.0.0.1:8766 |
| Ontology, board, news, ask | `scripts/ontology_ask.py` | http://127.0.0.1:8767 |
| Ontology Vite app | `ontology/` | http://127.0.0.1:5173 |
| Schema | `supabase/migrations/20261010120000_openf1_ingestion.sql` then `supabase/migrations/20261017120000_openf1_normalized.sql` | applied to the local database |

The Vite app does not receive Supabase keys. `ontology/vite.config.js` proxies `/ask`, `/overview`, `/board`, `/race`, and `/news` to `http://127.0.0.1:8767`.

Default local Supabase ports, which do not collide with this repo's ports:

| Service | Port |
| --- | --- |
| API gateway, including REST | 54321 |
| Postgres | 54322 |
| Studio | 54323 |
| Mailpit | 54324 |

Use the URL and keys printed by `supabase start` or `supabase status`. Newer CLI versions print a publishable key and a secret key. This project still needs the secret or `service_role` key, because the migrations enable row level security and grant table access only to `service_role`.

## 1. Prerequisites

- Docker, with the Docker daemon running. Docker Compose is included with current Docker Desktop, OrbStack, and Rancher Desktop. On Linux, install the Compose plugin if `docker compose version` fails.
- Supabase CLI. With Node.js 20 or later:

```bash
npm install supabase --save-dev
npx supabase --help
```

Homebrew also works: `brew install supabase/tap/supabase`. The commands below use `npx supabase`. If `supabase` is installed globally, drop the `npx` prefix.

- The existing Python environment from the notebook setup:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

- Node packages for the ontology app, if they are not already installed:

```bash
cd ontology
npm install
cd ..
```

- Enough free disk for the data you plan to load. Catalog and session tables are small. Full `car_data` and `location` telemetry for one or two recent seasons can reach tens of gigabytes. Local Docker has no Supabase plan size cap; the limit is the machine disk.

Stop any notebook kernel or Python server that is still pointed at the hosted project before switching `.env`.

## 2. Start local Supabase

From the repository root:

```bash
npx supabase init
npx supabase start
```

`supabase init` adds local config next to the existing `supabase/migrations` directory. Do not delete those two SQL files.

The first `supabase start` downloads the stack images. When it finishes, it prints the local URLs and keys. You can print them again later:

```bash
npx supabase status
```

Confirm the stack is up:

- Studio: http://127.0.0.1:54323
- API: http://127.0.0.1:54321
- Postgres: `postgresql://postgres:postgres@127.0.0.1:54322/postgres`

`supabase start` is the path that matches this repo, because the CLI reads `supabase/migrations`. A separate docker-compose file is not required. If you already run the official self-hosted Compose stack instead, keep its API on a known port and still apply the two migration files below. Do not point this project at port 54322 and expect the Python servers to work; they need the HTTP API, not only Postgres.

`supabase stop` stops the containers and keeps the local data. `supabase stop --no-backup` deletes the local database.

## 3. Run the existing migrations

On a fresh local database, `supabase start` applies every file in `supabase/migrations` in timestamp order:

1. `20261010120000_openf1_ingestion.sql` creates `openf1_api_responses`, `openf1_ingest_jobs`, `claim_next_openf1_job()`, and `openf1_job_status_counts()`.
2. `20261017120000_openf1_normalized.sql` creates the typed tables, from `openf1_meetings` through `openf1_location`.

Check that both ran:

```bash
npx supabase migration list
```

If the local database was created before those files were present, reapply them:

```bash
npx supabase db reset
```

`db reset` drops local data and reapplies every migration. Use it only on the local stack.

You can also apply the files yourself if you prefer `psql`:

```bash
psql 'postgresql://postgres:postgres@127.0.0.1:54322/postgres' \
  -f supabase/migrations/20261010120000_openf1_ingestion.sql
psql 'postgresql://postgres:postgres@127.0.0.1:54322/postgres' \
  -f supabase/migrations/20261017120000_openf1_normalized.sql
```

The first file is not written with `IF NOT EXISTS`, so run it only once. The second file uses `IF NOT EXISTS` and can be reapplied.

In Studio, open the table editor and confirm `openf1_ingest_jobs`, `openf1_meetings`, and `openf1_laps` exist.

## 4. Point `.env` at the local stack

Keep the current cloud values somewhere private before editing `.env`. Do not commit `.env`.

Set the local API URL and the local secret or service role key printed by `supabase status`:

```bash
SUPABASE_URL=http://127.0.0.1:54321
SUPABASE_SERVICE_ROLE_KEY=<local secret or service_role key>
```

Leave the other variables as they are unless you are also changing them:

- `OPENF1_BASE_URL` can stay `https://api.openf1.org/v1`
- `OPENROUTER_API_KEY` is still required for debrief and ontology questions
- `NEWS_API_KEY` is still required for the news panel on the ontology dashboard

The notebook loads `.env` from the repo root. `scripts/ontology_ask.py` loads the repo-root `.env`. `scripts/debrief_server.py`, `scripts/ingest_progress.py`, and the notebook worker call `load_settings()`, which searches upward from the current directory. Restart every running process after the change. A notebook kernel that already called `load_settings()` will keep the old URL until the kernel restarts.

## 5. Re-run the ingest against local

A new local database is empty. Hosted rows do not move over when you change `.env`. Choose one of these paths.

### Fresh backfill

Open `notebooks/openf1_backfill.ipynb` and run it from the top after the kernel restart.

1. Confirm the connection cell prints the repo root and does not raise the missing-settings error.
2. Leave the normalized-table backfill for later. It copies cached JSON into the typed tables, and a new local cache is empty.
3. In the configure cell, the committed notebook uses:

```python
YEARS = [2025, 2026]
ENDPOINT_TIERS = ["catalog", "session"]
TELEMETRY_WINDOW_MINUTES = 5
```

Add more years if you want them. Leave `telemetry` off until catalog and session jobs finish. The free OpenF1 limit in this notebook is 3 requests/second and 30 requests/minute. Session data takes hours. Telemetry takes days.

4. Run `seed_jobs`, then `start_worker`.
5. Watch progress with the monitor cell, or start `python3 scripts/ingest_progress.py` and open http://127.0.0.1:8765.
6. When session jobs are completed, run the normalized-table cell if any cached JSON has not already been written to the typed tables. The worker writes typed rows as it stores each response, so this cell is mainly a repair step.
7. Add `"telemetry"` to `ENDPOINT_TIERS` only after catalog and session data are present, then seed and start the worker again.

The local job queue starts empty. Failed jobs from the hosted project are not copied over. If a local job fails, fix the cause and call `store.requeue_failed_jobs()` as the notebook stop cell describes.

### Copy existing hosted data

If you want the rows already stored in the cloud, dump the hosted database and restore it into local Postgres. You need the hosted database password from the Supabase dashboard. The service role key is not a Postgres password.

```bash
pg_dump "$HOSTED_DATABASE_URL" \
  --data-only \
  --table=public.openf1_api_responses \
  --table=public.openf1_ingest_jobs \
  --table=public.openf1_meetings \
  --table=public.openf1_sessions \
  --table=public.openf1_drivers \
  --table=public.openf1_championship_drivers \
  --table=public.openf1_championship_teams \
  --table=public.openf1_laps \
  --table=public.openf1_stints \
  --table=public.openf1_pit \
  --table=public.openf1_starting_grid \
  --table=public.openf1_session_result \
  --table=public.openf1_position \
  --table=public.openf1_intervals \
  --table=public.openf1_overtakes \
  --table=public.openf1_race_control \
  --table=public.openf1_weather \
  --table=public.openf1_team_radio \
  --table=public.openf1_car_data \
  --table=public.openf1_location \
  > /tmp/openf1-data.sql

psql 'postgresql://postgres:postgres@127.0.0.1:54322/postgres' -f /tmp/openf1-data.sql
```

Apply the migrations before the restore. After the restore, run the notebook cell that calls `store.backfill_normalized()` if the typed tables are empty but `openf1_api_responses` is not. Then use the notebook only for years or tiers that are still missing.

Do not restore over a local database that already has a partial backfill unless you intend to replace those rows.

## 6. Verify the servers and the ontology app

Start local Supabase first, then the Python servers from the repo root, then Vite.

```bash
npx supabase status
python3 scripts/ingest_progress.py
python3 scripts/debrief_server.py
python3 scripts/ontology_ask.py
```

In another terminal:

```bash
cd ontology
npm run dev
```

Check each surface:

1. http://127.0.0.1:8765 should show ingest job counts. Before any seed, the page can show 0 jobs. After the notebook seeds jobs, completed, pending, failed, and running counts should change.
2. http://127.0.0.1:8766 should list meetings from `openf1_meetings`. An empty dropdown means the local backfill or restore has not loaded meetings yet.
3. http://127.0.0.1:8767/overview and http://127.0.0.1:8767/board?role=fan should return JSON, not a missing-settings error.
4. http://127.0.0.1:5173 should load the season dashboard. The dashboard calls `/overview` on port 8767.
5. http://127.0.0.1:5173/public.html should load the role board and driver picker. It calls `/board` and `/ask` through the Vite proxy.
6. Asking a question still needs `OPENROUTER_API_KEY`. A missing OpenRouter key is separate from the Supabase move.
7. News on the dashboard still needs `NEWS_API_KEY`.

If a page says `SUPABASE_URL` or `SUPABASE_SERVICE_ROLE_KEY` is missing, the process was started before `.env` was saved, or it was started from a shell that cannot see the repo-root `.env`. Restart that process from the repo root.

If PostgREST returns a permission error, the key in `.env` is the publishable key. Replace it with the local secret or service role key.

## 7. Roll back to hosted Supabase

1. Stop the notebook worker, the three Python servers, and Vite.
2. Put the hosted project URL and hosted service role key back into `.env`.
3. Restart the notebook kernel and the servers. They will read and write the hosted project again.
4. Leave the local stack running if you may return to it, or stop it with `npx supabase stop`. Stopping without `--no-backup` keeps the local data.
5. Do not run `npx supabase db reset` or `npx supabase stop --no-backup` unless you intend to erase the local database.

The hosted project is unchanged by this migration unless you deleted or edited it yourself. Switching `.env` back is enough for the notebook, the three local servers, and the ontology app to use the cloud project again.
