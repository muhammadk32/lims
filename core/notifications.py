"""Notification engine — in-app alerts + Web Push.

How it works:
- A SQLAlchemy ``before_flush`` hook watches Order rows. Whenever an
  order is created or its ``status`` changes, notifications are created
  for the right users *inside the same DB transaction* — so they can
  never be lost or sent for a rolled-back change.
- ``after_flush_postexec`` then fires Web Push to subscribed devices
  (best effort — failures never break the request).

Public API:
    notify_permission(perm, kind, title, message, link, order_id)
    notify_user(user, kind, title, message, link, order_id)
"""
import base64
import json
import os

from flask import has_app_context, has_request_context, url_for
from flask_login import current_user
from sqlalchemy import event, inspect

from extensions import db
from core.models import User, Notification, PushSubscription


# ============================================================
# Recipient helpers
# ============================================================
def _active_users():
    return User.query.filter_by(is_active_flag=True).all()


def _users_with_permission(permission):
    """Active users whose effective duties include `permission`."""
    out = []
    for u in _active_users():
        try:
            if u.can(permission):
                out.append(u)
        except Exception:
            continue
    return out


def _actor_id():
    """Id of the user performing the current request, if any."""
    if has_request_context():
        try:
            if current_user and current_user.is_authenticated:
                return current_user.id
        except Exception:
            pass
    return None


def _safe_link(endpoint, **values):
    try:
        return url_for(endpoint, **values)
    except Exception:
        return '#'


# ============================================================
# Emit helpers (called inside flush hooks / services)
# ============================================================
def _queue(notifications):
    """Attach new Notification objects to the pending-push list."""
    try:
        db.session.info.setdefault('pending_pushes', []).extend(
            n for n in notifications if n is not None)
    except Exception:
        pass


def _make(user, kind, title, message, link, order_id):
    n = Notification(user_id=user.id, kind=kind, title=title,
                     message=message, link=link, order_id=order_id)
    db.session.add(n)
    return n


def notify_permission(permission, kind, title, message,
                      link=None, order_id=None, include_actor=True):
    """Notify every active user holding `permission` (role defaults or
    custom duty overrides). The acting user is included by default so a
    single-user lab still sees confirmations for its own actions."""
    actor = _actor_id()
    created = []
    for u in _users_with_permission(permission):
        if not include_actor and actor and u.id == actor:
            continue
        created.append(_make(u, kind, title, message, link, order_id))
    _queue(created)
    return created


def notify_user(user, kind, title, message, link=None, order_id=None):
    """Notify one specific user."""
    if user is None:
        return []
    n = _make(user, kind, title, message, link, order_id)
    _queue([n])
    return [n]


def notify_order_users(order, kind, title, message, link=None,
                       permission=None):
    """Notify a permission group AND the order creator (front desk)."""
    created = []
    if permission:
        created += notify_permission(permission, kind, title, message,
                                     link=link, order_id=order.id)
    creator = getattr(order, 'created_by', None)
    if creator and getattr(creator, 'is_active_flag', True):
        if not any(n.user_id == creator.id for n in created):
            created += notify_user(creator, kind, title, message,
                                   link=link, order_id=order.id)
    return created


# ============================================================
# Order status → notification mapping
# ============================================================
def _order_label(order):
    name = ''
    try:
        name = order.patient_display_name or ''
    except Exception:
        pass
    code = order.order_code or f'#{order.id}'
    return f'{name} — Lab #{code}' if name else f'Lab #{code}'


def _on_order_flush(session, flush_context, instances):
    """before_flush: create notifications for new/changed orders."""
    try:
        from modules.orders.models import Order, OrderStatus
    except Exception:
        return

    for obj in list(session.new) + list(session.dirty):
        if not isinstance(obj, Order):
            continue
        try:
            label = _order_label(obj)
            oid = obj.id

            if obj in session.new:
                # ---- New registration ----
                notify_permission(
                    'receive_samples', 'registration',
                    'New patient registration',
                    f'{label} registered — sample to collect.',
                    link=_safe_link('lab.receiving'), order_id=oid)
                continue

            hist = inspect(obj).attrs.status.history
            if not hist or not hist.has_changes():
                continue
            new_status = hist.added[-1] if hist.added else obj.status

            if new_status == OrderStatus.COLLECTED:
                notify_permission(
                    'process_tests', 'sample_received',
                    'Sample received',
                    f'{label} — proceed to testing.',
                    link=_safe_link('lab.in_process'), order_id=oid)
            elif new_status == OrderStatus.IN_PROCESS:
                notify_permission(
                    'enter_results', 'test_in_process',
                    'Test in process',
                    f'{label} — results pending entry.',
                    link=_safe_link('results.enter', order_id=oid),
                    order_id=oid)
            elif new_status == OrderStatus.COMPLETED:
                notify_permission(
                    'verify_results', 'approval_pending',
                    'Report pending approval',
                    f'{label} — awaiting pathologist approval.',
                    link=_safe_link('lab.verify_queue'), order_id=oid)
            elif new_status == OrderStatus.APPROVED:
                notify_user(
                    getattr(obj, 'created_by', None), 'report_approved',
                    'Report approved',
                    f'{label} — report approved and ready.',
                    link=_safe_link('orders.view_order', order_id=oid),
                    order_id=oid)
            elif new_status == OrderStatus.CORRECTION:
                notify_permission(
                    'enter_results', 'sent_back',
                    'Report sent back for correction',
                    f'{label} — correction required.',
                    link=_safe_link('results.enter', order_id=oid),
                    order_id=oid)
        except Exception:
            # Notifications must never break the main transaction.
            continue


