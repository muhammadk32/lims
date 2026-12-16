"""PWA support — web app manifest and service worker.

Served at root scope so the service worker controls the whole app.
No authentication required: the manifest contains no private data and
the service worker never caches authenticated HTML responses.
"""
import json
import os

from flask import Blueprint, current_app, send_file

pwa_bp = Blueprint('pwa', __name__)

_ICON_FILES = {
    'any': ('icon-192.png', 'icon-512.png'),
    'maskable': ('icon-maskable-512.png',),
}


def _icon_url(filename):
    from flask import url_for
    return url_for('static', filename=f'images/{filename}')


@pwa_bp.route('/manifest.webmanifest')
def manifest():
    from core.branding import get_branding

    branding = get_branding()
    lab_name = (branding.lab_name or 'LabMS').strip()
    short_name = lab_name if len(lab_name) <= 14 else 'LabMS'
    theme_color = (branding.primary_color or '#0d6efd').strip() or '#0d6efd'

    icons = []
    for filename in _ICON_FILES['any']:
        size = int(filename.split('-')[1].split('.')[0])
        icons.append({
            'src': _icon_url(filename),
            'sizes': f'{size}x{size}',
            'type': 'image/png',
            'purpose': 'any',
        })
    icons.append({
        'src': _icon_url('icon-maskable-512.png'),
        'sizes': '512x512',
        'type': 'image/png',
        'purpose': 'maskable',
    })

    payload = {
        'id': '/',
        'name': lab_name,
        'short_name': short_name,
        'description': 'Laboratory Management System',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#ffffff',
        'theme_color': theme_color,
        'icons': icons,
    }
    return current_app.response_class(
        json.dumps(payload), mimetype='application/manifest+json'
    )


@pwa_bp.route('/sw.js')
def service_worker():
    path = os.path.join(current_app.static_folder, 'sw.js')
    response = send_file(path, mimetype='application/javascript')
    # Never let the browser serve a stale worker; it controls updates itself.
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Service-Worker-Allowed'] = '/'
    return response
