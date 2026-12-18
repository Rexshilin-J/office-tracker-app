# OfficeTracker – Speed fixes + Client (customer) login

Copy the files in this zip over your repo (same relative paths), exactly like the earlier Expense upgrade.

## Deploy
1. `python manage.py migrate` – adds **one** table (`clients_clientaccount`). Nothing existing is altered.
2. Push; Render picks up the new `startCommand` from `render.yaml`
   (**if you created the service by hand, not from the Blueprint, set the Start Command in the Render dashboard to:**
   `gunicorn config.wsgi:application --workers 2 --threads 4 --timeout 120 --keep-alive 5`).
3. Rebuild the app (`flutter pub get` is not needed – no new packages).
4. Optional env vars on Render: `PASSWORD_HASH_ITERATIONS` (default 600000), `DB_CONN_MAX_AGE` (default 300).

## Why the app was slow, and what changed
| Cause found in the code | Fix |
|---|---|
| Admin dashboard ran **27 DB queries** per call (and refreshed every 8 s) | Now **10**; same JSON |
| Every API call spent 2 queries on auth (token, then profile) | 1 query (`apps/accounts/authentication.py`) |
| Screens polled every 8–30 s with no limit; a slow reply caused overlapping requests, and polling continued in the background / behind other screens | `LivePolling` (shared/ui.dart): never overlaps, pauses in background and when hidden, refreshes on resume, default 8 s → 15 s |
| App start waited for `/api/auth/me/` before showing anything (30–60 s if Render was asleep) | App opens at once from the saved login; token is checked in the background. A health ping wakes the server while the login screen is showing |
| Test-issue list downloaded every screenshot (base64, up to 2 MB each) just to compute `has_screenshot` | Column is not read for lists; the database computes the flag |
| Project list counted tasks × issues × members through JOINs (rows multiply) | Independent sub-queries; no DISTINCT |
| Client screen downloaded *all* projects and filtered on the phone; 3 requests one after another | `GET /api/projects/?client=<id>`; all requests in parallel |
| Login: up to 4 lookups + 1.5 M password-hash rounds (≈0.3 s on a fast CPU, seconds on Render's small one) | 1 lookup, 600 k rounds (OWASP minimum for PBKDF2-SHA256). Existing passwords keep working and are re-hashed on next login |
| gunicorn default = 1 worker, 1 request at a time | 2 workers × 4 threads |
| JSON sent uncompressed; DB connection re-opened every 60 s | gzip; connection kept 5 min |

Measured on a test database (queries per request, before → after): dashboard 27 → 10, login 4 → 3, every other
authenticated call −1. All 91 sampled API responses were compared before/after and are identical apart from the
intended additions (`client_portal` capability, `logins_count`).

**Order of the project list:** it used to come back in no defined order (the old aggregate query dropped the model's
ordering). It is now newest-first, as `Project.Meta.ordering` always said.

### What code cannot fix (please check in Render / Supabase)
* **Region.** Your database is Supabase **ap-northeast-1 (Tokyo)**. Every query is a network round trip to Japan.
  Put Render and Supabase in the **same region** (for India: both Singapore). This is probably the biggest single gain left.
* **Plan.** On Render's free plan the service sleeps after ~15 min idle and the first request takes 30–60 s.
  A paid instance, or an uptime pinger hitting `/api/health/` every 5 min, avoids it.

## Client login
* A Super Admin opens **People → Clients → (client) → Client login → Add login**: username + password (+ optional email).
  One company can have several logins. Reset password / disable / delete from the same card.
  Changing the password or disabling a login signs it out everywhere. Disabling the company blocks its logins too.
* The client signs in on the **same login screen** and lands on a read-only portal: their company's projects, progress %,
  status, deadline, project manager, and each project's task list with status.
  **Not shown to clients:** who a task is assigned to, task descriptions, tracked hours, team members, test issues,
  expenses, attendance, other clients. (Easy to change in `apps/clients/portal.py`.)
* **Security model:** a client token is *deny-by-default*. `apps/accounts/authentication.py` rejects (403) every URL
  except `/api/auth/me/`, `/api/auth/logout/` and `/api/client-portal/…`, even if some view forgot to check the role.
  A new endpoint is closed to clients unless you add it to `CLIENT_ALLOWED_PREFIXES`.
  Client logins are excluded from the staff directory, dashboard headcounts, project teams and announcements.
  A client login name can't equal any username or Employee ID (so nobody is locked out of the "Employee ID" login).
  Deleting a client company deletes its logins.
* API: `GET/POST /api/clients/<id>/logins/`, `PATCH/DELETE /api/clients/<id>/logins/<user_id>/` (Super Admin),
  `GET /api/client-portal/overview/`, `GET /api/client-portal/projects/<id>/` (client).

## Tests
`python manage.py test` → 305 tests, all passing (32 new: client isolation, logins, query-count guards, hasher upgrade, leads token auth).

## Known limits / things I could not do
* **Merge, don't overwrite, the Flutter files** `core/api.dart`, `core/session.dart`, `main.dart`, `shared/ui.dart`,
  `features/admin/client_detail.dart` if your local app is newer than the zip you sent me (a screenshot shows a
  "Backend Connection" dialog that is not in that zip). The backend files are safe to copy.
* **The Flutter code has not been compiled or run** (no Flutter SDK in my sandbox). It is bracket-checked and uses only
  helpers that already exist in your code, but expect to fix a few analyzer messages on the first `flutter run`.
* Test run used SQLite; I could not run against your Supabase Postgres.
* **Leads API was unusable for everyone (FIXED in this zip).** `leads` read `request.user.role` (no such field) and its view had no token auth, so the app got "Authentication credentials were not provided". Now uses `get_role()` + `TokenAuthentication`; the 17 failing leads tests are fixed too.
* Security reminder: `backend/.env` with the live Supabase `DATABASE_URL` is inside the zip you shared. Rotate that password.
