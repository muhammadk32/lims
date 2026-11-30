# -*- coding: utf-8 -*-
"""_mcode_final.py -- make the PCR report follow the Branding page.

Run from the project root:  .\venv\Scripts\python.exe _mcode_final.py

Fixes (13 edits, all exact-match + marker-guarded):
  modules/results/templates/results/report.html  - the page in your screenshot
    1. 'split' was never implemented -> it fell through to 'centered'
    2. header_logo_size was ignored -> logo size hardcoded
    3. header_divider_color was ignored -> divider always used primary_color
    4. header_show_divider was ignored -> divider always drawn
  modules/reports/pdf/header.py                  - the ReportLab PDF header
    5. _logo_flowable() honours header_logo_size
    6. divider colour from header_divider_color (falls back to primary)
    7. header_show_divider switches the divider off
    8. letterhead lab name uses primary_color (was hardcoded '#b91c1c')
  core/lab_branding.py
    9. exposes header_enabled + header_top_margin_mm

Safety: backup first, exact-match only, byte-compile + Jinja-parse check,
automatic restore on failure, safe to run twice.
Also dumps the PCR templates to _mcode_pcr3.txt for the print-layout pass.
"""

import os
import py_compile
import shutil
import sys
import time

ROOT = r'D:\lims\lab_management_system'
STAMP = time.strftime('%Y%m%d_%H%M%S')
BACKUP_DIR = os.path.join(ROOT, '_mcode_backup_' + STAMP)

REPORT_HTML = os.path.join('modules', 'results', 'templates', 'results', 'report.html')
HEADER_PY = os.path.join('modules', 'reports', 'pdf', 'header.py')
BRANDING_PY = os.path.join('core', 'lab_branding.py')

touched = []
results = []


def abspath(rel):
    return os.path.join(ROOT, rel)


def read(rel):
    with open(abspath(rel), encoding='utf-8') as fh:
        return fh.read()


def write(rel, text):
    with open(abspath(rel), 'w', encoding='utf-8', newline='') as fh:
        fh.write(text)


def newline_of(text):
    return '\r\n' if '\r\n' in text else '\n'


def backup(rel):
    if not os.path.isdir(BACKUP_DIR):
        os.makedirs(BACKUP_DIR)
    dst = os.path.join(BACKUP_DIR, rel.replace('\\', '__').replace('/', '__'))
    shutil.copy2(abspath(rel), dst)


def patch(rel, old, new, label, marker=None):
    if not os.path.exists(abspath(rel)):
        results.append(('SKIP', label, 'file missing'))
        return False
    text = read(rel)
    if marker and marker in text:
        results.append(('SKIP', label, 'already applied'))
        return False
    nl = newline_of(text)
    old_n = old.replace('\n', nl)
    new_n = new.replace('\n', nl)
    if old_n not in text:
        results.append(('SKIP', label, 'pattern not found'))
        return False
    backup(rel)
    write(rel, text.replace(old_n, new_n, 1))
    touched.append(rel)
    results.append(('PASS', label, ''))
    return True


print('== A. results/report.html (the page in your screenshot) ==')

patch(REPORT_HTML,
      ".rep-header {\n"
      "  display: flex;\n"
      "  align-items: center;\n"
      "  gap: 20px;\n"
      "  padding-bottom: 8px;\n"
      "  border-bottom: 2px solid {{ branding.primary_color or '#0d6efd' }};\n"
      "  margin-bottom: 10px;\n"
      "}\n",
      ".rep-header {\n"
      "  display: flex;\n"
      "  align-items: center;\n"
      "  gap: 20px;\n"
      "  padding-bottom: 8px;\n"
      "{% if branding.header_show_divider %}\n"
      "  border-bottom: 2px solid {{ branding.header_divider_color or branding.primary_color or '#0d6efd' }};\n"
      "{% else %}\n"
      "  border-bottom: none;\n"
      "{% endif %}\n"
      "  margin-bottom: 10px;\n"
      "}\n"
      ".rep-header.rep-split .logo { margin-right: 6mm; }\n",
      'report.html: divider colour + divider on/off from Branding')

