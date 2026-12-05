# OfficeTracker – Expense module upgrade

Copy the files in `backend/` and `mobile/` over your repo (same relative paths).
Nothing outside the Expense module was changed except: `config/settings.py` (private storage + upload limits),
`config/urls.py` (public `/media/` no longer serves receipts), `requirements.txt`, `.gitignore`,
`mobile/pubspec.yaml` (+`file_picker`, `url_launcher`) and `mobile/lib/core/api.dart` (+ one additive `upload()` method).

## Deploy
1. `pip install -r requirements.txt` (adds pillow, pypdf, pytesseract)
2. `python manage.py migrate`  – 0005 is additive schema; 0006 seeds your 10 categories, **copies** legacy receipts into the
   private store (originals untouched) and backfills claim decisions into the audit log. Re-runnable.
3. `flutter pub get`
4. **Document storage**: set `PRIVATE_MEDIA_ROOT` to a *persistent* disk. Render's default disk is wiped on every deploy.
   (Or point `STORAGES["expense_docs"]` at S3-compatible storage – no other code change.)
5. **OCR on photos/scans** needs the `tesseract-ocr` binary on the server. Without it the app says so and the user types the
   details; PDFs with a text layer work without it.
6. **Recurring expenses** are created when an admin opens the dashboard, and by `python manage.py run_recurring_expenses`
   (safe to schedule daily). Each scheduled date is only ever generated once.
7. Rotate the Supabase DB password: `backend/.env` with the live `DATABASE_URL` was inside the zip you shared.

## Removed
Categories tab · gradient hero · duplicate trend/category cards in All Expenses · oversized KPI cards · public receipt URLs.

## New / changed API (all under /api/expenses/, admin = `manage_expenses`)
| Endpoint | Purpose |
|---|---|
| `GET /` | unchanged plain list; add `?page=&page_size=&ordering=&q=&category=&project=&from=&to=&min_amount=&max_amount=&payment_method=&has_document=&missing_invoice=` (paginated reply includes `total_amount`) |
| `POST/PATCH /` | + vendor, invoice no/date, GSTIN (checksum-validated), taxable, CGST/SGST/IGST (GST rules enforced); 409 on duplicate invoice unless `allow_duplicate` |
| `documents/` (GET/POST), `documents/<id>/` (GET/PATCH replace·link·retype/DELETE), `documents/<id>/file/` | private document store; JPG PNG PDF XLS XLSX CSV, 10 MB, magic-byte validated, SHA-256 duplicate detection |
| `documents/zip/?ids=` / `?document_ids=` | ZIP export + manifest.csv |
| `documents/extract/`, `documents/<id>/extract/` | invoice OCR → suggested fields, warnings, duplicates |
| `check-duplicate/` | live duplicate check |
| `claims/<id>/documents/` | staff attach evidence to **own pending** claim |
| `categories/` `categories/<id>/` | category CRUD (key immutable, "Other" protected, in-use → deactivate) |
| `budgets/` `budgets/<id>/` | project budgets (upsert) with OK/WARNING/OVER status |
| `recurring/` `recurring/<id>/` `recurring/run/` | recurring expenses |
| `alerts/` | missing invoices, budget warnings, duplicate invoices, recurring due |
| `audit/`, filters + pagination | append-only history of every expense activity |
| `link/` | short-lived (5 min), user- and path-bound signed download links |
| `summary/` | all old keys kept; adds `by_project`, `missing_invoice_count`, `budget_alert_count`, … |

## Security notes
* Files live outside `MEDIA_ROOT`, random names, served only via authenticated views with `nosniff`, `no-store`, sandbox CSP.
  Staff get a 404 (not 403) for anything that isn't their own claim's document.
* Signed links re-check the user's role on every request, so revoking admin access works immediately.
* CSV/XLSX export neutralises formula injection.
* **Fixed pre-existing bug**: `GET /export/?format=csv|xlsx|pdf` returned 404 (DRF treats `?format=` as a renderer override).

## Known limits
* Flutter code **has not been compiled or run** (no Flutter SDK in my sandbox). It passed bracket/identifier checks and reuses
  APIs your code already uses, but expect to fix a few analyzer errors on first `flutter run`.
* OCR is heuristic: results are suggestions the user must confirm. GSTINs with OCR slips (O/0, I/1…) are auto-repaired only when
  the check digit then validates.
* Budgets count ledger expenses only (not staff claims). Approving a claim still does not create a ledger entry (existing behaviour).
* "Create expense from a stored document" and a Documents-tab OCR button are not built; OCR is in the expense form ("Scan invoice").
* The employee claim form does not yet have an attach-files button (the API for it is ready).
