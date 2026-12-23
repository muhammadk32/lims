from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db


class BaseModel(db.Model):
    """
    Abstract base class for all models.
    Provides: id, created_at, updated_at.
    Every future model will inherit from this.
    """
    __abstract__ = True

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False
    )


class User(BaseModel, UserMixin):
    """
    User accounts for the system.
    Roles: admin, doctor, technician
    """
    __tablename__ = 'users'

    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    role = db.Column(db.String(20), default='technician', nullable=False)
    is_active_flag = db.Column(db.Boolean, default=True, nullable=False)
    last_login = db.Column(db.DateTime, nullable=True)

    # ---------- User preferences ----------
    theme = db.Column(db.String(30), nullable=False, default='light')

    # ---------- Per-user duty overrides ----------
    # NULL  -> inherit the duty set defined by `role`
    # []    -> custom mode: user has no duties
    # [...] -> custom mode: explicit list of permission keys
    permissions = db.Column(db.JSON, nullable=True)

    # ---------- Password helpers ----------
    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    # ---------- Flask-Login requirement ----------
    @property
    def is_active(self):
        return self.is_active_flag

    # ---------- Convenience ----------
    def has_role(self, *roles) -> bool:
        return self.role in roles

    # ---------- Duty / permission checks ----------
    def can(self, permission: str) -> bool:
        """Return True if this user may perform the given duty.

        Admins always have every duty. For other roles, an explicit
        custom permission list (if set) wins over the role defaults.
        """
        if not permission:
            return False
        from core.roles import Role, has_permission
        if self.role == Role.ADMIN:
            return True
        if self.permissions is not None:
            return permission in (self.permissions or [])
        return has_permission(self.role, permission)

    @property
    def uses_custom_permissions(self) -> bool:
        return self.permissions is not None

    def effective_permissions(self) -> set:
        """Set of permission keys this user effectively holds."""
        from core.roles import Role, permissions_for_role
        if self.role == Role.ADMIN:
            from core.roles import all_permission_keys
            return set(all_permission_keys())
        if self.permissions is not None:
            return set(self.permissions or [])
        return permissions_for_role(self.role)

    @property
    def duty_count(self) -> int:
        return len(self.effective_permissions())

    @property
    def role_label(self):
        from core.roles import Role
        return Role.LABELS.get(self.role, self.role.capitalize())

    def __repr__(self):
        return f'<User {self.username} ({self.role})>'


class AuditLog(db.Model):
    """
    Records every important action for compliance & debugging.
    """
    __tablename__ = 'audit_logs'

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    username = db.Column(db.String(80), nullable=True)

    action = db.Column(db.String(50), nullable=False, index=True)
    entity = db.Column(db.String(50), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=True)

    summary = db.Column(db.String(255), nullable=True)
    extra = db.Column(db.Text, nullable=True)

    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)

    user = db.relationship('User', foreign_keys=[user_id])

    def __repr__(self):
        return f'<AuditLog {self.action} {self.entity}#{self.entity_id} by {self.username}>'


