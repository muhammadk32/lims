# modules/orders/models.py
from extensions import db
from core.models import BaseModel
from datetime import datetime


class OrderStatus:
    PENDING     = 'pending'
    COLLECTED   = 'collected'
    IN_PROCESS  = 'in_process'
    COMPLETED   = 'completed'
    APPROVED    = 'approved'
    CORRECTION  = 'correction'
    CANCELLED   = 'cancelled'

    CHOICES = [PENDING, COLLECTED, IN_PROCESS, COMPLETED, APPROVED, CORRECTION, CANCELLED]

    LABELS = {
        PENDING:    'Sample To Come',
        COLLECTED:  'Sample Received',
        IN_PROCESS: 'Test In Process',
        COMPLETED:  'Awaiting Approval',
        APPROVED:   'Approved',
        CORRECTION: 'Correction',
        CANCELLED:  'Cancelled',
    }


class Order(BaseModel):
    __tablename__ = 'orders'

    order_code = db.Column(db.String(20), unique=True, nullable=False, index=True)

    patient_id = db.Column(db.Integer, db.ForeignKey('patients.id'), nullable=False, index=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    total_amount = db.Column(db.Float, default=0.0, nullable=False)
    paid = db.Column(db.Boolean, default=False, nullable=False)
    status = db.Column(db.String(20), default=OrderStatus.PENDING, nullable=False, index=True)

    discount_type = db.Column(db.String(10), default='amount', nullable=False)
    discount_amount = db.Column(db.Float, default=0.0, nullable=False)
    discount_percent = db.Column(db.Float, default=0.0, nullable=False)
    discount_reason = db.Column(db.String(255), nullable=True)

    sample_collected_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    dues_received = db.Column(db.Float, nullable=False, default=0.0)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    created_by = db.relationship('User', foreign_keys=[created_by_id])

    # Free-text referral name (set when receptionist types a name
    # in the Referred-by typeahead). Falls back to `doctor` when empty.
    referred_by_name = db.Column(db.String(120), nullable=True)

    # Order-level approval (kept for backward compat — but the source of
    # truth is now per-item verification)
    reported_at = db.Column(db.DateTime, nullable=True)
    reported_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    correction_note = db.Column(db.Text, nullable=True)

    # ---- Laboratory / Company (snapshot at order creation) ----
    company_id = db.Column(
        db.Integer,
        db.ForeignKey('laboratories.id'),
        nullable=True,
        index=True,
    )
    company_name = db.Column(db.String(150), nullable=True)

    # ---- Patient snapshot (frozen at registration / last order edit) ----
    # Orders must never change when the shared Patient record is edited,
    # so every order keeps its own copy of the demographics shown on
    # reports, bills and lists. NULL means "legacy row" -> fall back to
    # the live Patient record.
    patient_name        = db.Column(db.String(120), nullable=True)
    patient_age         = db.Column(db.Integer, nullable=True)
    patient_age_value   = db.Column(db.Integer, nullable=True)
    patient_age_unit    = db.Column(db.String(10), nullable=True)
    patient_dob         = db.Column(db.Date, nullable=True)
    patient_gender      = db.Column(db.String(10), nullable=True)
    patient_phone       = db.Column(db.String(30), nullable=True)
    patient_email       = db.Column(db.String(120), nullable=True)
    patient_address     = db.Column(db.Text, nullable=True)
    patient_blood_group = db.Column(db.String(5), nullable=True)

    # ---- Referral commission (snapshot at order creation) ----
    commission_amount = db.Column(db.Float, nullable=False, default=0.0)
    commission_paid = db.Column(db.Boolean, nullable=False, default=False)
    commission_paid_at = db.Column(db.DateTime, nullable=True)

    # ---- Edit lock (admin must unlock if results exist) ----
    edit_unlocked = db.Column(db.Boolean, nullable=False, default=False)
    edit_unlocked_at = db.Column(db.DateTime, nullable=True)
    edit_unlocked_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    edit_unlocked_by = db.relationship('User', foreign_keys=[edit_unlocked_by_id])

    # ---- Cancellation + auto-refund ----
    cancel_reason = db.Column(db.String(255), nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancelled_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    refunded_at = db.Column(db.DateTime, nullable=True)
    cancelled_by = db.relationship('User', foreign_keys=[cancelled_by_id])

    correction_at = db.Column(db.DateTime, nullable=True)
    correction_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    patient = db.relationship('Patient', backref='orders')
    doctor = db.relationship('User', foreign_keys=[doctor_id], backref='orders')
    reported_by = db.relationship('User', foreign_keys=[reported_by_id])
    correction_by = db.relationship('User', foreign_keys=[correction_by_id])

    items = db.relationship(
        'OrderItem',
        backref='order',
        cascade='all, delete-orphan',
        lazy='select',
    )

    @property
    def consultant_name(self):
        """Referring doctor/consultant explicitly chosen at registration.

        Never falls back to the order creator — legacy rows stored
        doctor_id = created_by_id when no consultant was selected, so a
        doctor link equal to created_by is treated as "no consultant".
        Returns None when nothing was specified (Walk-in / Self).
        """
        if self.referred_by_name:
            return self.referred_by_name
        doc = self.doctor
        if doc and self.doctor_id and self.doctor_id != self.created_by_id:
            return doc.full_name
        return None

    # ---------- Item helpers ----------
    @property
    def item_count(self):
        return len(self.items)

    @property
    def top_level_items(self):
        return [i for i in self.items if i.parent_item_id is None]

    @property
    def standalone_items(self):
        return [i for i in self.top_level_items if not i.has_children]

    @property
    def panel_items(self):
        return [i for i in self.top_level_items if i.has_children]

    @property
    def panel_count(self):
        return len(self.panel_items)

    @property
    def standalone_count(self):
        return len(self.standalone_items)

    @property
    def billable_item_count(self):
        return len(self.top_level_items)

    @property
    def all_display_items(self):
        result = []
        for item in self.top_level_items:
            result.append(item)
            for child in item.children:
                result.append(child)
        return result

    # ---------- Result progress ----------
    @property
    def all_results_done(self):
        """True if every leaf test has a result."""
        top = self.top_level_items
        if not top:
            return False

        for item in top:
            if item.has_children:
                if not all(
                    c.result_value for c in item.children
                    if not getattr(c.test, 'is_heading', False)
                ):
                    return False
            else:
                if not item.result_value:
                    return False

        return True

    # ---------- Verification helpers (per top-level item) ----------
    @property
    def verifiable_items(self):
        """Top-level items with a result entered and awaiting verification.

        A panel is 'verifiable' when every child has a result.
        A standalone test is 'verifiable' when its own result is set.
        """
        result = []
        for item in self.top_level_items:
            if item.is_verifiable:
                result.append(item)
        return result

    @property
    def verified_items(self):
        """Top-level items already verified by a pathologist."""
        return [i for i in self.top_level_items if i.is_verified]

    @property
    def has_verified_items(self):
        return len(self.verified_items) > 0

    @property
    def pending_verification_items(self):
        """Items with a result but not yet verified."""
        return [i for i in self.top_level_items
                if i.is_verifiable and not i.is_verified]

    @property
    def all_verified(self):
        """True if every top-level item is verified."""
        top = self.top_level_items
        if not top:
            return False
        return all(i.is_verified for i in top)

    @property
    def partially_verified(self):
        """True if some (but not all) top-level items are verified."""
        return self.has_verified_items and not self.all_verified

    # ---------- Approval state ----------
    @property
    def is_approved(self):
        """True only when the whole order is verified."""
        return self.all_verified and self.status == OrderStatus.APPROVED

    @property
    def needs_correction(self):
        return self.status == OrderStatus.CORRECTION

    @property
    def has_any_results(self):
        """True if any item (top or child) has a result value."""
        return any((i.result_value or '').strip() for i in self.items)

    @property
    def is_editable(self):
        """Not cancelled and (no results yet or admin has unlocked)."""
        return (self.status != OrderStatus.CANCELLED
                and (not self.has_any_results or self.edit_unlocked))

    @property
    def status_label(self):
        return OrderStatus.LABELS.get(self.status, self.status.capitalize())

    # ---------- Patient snapshot helpers ----------
    _SNAP_FIELDS = (
        'full_name', 'age', 'age_value', 'age_unit', 'date_of_birth',
        'gender', 'phone', 'email', 'address', 'blood_group',
    )
    _SNAP_MAP = {
        'full_name': 'patient_name',
        'age': 'patient_age',
        'age_value': 'patient_age_value',
        'age_unit': 'patient_age_unit',
        'date_of_birth': 'patient_dob',
        'gender': 'patient_gender',
        'phone': 'patient_phone',
        'email': 'patient_email',
        'address': 'patient_address',
        'blood_group': 'patient_blood_group',
    }

    def snapshot_patient(self, patient):
        """Copy current demographics from a Patient onto this order."""
        if not patient:
            return
        for src, dst in self._SNAP_MAP.items():
            setattr(self, dst, getattr(patient, src, None))

    def _snap(self, col, fallback):
        v = getattr(self, col, None)
        return v if v not in (None, '') else fallback

    @property
    def patient_display_name(self):
        return self._snap('patient_name',
                          self.patient.full_name if self.patient else '')

    @property
    def patient_display_age(self):
        """Age in years — snapshot first, live patient as fallback."""
        if self.patient_dob:
            today = datetime.utcnow().date()
            return (today.year - self.patient_dob.year
                    - ((today.month, today.day)
                       < (self.patient_dob.month, self.patient_dob.day)))
        if self.patient_age is not None:
            return self.patient_age
        if self.patient is not None:
            return self.patient.compute_age()
        return None

    @property
    def patient_display_gender(self):
        return self._snap('patient_gender',
                          self.patient.gender if self.patient else None)

    @property
    def patient_display_phone(self):
        return self._snap('patient_phone',
                          self.patient.phone if self.patient else None)

    @property
    def patient_display_email(self):
        return self._snap('patient_email',
                          self.patient.email if self.patient else None)

    @property
    def patient_display_address(self):
        return self._snap('patient_address',
                          self.patient.address if self.patient else None)

    @property
    def patient_display_blood_group(self):
        return self._snap('patient_blood_group',
                          self.patient.blood_group if self.patient else None)

    @property
    def patient_display_dob(self):
        return self._snap('patient_dob',
                          self.patient.date_of_birth if self.patient else None)

    # ---------- Financial helpers ----------
    def recompute_total(self):
        self.total_amount = sum((i.price or 0.0) for i in self.top_level_items)
        return self.total_amount

    @property
    def subtotal(self):
        return sum((i.price or 0.0) for i in self.top_level_items)

    @property
    def discount_value(self):
        """Total discount for the order.

        Uses per-item applied_discount_amount when available (so that
        outsourced tests with a max_discount_percent cap are honored).
        Falls back to the legacy order-level formula for orders saved
        before the per-item feature existed.
        """
        # Prefer per-item discounts (only when the new engine ran —
        # detected by discount_source being set on any top-level item)
        item_sum = 0.0
        has_item_discounts = False
        for i in self.top_level_items:
            src = getattr(i, 'discount_source', None)
            if src is not None:
                has_item_discounts = True
                item_sum += float(getattr(i, 'applied_discount_amount', 0.0) or 0.0)

        if has_item_discounts:
            return round(item_sum, 2)

        # Legacy fallback — no per-item data
        if self.discount_type == 'percent':
            pct = max(0.0, min(100.0, self.discount_percent or 0.0))
            return round(self.subtotal * (pct / 100.0), 2)
        return round(max(0.0, self.discount_amount or 0.0), 2)

    @property
    def final_total(self):
        return max(0.0, round(self.subtotal - self.discount_value, 2))

    @property
    def paid_amount(self):
        return sum((p.amount or 0.0) for p in self.payments)

    @property
    def balance_due(self):
        return max(0.0, self.final_total - self.paid_amount)

    @property
    def is_fully_paid(self):
        return self.balance_due <= 0.001

    @property
    def payment_status(self):
        # Nothing is owed (100pct discount) -> treat as paid
        if (self.final_total or 0) <= 0.001:
            return 'paid'
        if self.paid_amount <= 0.001:
            return 'unpaid'
        if self.is_fully_paid:
            return 'paid'
        return 'partial'

    def __repr__(self):
        return f'<Order {self.order_code} ({self.status})>'


class OrderItem(BaseModel):
    __tablename__ = 'order_items'

    order_id = db.Column(db.Integer, db.ForeignKey('orders.id'), nullable=False, index=True)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)

    price = db.Column(db.Float, default=0.0, nullable=False)

    parent_item_id = db.Column(
        db.Integer,
        db.ForeignKey('order_items.id', ondelete='CASCADE'),
        nullable=True,
        index=True,
    )
    sort_order = db.Column(db.Integer, default=0, nullable=False)

    # ---- Snapshot fields set at registration (per-item) ----
    reporting_date = db.Column(db.DateTime, nullable=True)
    sample_type    = db.Column(db.String(120), nullable=True)
    company_rate   = db.Column(db.Float, nullable=True)

    # ---- Per-item discount (audit) ----
    # Records the actual discount applied to this line item after
    # any per-test cap (e.g. outsourced tests) is enforced.
    applied_discount_pct    = db.Column(db.Float, nullable=False, default=0.0)
    applied_discount_amount = db.Column(db.Float, nullable=False, default=0.0)
    discount_source         = db.Column(db.String(20), nullable=True)
    # ^ 'global' = took the order-level %, 'capped' = capped by test policy,
    #   'none' = no discount, NULL = legacy row before this feature.

    result_value = db.Column(db.String(200), nullable=True)
    result_notes = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), default='pending', nullable=False)

    # ---------- Per-item verification (NEW) ----------
    verified_at = db.Column(db.DateTime, nullable=True)
    verified_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    # Per-item correction note (NEW) — pathologist sends back a specific test
    correction_note = db.Column(db.Text, nullable=True)
    correction_at = db.Column(db.DateTime, nullable=True)
    correction_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    # ---- Reception/lab action + free-text comment (Daily Ledger) ----
    # `status` above stores the selected action key
    # (in_process / sample_to_come / test_delayed / problem_in_sample /
    # sample_repeat / patient_refused). action_note holds the comment.
    action_note = db.Column(db.Text, nullable=True)
    is_delayed = db.Column(db.Boolean, nullable=False, default=False)

    test = db.relationship('Test')
    verified_by = db.relationship('User', foreign_keys=[verified_by_id])
    correction_by = db.relationship('User', foreign_keys=[correction_by_id])

    children = db.relationship(
        'OrderItem',
        backref=db.backref('parent', remote_side='OrderItem.id'),
        cascade='all, delete-orphan',
        order_by='OrderItem.sort_order',
        single_parent=True,
    )

    @property
    def is_child(self):
        return self.parent_item_id is not None

    @property
    def is_parent(self):
        return self.parent_item_id is None and len(self.children) > 0

    @property
    def has_children(self):
        return len(self.children) > 0

    @property
    def is_billable(self):
        return self.parent_item_id is None

    @property
    def is_panel(self):
        return bool(self.test and self.test.is_panel)

    # ---------- Result completeness ----------
    @property
    def all_children_have_results(self):
        """True when a panel has at least one real (non-header) child value.

        The name is legacy. Real rule: a panel counts as "worked on" as soon
        as ONE of its non-header children has a value. Blanks in a saved panel
        are intentional (e.g. a urine test where some params are N/A).

        Section headers ("**PHYSICAL EXAMINATION" etc. or tests with the
        'heading' result format) are layout markers and never count.
        """
        if not self.has_children:
            return False
        data_children = [
            c for c in self.children
            if c.test is not None
            and not (c.test.name or '').strip().startswith('**')
            and not getattr(c.test, 'is_heading', False)
        ]
        if not data_children:
            return False
        # Any non-empty child value makes the panel complete.
        return any((c.result_value or '').strip() for c in data_children)

    @property
    def has_result(self):
        """True if this item (or every child, for a panel) has a result.

        Standalone items may store their data either in result_value
        (simple tests) or in the Result row (culture / PCR / microscopy).
        """
        if self.has_children:
            # Panel is complete only when at least one child has real data.
            if self.result_value:
                return True
            try:
                from modules.results.models import Result
                r = Result.query.filter_by(order_item_id=self.id).first()
                if r is not None and _result_has_data(r):
                    return True
            except Exception:
                pass
            return self.all_children_have_results
        if self.result_value:
            return True
        try:
            from modules.results.models import Result
            r = Result.query.filter_by(order_item_id=self.id).first()
            if r is not None:
                if (getattr(r, 'value', None)
                        or getattr(r, 'result_type', None)
                        or getattr(r, 'culture_specimen', None)
                        or getattr(r, 'culture_bacteria_ids', None)
                        or getattr(r, 'culture_growth_1', None)
                        or getattr(r, 'culture_comments_txt', None)):
                    return True
        except Exception:
            pass
        return False

    # ---------- Verification state ----------
    @property
    def is_verified(self):
        """True only for top-level items verified by a pathologist.

        Panel children are never verified individually — only the
        top-level panel is. A standalone top-level test verifies itself.
        """
        if self.is_child:
            return False
        return self.verified_at is not None

    @property
    def is_verifiable(self):
        """True if this item has a result and could be verified.

        - Panel: all children have results
        - Standalone: own result_value is set
        """
        if self.is_child:
            return False
        if self.has_children:
            # Panel is verifiable if any child has data OR the panel itself
            # has a Result row with real data.
            if self.result_value:
                return True
            try:
                from modules.results.models import Result
                r = Result.query.filter_by(order_item_id=self.id).first()
                if r is not None and _result_has_data(r):
                    return True
            except Exception:
                pass
            return any(bool(c.result_value) for c in self.children)
        return self.has_result

    @property
    def needs_correction(self):
        """True if the pathologist sent this specific item back."""
        return bool(self.correction_note) and not self.is_verified


    def __repr__(self):
        kind = 'CHILD' if self.is_child else 'TOP'
        return f'<OrderItem {kind} test={self.test_id} price={self.price}>'


class TestActivityLog(BaseModel):
    """Per-test audit trail shown in the Daily Ledger / Reports
    'test comments' popup. One row per lifecycle event."""
    __tablename__ = 'test_activity_log'

    order_item_id = db.Column(
        db.Integer,
        db.ForeignKey('order_items.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    action = db.Column(db.String(60), nullable=False)
    comments = db.Column(db.Text, nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    username = db.Column(db.String(80), nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)

    order_item = db.relationship('OrderItem', backref='activity_logs')
    user = db.relationship('User', foreign_keys=[user_id])
