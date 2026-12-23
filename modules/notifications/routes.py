"""Notification API — polling feed, read state, Web Push subscriptions."""
import json

from flask import jsonify, request
from flask_login import login_required, current_user

from extensions import db
from core.models import Notification, PushSubscription
from core.notifications import vapid_public_key
from . import notifications_bp


@notifications_bp.route('/api/notifications')
@login_required
def api_notifications():
    """Latest notifications for the current user (newest first)."""
    items = (Notification.query
             .filter_by(user_id=current_user.id)
             .order_by(Notification.id.desc())
             .limit(30)
             .all())
    unread = sum(1 for n in items if not n.is_read)
    return jsonify({
        'unread': unread,
        'items': [n.to_dict() for n in items],
    })


@notifications_bp.route('/api/notifications/<int:nid>/read', methods=['POST'])
@login_required
def api_notification_read(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first()
    if n:
        n.mark_read()
        db.session.commit()
    return jsonify({'ok': True})


@notifications_bp.route('/api/notifications/read-all', methods=['POST'])
@login_required
def api_notifications_read_all():
    (Notification.query
     .filter_by(user_id=current_user.id, is_read=False)
     .update({'is_read': True}, synchronize_session=False))
    db.session.commit()
    return jsonify({'ok': True})


# ============================================================
# Web Push subscriptions
# ============================================================
@notifications_bp.route('/api/push/vapid-key')
@login_required
def api_vapid_key():
    return jsonify({'key': vapid_public_key() or ''})


@notifications_bp.route('/api/push/subscribe', methods=['POST'])
@login_required
def api_push_subscribe():
    """Store (or refresh) this device's push subscription."""
    data = request.get_json(silent=True) or {}
    endpoint = (data.get('endpoint') or '').strip()
    keys = data.get('keys') or {}
    p256dh = keys.get('p256dh') or ''
    auth = keys.get('auth') or ''
    if not endpoint or not p256dh or not auth:
        return jsonify({'ok': False, 'error': 'invalid subscription'}), 400

    sub = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if sub is None:
        sub = PushSubscription(endpoint=endpoint, user_id=current_user.id)
        db.session.add(sub)
    sub.user_id = current_user.id
    sub.p256dh = p256dh
    sub.auth = auth
    sub.is_active = True
    sub.user_agent = (request.headers.get('User-Agent') or '')[:255]
    db.session.commit()
    return jsonify({'ok': True})


@notifications_bp.route('/api/push/unsubscribe', methods=['POST'])
@login_required
def api_push_unsubscribe():
    data = request.get_json(silent=True) or {}
    endpoint = (data.get('endpoint') or '').strip()
    if endpoint:
        PushSubscription.query.filter_by(
            endpoint=endpoint, user_id=current_user.id
        ).update({'is_active': False}, synchronize_session=False)
        db.session.commit()
    return jsonify({'ok': True})
