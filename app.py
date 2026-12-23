"""Application entry point.

Factory + wiring only. Everything else lives in `core/`.
"""
import os
from flask import Flask

from config import config_map
from extensions import db, login_manager, migrate
from core.logging_config import setup_logging
from core.branding import inject_branding
from core.context import register_context_processors
from core.filters import register_filters
from core.errors import register_error_handlers
from core.blueprints import register_blueprints
from core.cli import register_cli


def create_app(config_name=None):
    """Application factory."""
    config_name = config_name or os.getenv('FLASK_ENV', 'development')

    app = Flask(__name__)

    # Global Jinja fix: render Python None as empty string, never as "None"
    app.jinja_env.finalize = lambda x: '' if x is None else x

    # QR code data-URI helper for HTML templates
    @app.template_global()
    def qr_data_uri(value):
        import base64
        from modules.reports.pdf.qr import qr_png_bytes
        buf = qr_png_bytes(str(value) if value else '')
        if not buf:
            return ''
        return base64.b64encode(buf.getvalue()).decode('ascii')


    @app.template_global()
    def now_dt():
        from datetime import datetime
        return datetime.now()

    # ===== Phase 3: reference ranges Jinja helper =====
    from modules.tests.ranges import resolve_range_for_order as _rrfo
    import re as _re

    def _clean_range(raw):
        """Strip HTML, extract numeric range, or return '-'."""
        if not raw:
            return '-'
        s = str(raw).strip()
        # Fast path: already clean short text
        if len(s) <= 40 and not s.startswith('<') and _re.search(r'\d', s):
            return _re.sub(r'\s+', ' ', s).strip() or '-'
        # Try to extract a numeric range like 10 - 140
        m = _re.search(r'\d+(?:\.\d+)?\s*[-–]\s*\d+(?:\.\d+)?', s)
        if m:
            return m.group(0).strip()
        # Fallback: strip tags
        stripped = _re.sub(r'<[^>]*>', '', s)
        stripped = _re.sub(r'<[^>]*$', '', stripped)
        stripped = stripped.replace('<', '').replace('>', '')
        stripped = _re.sub(r'\s+', ' ', stripped).strip()
        junk = ('Interprer', 'Interpretation', 'MsoNormal', 'font-',
                'color:', 'face=', 'style=')
        if any(j.lower() in stripped.lower() for j in junk):
            return '-'
        if s.startswith('<') and '</' not in s:
            return '-'
        return stripped or '-'

    @app.template_global()
    def rng(test, order, item=None):
        try:
            raw = _rrfo(test, order, item)
        except Exception:
            return '-'
        return _clean_range(raw)

    @app.template_global()
    def rng_meta(test, order, item=None):
        try:
            from modules.tests.ranges import range_meta_for_order
            return range_meta_for_order(test, order, item)
        except Exception:
            return {'min': None, 'max': None, 'unit': '', 'text': '',
                    'display': '', 'normal': ''}

    _QUALITATIVE_TERMS = {
        'negative', 'positive', 'reactive', 'non reactive', 'nonreactive',
        'detected', 'not detected', 'borderline', 'equivocal',
        'indeterminate', 'invalid', 'weak positive', 'weak negative',
        'weakly positive', 'weakly negative', 'weakly reactive',
        'weakly non reactive', 'weakly nonreactive',
        'negative positive', 'positive negative',
    }
    _NON_TABULAR_FORMATS = {
        'pcr', 'pcr_quant', 'molecular', 'culture', 'culture_sensitivity',
        'histopath', 'histopathology', 'histo', 'microscopy',
    }

    def _qualitative_norm(value):
        return _re.sub(
            r'\s+', ' ',
            _re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower())
        ).strip()

    def _is_qualitative_value(value):
        norm = _qualitative_norm(value)
        if not norm:
            return False
        if norm in _QUALITATIVE_TERMS:
            return True
        parts = [p for p in _re.split(r'[/,;|]+', str(value or '')) if p.strip()]
        return bool(parts) and all(
            _qualitative_norm(part) in _QUALITATIVE_TERMS for part in parts
        )

    def _emptyish_report_value(value):
        if value is None:
            return True
        s = str(value).strip()
        if not s or s.lower() in {'-', '—', '–', '―', 'n/a', 'na', 'none'}:
            return True
        return _is_qualitative_value(s)

    @app.template_global()
    def is_qualitative_panel(panel, order):
        """True when every rendered child looks like a qualitative result."""
        panel_test = getattr(panel, 'test', None)
        panel_fmt = (getattr(panel_test, 'result_format', '') or '').lower()
        if panel_fmt in _NON_TABULAR_FORMATS:
            return False

        children = getattr(panel, 'children', panel)
        try:
            rows = [c for c in children if getattr(c, 'test', None)]
        except TypeError:
            return False
        if not rows:
            return False

        for child in rows:
            test = child.test
            fmt = (getattr(test, 'result_format', '') or '').lower()
            if fmt in _NON_TABULAR_FORMATS:
                return False
            if fmt == 'qualitative' or _is_qualitative_value(
                    getattr(child, 'result_value', None)):
                continue
            try:
                range_text = _clean_range(_rrfo(test, order, child))
            except Exception:
                range_text = '-'
            if (_emptyish_report_value(getattr(test, 'unit', None))
                    and _emptyish_report_value(range_text)):
                continue
            return False
        return True

    @app.template_global()
    def trend_svg(tr):
        try:
            from markupsafe import Markup
            from modules.reports.trends import render_trend_svg
            return Markup(render_trend_svg(tr))
        except Exception:
            return ''

    # ===== Graphical result block (clinical-chemistry style) =====
    @app.template_global()
    def result_graph(test, value, order, item=None, trend=None):
        """Params dict for the graphical result block, or None."""
        try:
            from modules.reports.graph import graph_params
            return graph_params(test, value, order, item, trend)
        except Exception:
            return None

    # ===== Report footnote sections (Interpretation/Methodology/Remarks) =====
    @app.template_global()
    def footnote_sections(test):
        """[(label, Markup_html)] for footnote fields that contain real
        text — empty rich-text blobs render nothing at all."""
        from markupsafe import Markup
        from core.footnote_html import footnote_has_text, footnote_to_display_html
        out = []
        for attr, label in (('interpretation_note', 'Interpretation'),
                            ('methodology_note', 'Methodology'),
                            ('default_remarks', 'Default Remarks')):
            raw = getattr(test, attr, None)
            if not footnote_has_text(raw):
                continue
            out.append((label, Markup(footnote_to_display_html(raw))))
        return out

    # ===== Phase 4: critical-aware flag helper =====
    from modules.tests.ranges import evaluate_for_order as _efo
    @app.template_global()
    def eval_test(test, value, order, item=None):
        """Return (flag, is_critical). flag: 'normal'|'abnormal'|'unknown'"""
        return _efo(test, value, order, item)
    app.config.from_object(config_map[config_name])

    # ---------- Logging ----------
    setup_logging(app)

    # ---------- Extensions ----------
    db.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)

    # ---------- Branding upload folder ----------
    upload_dir = os.path.join(app.root_path, 'static', 'uploads', 'branding')
    os.makedirs(upload_dir, exist_ok=True)

    # ---------- Wiring ----------
    inject_branding(app)
    register_filters(app)
    register_context_processors(app)
    register_blueprints(app)
    register_error_handlers(app)
    register_cli(app)

    # ---------- Notifications (in-app + web push) ----------
    from core.notifications import register_notification_hooks
    register_notification_hooks()

    # ---------- Flask-Login ----------
    _configure_login_manager(app)

    return app