# ============================================================
# LAB SETTINGS — Branding & Contact Info (Singleton)
# ============================================================
class LabSettings(BaseModel):
    """
    Singleton table — only ever holds ONE row (id=1).
    Stores branding + contact details shown across the app and printed reports.
    """
    __tablename__ = 'lab_settings'

    # --- Branding ---
    lab_name = db.Column(db.String(150), nullable=False,
                         default='Laboratory Management System')
    tagline = db.Column(db.String(200), nullable=True, default='')
    logo_filename = db.Column(db.String(255), nullable=True)

    # --- Contact / Print header ---
    address = db.Column(db.String(255), nullable=True, default='')
    phone = db.Column(db.String(50), nullable=True, default='')
    email = db.Column(db.String(120), nullable=True, default='')
    website = db.Column(db.String(150), nullable=True, default='')
    license_no = db.Column(db.String(80), nullable=True, default='')

    # --- Printer selection (per print category) ---
    printer_patient_bill = db.Column(db.String(120), nullable=True, default='')
    printer_lab_bill     = db.Column(db.String(120), nullable=True, default='')
    printer_report       = db.Column(db.String(120), nullable=True, default='')
    printer_barcode      = db.Column(db.String(120), nullable=True, default='')

    # ============================================================
    # Report / Bill / Label page setup (per output type)
    # ============================================================
    report_page_size      = db.Column(db.String(20),  nullable=False, default='A4')
    report_orientation    = db.Column(db.String(10),  nullable=False, default='portrait')
    report_margin_top     = db.Column(db.Float,       nullable=False, default=0.6)
    report_margin_bottom  = db.Column(db.Float,       nullable=False, default=0.6)
    report_margin_left    = db.Column(db.Float,       nullable=False, default=0.8)
    report_margin_right   = db.Column(db.Float,       nullable=False, default=0.8)
    report_font_family    = db.Column(db.String(40),  nullable=False, default='Helvetica')
    report_base_font_size = db.Column(db.Integer,     nullable=False, default=8)
    report_show_qr        = db.Column(db.Boolean,     nullable=False, default=True)

    bill_page_size      = db.Column(db.String(20),  nullable=False, default='A4')
    bill_orientation    = db.Column(db.String(10),  nullable=False, default='portrait')
    bill_margin_top     = db.Column(db.Float,       nullable=False, default=0.5)
    bill_margin_bottom  = db.Column(db.Float,       nullable=False, default=0.5)
    bill_margin_left    = db.Column(db.Float,       nullable=False, default=0.5)
    bill_margin_right   = db.Column(db.Float,       nullable=False, default=0.5)
    bill_font_family    = db.Column(db.String(40),  nullable=False, default='Helvetica')
    bill_base_font_size = db.Column(db.Integer,     nullable=False, default=8)

    label_page_size      = db.Column(db.String(20),  nullable=False, default='A4')
    label_orientation    = db.Column(db.String(10),  nullable=False, default='portrait')
    label_margin_top     = db.Column(db.Float,       nullable=False, default=0.5)
    label_margin_bottom  = db.Column(db.Float,       nullable=False, default=0.5)
    label_margin_left    = db.Column(db.Float,       nullable=False, default=0.2)
    label_margin_right   = db.Column(db.Float,       nullable=False, default=0.2)
    label_font_family    = db.Column(db.String(40),  nullable=False, default='Helvetica')
    label_base_font_size = db.Column(db.Integer,     nullable=False, default=8)
    label_grid_cols      = db.Column(db.Integer,     nullable=False, default=3)
    label_grid_rows      = db.Column(db.Integer,     nullable=False, default=8)

    # --- Print footer ---
    footer_note = db.Column(db.String(255), nullable=True,
                            default='Thank you for choosing our lab.')

    # --- Theme color ---
    primary_color = db.Column(db.String(20), nullable=False, default='#0d6efd')

    # --- Currency ---
    currency_symbol = db.Column(db.String(10), nullable=False, default='Rs')

    # --- PDF header layout ---
    # 'centered' (default) | 'left' | 'split'
    header_style = db.Column(db.String(20), nullable=False, default='centered')

    # --- Report header detail ---
    header_logo_size    = db.Column(db.String(10), nullable=False, default='medium')  # small/medium/large
    header_show_divider = db.Column(db.Boolean,    nullable=False, default=True)

    # --- Culture report labels ---
    culture_report_title      = db.Column(db.String(80),  nullable=False, default='MICROBIOLOGY REPORT')
    culture_specimen_label    = db.Column(db.String(40),  nullable=False, default='SPECIMEN')
    culture_prefix_label      = db.Column(db.String(40),  nullable=False, default='CULTURE')
    culture_legend_text       = db.Column(db.String(200), nullable=False, default='S= Sensitive  I= Intermediate  R= Resistant')
    culture_comments_label    = db.Column(db.String(40),  nullable=False, default='COMMENTS')
    culture_antibiotic_header = db.Column(db.String(80),  nullable=False, default='Antibiotic Sensitivity')
    culture_bacteria_header   = db.Column(db.String(80),  nullable=False, default='Bacteria')

    # --- Report header toggle (global) ---
    header_enabled = db.Column(db.Boolean, nullable=False, default=True)

    # Top margin (in mm) applied when header is disabled
    header_top_margin_mm = db.Column(db.Integer, nullable=False, default=15)
    header_divider_color= db.Column(db.String(20), nullable=True)   # None = use primary_color
    header_show_contact = db.Column(db.Boolean,    nullable=False, default=True)

    # ---------- Helpers ----------
    @classmethod
    def get(cls):
        obj = cls.query.first()
        if not obj:
            obj = cls()
            db.session.add(obj)
            db.session.commit()
        return obj

    @property
    def logo_url(self):
        if not self.logo_filename:
            return None
        from flask import url_for
        return url_for('static', filename=f'uploads/branding/{self.logo_filename}')

    def __repr__(self):
        return f'<LabSettings {self.lab_name!r}>'