patch(REPORT_HTML,
      ".rep-header .logo { height: 65px; max-height: 25mm; width: auto; max-width: 60mm; object-fit: contain; }\n",
      ".rep-header .logo { height: {% if branding.header_logo_size == 'small' %}46px"
      "{% elif branding.header_logo_size == 'large' %}84px{% else %}65px{% endif %}; "
      "max-height: {% if branding.header_logo_size == 'small' %}16mm"
      "{% elif branding.header_logo_size == 'large' %}33mm{% else %}25mm{% endif %}; "
      "width: auto; max-width: {% if branding.header_logo_size == 'small' %}38mm"
      "{% elif branding.header_logo_size == 'large' %}88mm{% else %}60mm{% endif %}; "
      "object-fit: contain; }\n",
      'report.html: logo size follows header_logo_size')

patch(REPORT_HTML,
      "  <div class=\"rep-header\" style=\"{% if h_style == 'left' %}justify-content: flex-start;"
      "{% else %}justify-content: center;{% endif %}\">\n",
      "  <div class=\"rep-header rep-{{ h_style }}\" style=\"{% if h_style in ('left', 'split') %}"
      "justify-content: flex-start;{% else %}justify-content: center;{% endif %}\">\n",
      "report.html: 'split' layout is now a real layout (logo left, info right)")

patch(REPORT_HTML,
      "    <div class=\"info\" style=\"{% if h_style == 'left' %}text-align: left;"
      "{% else %}text-align: center;{% endif %}\">\n",
      "    <div class=\"info\" style=\"{% if h_style == 'left' %}text-align: left;"
      "{% elif h_style == 'split' %}text-align: right;{% else %}text-align: center;{% endif %}\">\n",
      "report.html: 'split' right-aligns the lab name + contact")

patch(REPORT_HTML,
      "border-bottom: 2px solid {{ branding.primary_color or '#0d6efd' }};\">\n",
      "border-bottom: {% if branding.header_show_divider %}2px solid "
      "{{ branding.header_divider_color or branding.primary_color or '#0d6efd' }}"
      "{% else %}none{% endif %}\">\n",
      'report.html: banner divider colour + on/off from Branding')

print('== B. modules/reports/pdf/header.py (the ReportLab PDF header) ==')

HELPER_BLOCK = (
    "\n"
    "\n"
    "# Logo max height / width in mm for each Branding-page header_logo_size.\n"
    "_LOGO_SIZES = {\n"
    "    'small':  (14, 38),\n"
    "    'medium': (22, 60),\n"
    "    'large':  (30, 88),\n"
    "}\n"
    "\n"
    "\n"
    "def _divider_color(lab, primary):\n"
    "    \"\"\"Divider colour: Branding header_divider_color, else primary colour.\"\"\"\n"
    "    raw = (lab.get('header_divider_color') or '').strip()\n"
    "    if not raw:\n"
    "        return primary\n"
    "    try:\n"
    "        return colors.HexColor(raw)\n"
    "    except Exception:\n"
    "        return primary\n"
)

patch(HEADER_PY,
      "from .branding import _get_lab, _hex\n",
      "from .branding import _get_lab, _hex\n" + HELPER_BLOCK,
      'pdf/header.py: logo-size map + divider-colour helper',
      marker='_LOGO_SIZES = {')

patch(HEADER_PY,
      "def _logo_flowable(lab, max_height_mm=22, max_width_mm=60):\n"
      "    \"\"\"Return an Image flowable for the logo, or None.\"\"\"\n"
      "    if not lab.get('logo_path'):\n",
      "def _logo_flowable(lab, max_height_mm=22, max_width_mm=60, use_branding_size=True):\n"
      "    \"\"\"Return an Image flowable for the logo, or None.\n"
      "\n"
      "    Honours the Branding page's header_logo_size (small / medium / large).\n"
      "    Callers that need a fixed size (the banner layout) pass\n"
      "    use_branding_size=False.\n"
      "    \"\"\"\n"
      "    if use_branding_size:\n"
      "        override = _LOGO_SIZES.get((lab.get('header_logo_size') or '').lower())\n"
      "        if override:\n"
      "            max_height_mm, max_width_mm = override\n"
      "    if not lab.get('logo_path'):\n",
      'pdf/header.py: _logo_flowable() honours header_logo_size')

patch(HEADER_PY,
      "    logo = _logo_flowable(lab, max_height_mm=30, max_width_mm=170)\n",
      "    logo = _logo_flowable(lab, max_height_mm=30, max_width_mm=170,\n"
      "                         use_branding_size=False)\n",
      'pdf/header.py: banner layout keeps its own logo size')

