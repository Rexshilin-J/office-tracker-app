# OfficeTracker — Admin Dashboard & Expense API update

This package is based on the uploaded `mobile.zip` and `backend(1).zip` source trees.

## What changed

### Flutter
- `mobile/lib/features/admin/dashboard_tab.dart`: replaced the crowded dashboard with compact real-data KPI cards, a weekly attendance chart, task-status donut, active timer list and recent activity list.
- `mobile/lib/features/admin/admin_home.dart`: desktop now uses a left navigation rail/sidebar; narrow screens keep bottom navigation.
- `mobile/lib/features/admin/expenses_tab.dart`: adds separate Expense Dashboard, All Expenses, Categories, Approvals and Reports tabs; approval actions call the new backend review API. Existing ledger CRUD is retained.

### Django
- `backend/apps/reports/views.py`: dashboard response now includes seven-day attendance, recent activity and the signed-in user's display name. Existing response keys are retained.
- `backend/apps/expenses/models.py`: added receipt fields and immutable expense-claim review history.
- `backend/apps/expenses/serializers.py`: exposes receipt fields and validates uploaded receipt type/size.
- `backend/apps/expenses/views.py` and `urls.py`: added admin claim queue, approve/reject with required rejection reason, approval history, category list and CSV/XLSX/PDF export endpoints. Existing expense and employee-owned claim endpoints remain.
- `backend/apps/expenses/migrations/0003_expense_receipt_claim_receipt_review.py`: schema migration.
- `backend/config/settings.py`, `config/urls.py`: development media serving and 5 MB upload limits.
- `backend/requirements.txt`: added `openpyxl` and `reportlab` for XLSX/PDF exports.

## Apply the update

1. Back up your existing project folders first.
2. Copy the updated `mobile/lib` files into your Flutter project, preserving other files.
3. Copy the updated `backend/apps`, `backend/config`, and `backend/requirements.txt` files into your Django project. Do not overwrite your `.env` or production database.
4. In the backend virtual environment run:

   ```bash
   pip install -r requirements.txt
   python manage.py migrate
   python manage.py check
   ```

5. Start Django and Flutter as usual. For local Flutter Web:

   ```bash
   flutter run -d edge --dart-define=API_URL=http://127.0.0.1:8000
   ```

## New expense endpoints

- `GET /api/expenses/admin/claims/` — admin approval queue; optional `status`, `category`, `employee`, `from`, `to`, `q` filters.
- `POST /api/expenses/admin/claims/<id>/review/` — JSON `{ "status": "APPROVED" }` or `{ "status": "REJECTED", "note": "reason" }`.
- `GET /api/expenses/admin/claims/<id>/history/` — approval history.
- `GET /api/expenses/categories/` — configured category choices.
- `GET /api/expenses/export/?format=csv|xlsx|pdf` — filtered expense export; accepts the same expense filters as the list endpoint.
- `GET /api/expenses/summary/` — now also returns pending/approved/rejected claim amounts and counts.

Employee claim endpoints remain owner-scoped: `/api/expenses/claims/` and `/api/expenses/claims/<id>/`.

## Important notes

- The company expense ledger (`Expense`) remains separate from employee reimbursement claims (`ExpenseClaim`). Pending/rejected claims are not added to the company ledger total.
- The dashboard chart and activity feed use existing attendance/task records; they do not use placeholder values.
- Receipt upload accepts PDF/JPG/PNG/WEBP up to 5 MB. Configure a persistent media-storage service for production deployments; local Django media serving is enabled only when `DEBUG=True`.
- The Categories screen currently reflects the configured category choices (it is not yet a dynamic category editor). The Reports screen shows live totals and documents the export API; the export endpoint supports CSV/XLSX/PDF, but a browser file-download action has not been wired into Flutter. Receipt upload fields and server-side validation are available; the existing Flutter expense form still needs a receipt-picker control.

The source environment available here did not contain Flutter/Dart or Django installed, so `flutter analyze`, Django system checks, migrations against your database and browser/device runtime tests could not be executed in this workspace. Python syntax compilation passed. Run the commands above locally before deploying.
