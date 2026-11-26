# Lead -> Client conversion: install steps

## Backend (Django)
1. Copy the `backend/leads/` folder into your `backend/` folder (next to `config/`, `clients/`, `projects/`).
2. `config/settings.py` -> add `'leads'` to `INSTALLED_APPS`.
   If your Client / Project models are not `clients.Client` / `projects.Project`, also add:
   `LEADS_CLIENT_MODEL = 'yourapp.Client'` and `LEADS_PROJECT_MODEL = 'yourapp.Project'`
3. `config/urls.py` -> add `path('api/leads/', include('leads.urls')),`
4. Run:
   python manage.py makemigrations leads
   python manage.py migrate
   python manage.py test leads      (optional; see notes)

## Mobile (Flutter)
Copy everything inside `mobile/lib/` over your `mobile/lib/` (same paths). Files:
- core/api.dart                       (ApiException now keeps the error body)
- shared/ui.dart                      (dropdown "+ Add new" support)
- features/admin/admin_home.dart      (new Leads tab)
- features/admin/leads_tab.dart, lead_detail.dart, lead_convert.dart,
  lead_common.dart, client_detail.dart  (new)
- features/admin/people_tab.dart, dashboard_tab.dart (earlier changes)
Needs Flutter 3.32+ (uses RadioGroup).

## Who can do what
- View / add / edit leads: SUPER_ADMIN, HR, MANAGER (change in leads/permissions.py or LEADS_ROLES)
- Convert a lead: SUPER_ADMIN only (LEADS_CONVERT_ROLES)
