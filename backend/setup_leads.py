"""Run from the backend folder:  python setup_leads.py
Adds 'leads' to INSTALLED_APPS and the /api/leads/ route. Makes .bak copies first.
Safe to run twice."""
import re
import shutil
import sys
from pathlib import Path

SETTINGS = Path('config/settings.py')
URLS = Path('config/urls.py')

for f in (SETTINGS, URLS):
    if not f.exists():
        sys.exit(f'{f} not found. Run this from the backend folder (where manage.py is).')

# ---------------------------------------------------------------- settings
s = SETTINGS.read_text(encoding='utf-8')
if re.search(r"""['"]leads['"]""", s):
    print('settings.py: leads already in INSTALLED_APPS')
else:
    m = re.search(r'INSTALLED_APPS\s*=\s*\[', s)
    if not m:
        sys.exit("Could not find INSTALLED_APPS in settings.py. Add 'leads', to it by hand.")
    end = s.index(']', m.end())
    body = s[m.end():end]
    indent = '    '
    mi = re.search(r'\n([ \t]+)\S', body)
    if mi:
        indent = mi.group(1)
    tail = body.rstrip()
    if tail and not tail.endswith(',') and not tail.endswith('['):
        tail += ','
    new_body = tail + f"\n{indent}'leads',\n"
    shutil.copy(SETTINGS, SETTINGS.with_suffix('.py.bak'))
    s = s[:m.end()] + new_body + s[end:]
    SETTINGS.write_text(s, encoding='utf-8')
    print("settings.py: added 'leads' to INSTALLED_APPS")

# -------------------------------------------------------------------- urls
u = URLS.read_text(encoding='utf-8')
changed = False
if 'leads.urls' in u:
    print('urls.py: leads route already present')
else:
    m = re.search(r'urlpatterns\s*=\s*\[', u)
    if not m:
        sys.exit("Could not find urlpatterns in urls.py. Add path('api/leads/', include('leads.urls')) by hand.")
    mi = re.search(r'\n([ \t]+)\S', u[m.end():])
    indent = mi.group(1) if mi else '    '
    shutil.copy(URLS, URLS.with_suffix('.py.bak'))
    u = u[:m.end()] + f"\n{indent}path('api/leads/', include('leads.urls'))," + u[m.end():]
    changed = True

imp = re.search(r'^from django\.urls import ([^\n]+)$', u, re.M)
if imp and not re.search(r'\binclude\b', imp.group(1)):
    u = u.replace(imp.group(0), imp.group(0).rstrip() + ', include', 1)
    changed = True
elif not imp:
    u = 'from django.urls import include, path\n' + u
    changed = True
if changed:
    URLS.write_text(u, encoding='utf-8')
    print("urls.py: added path('api/leads/', include('leads.urls'))")
print('Done. Next: python manage.py makemigrations leads expenses && python manage.py migrate')