def _configure_login_manager(app):
    """Configure Flask-Login: view, messages, user loader."""
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Please log in to continue.'
    login_manager.login_message_category = 'warning'

    from core.models import User

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))


# Module-level app for Flask CLI and WSGI servers.
app = create_app()


def _dev_bootstrap():
    """First-run convenience: apply migrations + seed admin/test catalog.

    Runs only when executing `python app.py` directly.
    For controlled seeding use: flask seed-all
    """
    from core.models import User
    from flask_migrate import upgrade

    with app.app_context():
        print('[migrate] Applying database migrations...')
        upgrade()

        if not User.query.filter_by(username='admin').first():
            admin = User(
                username='admin',
                full_name='System Administrator',
                email='admin@labms.local',
                role='admin',
            )
            admin.set_password('admin123')
            db.session.add(admin)
            db.session.commit()
            print('[seed] Default admin created: admin / admin123')
        else:
            print('[seed] Admin already exists - skipping.')

        from modules.tests.seed import seed_tests
        created_tests, created_categories = seed_tests()
        if created_tests or created_categories:
            print(f'Seeded {created_tests} tests and {created_categories} categories.')
        else:
            print('Test catalog already populated — skipping seed.')


if __name__ == '__main__':
    _dev_bootstrap()
    # Optional HTTPS for mobile/PWA access: set LABMS_SSL_CERT (+ optional
    # LABMS_SSL_KEY) to a PEM file. See lims_https.bat.
    ssl_context = None
    _cert = os.getenv('LABMS_SSL_CERT')
    _key = os.getenv('LABMS_SSL_KEY')
    if _cert and _key:
        ssl_context = (_cert, _key)
    elif _cert:
        ssl_context = _cert
    app.run(host='0.0.0.0', port=5000, debug=True, ssl_context=ssl_context)