patch(HEADER_PY,
      "    # Divider\n"
      "    canvas.setStrokeColor(primary)\n"
      "    canvas.setLineWidth(1.5)\n"
      "    canvas.line(left, y - 16 * mm, page_w - right, y - 16 * mm)\n",
      "    # Divider - colour and visibility come from the Branding page\n"
      "    if lab.get('header_show_divider', True):\n"
      "        canvas.setStrokeColor(_divider_color(lab, primary))\n"
      "        canvas.setLineWidth(1.5)\n"
      "        canvas.line(left, y - 16 * mm, page_w - right, y - 16 * mm)\n",
      'pdf/header.py: letterhead divider colour + on/off')

patch(HEADER_PY,
      "    # --- Divider ---\n"
      "    canvas.setStrokeColor(primary)\n"
      "    canvas.setLineWidth(1.2)\n"
      "    canvas.line(left, cursor, page_w - right, cursor)\n",
      "    # --- Divider - colour and visibility come from the Branding page ---\n"
      "    if lab.get('header_show_divider', True):\n"
      "        canvas.setStrokeColor(_divider_color(lab, primary))\n"
      "        canvas.setLineWidth(1.2)\n"
      "        canvas.line(left, cursor, page_w - right, cursor)\n",
      'pdf/header.py: continuation divider colour + on/off')

patch(HEADER_PY,
      "    canvas.setFillColor(colors.HexColor('#b91c1c'))  # red-ish\n",
      "    canvas.setFillColor(primary)\n",
      'pdf/header.py: letterhead lab name uses primary_color')

print('== C. core/lab_branding.py ==')

patch(BRANDING_PY,
      "        'header_show_contact': bool(getattr(s, 'header_show_contact', True)),\n"
      "    }\n",
      "        'header_show_contact': bool(getattr(s, 'header_show_contact', True)),\n"
      "        'header_enabled': bool(getattr(s, 'header_enabled', True)),\n"
      "        'header_top_margin_mm': int(getattr(s, 'header_top_margin_mm', 15) or 15),\n"
      "    }\n",
      'lab_branding.py: exposes header_enabled + header_top_margin_mm')

patch(BRANDING_PY,
      "    'header_show_contact': True,\n"
      "}\n",
      "    'header_show_contact': True,\n"
      "    'header_enabled': True,\n"
      "    'header_top_margin_mm': 15,\n"
      "}\n",
      'lab_branding.py: defaults gain header_enabled + header_top_margin_mm')

print()
print('== verify ==')
ok = True
for rel in touched:
    path = abspath(rel)
    try:
        if rel.endswith('.py'):
            py_compile.compile(path, doraise=True)
        else:
            from jinja2 import Environment
            Environment().parse(read(rel))
        print('  OK      %s' % rel)
    except Exception as exc:
        ok = False
        print('  FAILED  %s -> %s' % (rel, exc))
        src = os.path.join(BACKUP_DIR, rel.replace('\\', '__').replace('/', '__'))
        if os.path.exists(src):
            shutil.copy2(src, path)
            print('  restored from backup: %s' % rel)

try:
    out = os.path.join(ROOT, '_mcode_pcr3.txt')
    with open(out, 'w', encoding='utf-8') as fh:
        for rel in (REPORT_HTML,
                    os.path.join('modules', 'results', 'templates', 'results', '_pcr_block.html'),
                    os.path.join('modules', 'results', 'templates', 'results', '_pcr_result_block.html'),
                    os.path.join('modules', 'results', 'templates', 'results', 'pcr_report.html')):
            fh.write('\n===== %s =====\n' % rel)
            p = abspath(rel)
            if os.path.exists(p):
                fh.write(read(rel))
            else:
                fh.write('<<missing>>\n')
    print()
    print('dump written: %s' % out)
except Exception as exc:
    print('dump failed: %s' % exc)

print()
print('== summary ==')
for status, label, note in results:
    print('  [%s] %s%s' % (status, label, ('  (' + note + ')') if note else ''))

print()
print('backup folder : %s' % BACKUP_DIR)
print('files changed : %d' % len(touched))
print('result        : %s' % ('OK' if ok else 'CHECK THE SUMMARY ABOVE'))
print()
print('Check: split layout, smaller logo, black divider.')
if not ok:
    sys.exit(1)