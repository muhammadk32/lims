import os
import re
import sys
from jinja2 import Environment

ROOT = r'D:\lims\lab_management_system'
SKIP = {'venv', 'site-packages', 'node_modules', '__pycache__', '_backup',
        '.git', 'logs', 'instance', 'static', 'migrations', 'scripts', 'tests'}
OUT = os.path.join(ROOT, '_mcode_clarify.txt')

lines_out = []


def add(s=''):
    lines_out.append(str(s))


def read(rel):
    p = os.path.join(ROOT, rel)
    try:
        return open(p, encoding='utf-8').read()
    except Exception as e:
        return '<<could not read %s: %s>>' % (rel, e)


# ---- 1. Jinja parse check across every template -------------------------
add('=== 1. JINJA PARSE CHECK (all templates) ===')
env = Environment()
total = 0
bad = 0
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP]
    for fn in filenames:
        if not fn.endswith('.html'):
            continue
        p = os.path.join(dirpath, fn)
        total += 1
        try:
            env.parse(open(p, encoding='utf-8').read())
        except Exception as e:
            bad += 1
            add('FAIL %s' % os.path.relpath(p, ROOT))
            add('     %s: %s' % (type(e).__name__, e))
add('--- checked %d templates, %d failed ---' % (total, bad))
add()

# ---- 2. report.html header region, numbered ------------------------------
add('=== 2. modules/results/templates/results/report.html  lines 285-335 ===')
tgt = os.path.join(ROOT, 'modules', 'results', 'templates', 'results', 'report.html')
try:
    src = open(tgt, encoding='utf-8').read().splitlines()
    for i in range(285, min(336, len(src) + 1)):
        add('%4d: %s' % (i, src[i - 1]))
except Exception as e:
    add('could not read: %s' % e)
add()

# ---- 3. app.py -----------------------------------------------------------
add('=== 3. app.py ===')
add(read('app.py'))
add()

# ---- 4. branding-ish fields in models ------------------------------------
add('=== 4. branding fields in models.py ===')
pat = re.compile(r'header_style|primary_color|logo_url|license_no|lab_name|tagline'
                 r'|class\s+\w*Branding', re.I)
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP]
    for fn in filenames:
        if fn != 'models.py':
            continue
        p = os.path.join(dirpath, fn)
        try:
            fh = open(p, encoding='utf-8')
        except Exception:
            continue
        for n, line in enumerate(fh.read().splitlines(), 1):
            if pat.search(line):
                add('%s:%d: %s' % (os.path.relpath(p, ROOT), n, line.strip()))
add()

# ---- 5. css includes in base layout --------------------------------------
add('=== 5. templates/base.html css includes ===')
for n, line in enumerate(read(os.path.join('templates', 'base.html')).splitlines(), 1):
    if '.css' in line:
        add('%4d: %s' % (n, line.strip()))
add()

# ---- 6. route locations --------------------------------------------------
add('=== 6. views.py locations ===')
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP]
    for fn in filenames:
        if fn == 'views.py':
            add(os.path.relpath(os.path.join(dirpath, fn), ROOT))
add()

# ---- 7. branding settings page -------------------------------------------
add('=== 7. templates/settings/branding.html ===')
add(read(os.path.join('templates', 'settings', 'branding.html')))

with open(OUT, 'w', encoding='utf-8') as fh:
    fh.write('\n'.join(lines_out))

print('written : %s' % OUT)
print('templates checked: %d, failed: %d' % (total, bad))