# ============================================================
# FORM FIELD CONFIG — Reception form customization
# ============================================================
class FormFieldConfig(BaseModel):
    """
    Per-field configuration for the reception/order form.
    Each row corresponds to one field in `core.form_fields.FORM_FIELDS`.
    """
    __tablename__ = 'form_field_configs'

    field_key = db.Column(db.String(50), unique=True, nullable=False, index=True)
    section = db.Column(db.String(30), nullable=False, index=True)

    is_visible = db.Column(db.Boolean, default=False, nullable=False)
    is_required = db.Column(db.Boolean, default=False, nullable=False)

    default_value = db.Column(db.String(255), nullable=True)
    custom_label = db.Column(db.String(80), nullable=True)
    help_text = db.Column(db.String(255), nullable=True)

    sort_order = db.Column(db.Integer, default=0, nullable=False)

    # ---------- Helpers ----------
    @classmethod
    def get(cls, field_key):
        return cls.query.filter_by(field_key=field_key).first()

    @classmethod
    def as_dict(cls):
        return {c.field_key: c for c in cls.query.all()}

    def __repr__(self):
        return f'<FormFieldConfig {self.field_key} vis={self.is_visible} req={self.is_required}>'


# ============================================================
# FORM SECTION CONFIG — toggle whole sections on/off
# ============================================================
class FormSectionConfig(BaseModel):
    """
    Per-section toggle for the reception form.
    """
    __tablename__ = 'form_section_configs'

    section_key = db.Column(db.String(30), unique=True, nullable=False, index=True)
    is_visible = db.Column(db.Boolean, default=True, nullable=False)
    sort_order = db.Column(db.Integer, default=0, nullable=False)

    @classmethod
    def as_dict(cls):
        return {c.section_key: c for c in cls.query.all()}

    def __repr__(self):
        return f'<FormSectionConfig {self.section_key} vis={self.is_visible}>'