def _after_flush(session, flush_context):
    """after_flush_postexec: dispatch web pushes queued this flush."""
    pending = session.info.pop('pending_pushes', None)
    if not pending:
        return
    for n in pending:
        try:
            _send_push_for(n)
        except Exception:
            continue


# ============================================================
# Web Push (VAPID)
# ============================================================
_INSTANCE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'instance')
_VAPID_PRIVATE = os.path.join(_INSTANCE_DIR, 'vapid_private.pem')
_VAPID_PUBLIC = os.path.join(_INSTANCE_DIR, 'vapid_public.pem')
_VAPID_CLAIMS = {'sub': 'mailto:admin@labms.local'}

_vapid_cache = {'private': None, 'public_b64': None}


def _ensure_vapid():
    """Load or generate the VAPID keypair. Returns (private_pem, public_b64)."""
    if _vapid_cache['private']:
        return _vapid_cache['private'], _vapid_cache['public_b64']

    os.makedirs(_INSTANCE_DIR, exist_ok=True)
    priv = pub_b64 = None

    if os.path.exists(_VAPID_PRIVATE) and os.path.exists(_VAPID_PUBLIC):
        try:
            with open(_VAPID_PRIVATE, 'rb') as f:
                priv = f.read()
            with open(_VAPID_PUBLIC, 'r', encoding='ascii') as f:
                pub_b64 = f.read().strip()
        except Exception:
            priv = pub_b64 = None

    if not priv:
        try:
            from py_vapid import Vapid
            from cryptography.hazmat.primitives import serialization
            v = Vapid()
            v.generate_keys()
            priv = v.private_pem()
            raw = v.public_key.public_bytes(
                serialization.Encoding.X962,
                serialization.PublicFormat.UncompressedPoint)
            pub_b64 = base64.urlsafe_b64encode(raw).rstrip(b'=').decode()
            with open(_VAPID_PRIVATE, 'wb') as f:
                f.write(priv)
            with open(_VAPID_PUBLIC, 'w', encoding='ascii') as f:
                f.write(pub_b64)
        except Exception:
            return None, None

    _vapid_cache['private'] = priv
    _vapid_cache['public_b64'] = pub_b64
    return priv, pub_b64


def vapid_public_key():
    """Base64url VAPID public key for the browser PushManager."""
    _priv, pub = _ensure_vapid()
    return pub


def _send_push_for(notification):
    """Send a Web Push to every active subscription of the target user."""
    priv, _pub = _ensure_vapid()
    if not priv:
        return

    subs = PushSubscription.query.filter_by(
        user_id=notification.user_id, is_active=True).all()
    if not subs:
        return

    from pywebpush import webpush, WebPushException

    payload = json.dumps({
        'title': notification.title,
        'body': notification.message or '',
        'url': notification.link or '/',
        'tag': f'labms-{notification.id}',
    })

    for s in subs:
        try:
            webpush(
                subscription_info={
                    'endpoint': s.endpoint,
                    'keys': {'p256dh': s.p256dh, 'auth': s.auth},
                },
                data=payload,
                vapid_private_key=priv.decode()
                if isinstance(priv, bytes) else priv,
                vapid_claims=_VAPID_CLAIMS,
            )
        except WebPushException as e:
            code = getattr(getattr(e, 'response', None), 'status_code', None)
            if code in (404, 410):
                s.is_active = False
        except Exception:
            continue


# ============================================================
# Hook registration — called once from app factory
# ============================================================
def register_notification_hooks():
    from sqlalchemy.orm import Session
    if not event.contains(Session, 'before_flush', _on_order_flush):
        event.listen(Session, 'before_flush', _on_order_flush)
    if not event.contains(Session, 'after_flush_postexec', _after_flush):
        event.listen(Session, 'after_flush_postexec', _after_flush)