# ============================================================
# REPORT SIGNATURES — doctors/staff panel on printed reports
# ============================================================
class ReportSignature(BaseModel):
    """
    A single entry in the signature panel printed at the bottom
    of result reports. Layout: 4 per row, in sort_order.
    """
    __tablename__ = 'report_signatures'

    name = db.Column(db.String(120), nullable=False)
    qualifications = db.Column(db.String(255), nullable=True)
    designation = db.Column(db.String(120), nullable=True)
    sort_order = db.Column(db.Integer, default=0, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    # JSON list of LabDepartment ids. Empty/None = show on all reports.
    departments = db.Column(db.JSON, nullable=True)

    @classmethod
    def active_ordered(cls):
        return (
            cls.query
            .filter_by(is_active=True)
            .order_by(cls.sort_order, cls.id)
            .all()
        )

    @classmethod
    def for_departments(cls, dept_ids=None):
        """Return active signatures visible for a set of department ids.

        A signature with no departments (empty/None) shows everywhere.
        Pass dept_ids=None to return all active (e.g. for admin or PDFs
        without a department context).
        """
        sigs = cls.active_ordered()
        if not dept_ids:
            return sigs
        wanted = set(int(d) for d in dept_ids if d is not None)
        if not wanted:
            return sigs
        visible = []
        for s in sigs:
            own = set(int(d) for d in (s.departments or []) if d is not None)
            if not own or (own & wanted):
                visible.append(s)
        # Fallback: if no signature matches, show all (don't print blank footer)
        if not visible:
            return sigs
        return visible

    def __repr__(self):
        return f'<ReportSignature {self.name}>'

# Import Referral so it's registered with SQLAlchemy metadata
from modules.referrals.models import Referral  # noqa: F401,E402

# ============================================================
# Antibiotic master list (used by Culture & Sensitivity tests)
# ============================================================
class Antibiotic(BaseModel):
    __tablename__ = 'antibiotics'

    name       = db.Column(db.String(100), nullable=False, index=True)
    short_name = db.Column(db.String(20),  nullable=True)
    group      = db.Column(db.String(80),  nullable=True, index=True)
    sort_order = db.Column(db.Integer,    default=0, nullable=False)
    is_active  = db.Column(db.Boolean,    default=True, nullable=False)

    def __repr__(self):
        return f'<Antibiotic {self.short_name or self.name} ({self.group})>'

# ============================================================
# Bacteria master list (used by Culture & Sensitivity tests)
# ============================================================
class Bacterium(BaseModel):
    __tablename__ = 'bacteria'

    name       = db.Column(db.String(120), nullable=False, index=True)
    short_name = db.Column(db.String(30),  nullable=True)
    sort_order = db.Column(db.Integer,    default=0, nullable=False)
    is_active  = db.Column(db.Boolean,    default=True, nullable=False)

    def __repr__(self):
        return f'<Bacterium {self.name}>'

# ============================================================
# CultureAntibiotic ? one row per (order_item, antibiotic)
# ============================================================
class CultureAntibiotic(BaseModel):
    __tablename__ = 'culture_antibiotics'

    order_item_id = db.Column(
        db.Integer,
        db.ForeignKey('order_items.id', ondelete='CASCADE'),
        nullable=False, index=True,
    )
    antibiotic_id = db.Column(
        db.Integer,
        db.ForeignKey('antibiotics.id'),
        nullable=False, index=True,
    )
    # MIC values for 3 dilution levels
    mic_1 = db.Column(db.String(20), nullable=True)
    s_1   = db.Column(db.String(4),  nullable=True)   # S / I / R
    mic_2 = db.Column(db.String(20), nullable=True)
    s_2   = db.Column(db.String(4),  nullable=True)
    mic_3 = db.Column(db.String(20), nullable=True)
    s_3   = db.Column(db.String(4),  nullable=True)

    antibiotic = db.relationship('Antibiotic', backref='culture_rows')

    def __repr__(self):
        return f'<CultureAntibiotic item={self.order_item_id} ab={self.antibiotic_id}>'


# ============================================================
# NOTIFICATIONS — in-app alerts + web push subscriptions
# ============================================================
class Notification(BaseModel):
    """One alert shown to a single user (bell dropdown + toast + push)."""
    __tablename__ = 'notifications'

    user_id = db.Column(db.Integer, db.ForeignKey('users.id'),
                        nullable=False, index=True)
    kind = db.Column(db.String(30), nullable=False, default='info')
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.String(500), nullable=True)
    link = db.Column(db.String(255), nullable=True)
    order_id = db.Column(db.Integer, nullable=True, index=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    read_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship('User', foreign_keys=[user_id])

    def mark_read(self):
        from datetime import datetime as _dt
        if not self.is_read:
            self.is_read = True
            self.read_at = _dt.utcnow()

    def to_dict(self):
        return {
            'id': self.id,
            'kind': self.kind,
            'title': self.title,
            'message': self.message,
            'link': self.link,
            'order_id': self.order_id,
            'is_read': self.is_read,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M')
                         if self.created_at else '',
        }

    def __repr__(self):
        return f'<Notification {self.kind} user={self.user_id}>'


class PushSubscription(BaseModel):
    """A browser/device Web Push subscription for one user."""
    __tablename__ = 'push_subscriptions'

    user_id = db.Column(db.Integer, db.ForeignKey('users.id'),
                        nullable=False, index=True)
    endpoint = db.Column(db.Text, nullable=False, unique=True)
    p256dh = db.Column(db.String(255), nullable=False)
    auth = db.Column(db.String(255), nullable=False)
    user_agent = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    user = db.relationship('User', foreign_keys=[user_id])

    def __repr__(self):
        return f'<PushSubscription user={self.user_id}>'
