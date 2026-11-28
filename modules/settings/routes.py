import os
import uuid

from flask import (
    Blueprint, render_template, redirect, url_for, flash,
    current_app, request,
)
from flask_login import login_required, current_user

from extensions import db
from core.models import LabSettings
from modules.settings.forms import BrandingForm

settings_bp = Blueprint(
    'settings',
    __name__,
    template_folder='../../templates/settings',
)

ALLOWED_EXT = {'png', 'jpg', 'jpeg', 'svg', 'webp'}


def _can(permission):
    """Return True if the current user holds the given duty."""
    if not current_user.is_authenticated:
        return False
    fn = getattr(current_user, 'can', None)
    return bool(fn and fn(permission))


@settings_bp.route('/branding-legacy')
@login_required
def branding_redirect():
    from flask import redirect, url_for
    return redirect(url_for('settings.report_setup'), code=301)


@settings_bp.route('/branding', methods=['GET', 'POST'])
@login_required
def branding():
    if not _can('manage_settings'):
        flash('You do not have permission to edit branding.', 'danger')
        return redirect(url_for('dashboard.index'))

    settings = LabSettings.get()
    form = BrandingForm(obj=settings)

    if form.validate_on_submit():
        # --- Basic fields ---
        settings.lab_name = (form.lab_name.data or '').strip()
        settings.tagline = form.tagline.data or ''
        settings.address = form.address.data or ''
        settings.phone = form.phone.data or ''
        settings.email = form.email.data or ''
        settings.website = form.website.data or ''
        settings.license_no = form.license_no.data or ''
        settings.footer_note = form.footer_note.data or ''
        settings.primary_color = (form.primary_color.data or '#0d6efd').strip()
        settings.header_style = (form.header_style.data or 'centered').strip()
        settings.header_logo_size    = (form.header_logo_size.data or 'medium').strip()
        settings.header_show_divider = bool(form.header_show_divider.data)
        settings.header_divider_color= (form.header_divider_color.data or '').strip() or None
        settings.header_show_contact = bool(form.header_show_contact.data)

        # --- Logo upload ---
        file = request.files.get('logo')
        if file and file.filename:
            ext = file.filename.rsplit('.', 1)[-1].lower()
            if ext not in ALLOWED_EXT:
                flash('Unsupported file type. Use png/jpg/svg/webp.', 'danger')
                return render_template('branding.html', form=form, settings=settings)

            # Delete old logo
            if settings.logo_filename:
                old_path = os.path.join(
                    current_app.root_path, 'static', 'uploads', 'branding',
                    settings.logo_filename,
                )
                if os.path.exists(old_path):
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass

            # Save new logo with unique name
            new_name = f'logo_{uuid.uuid4().hex[:12]}.{ext}'
            save_dir = os.path.join(
                current_app.root_path, 'static', 'uploads', 'branding'
            )
            os.makedirs(save_dir, exist_ok=True)
            file.save(os.path.join(save_dir, new_name))
            settings.logo_filename = new_name

        db.session.commit()
        flash('Branding updated successfully.', 'success')
        return redirect(url_for('settings.branding'))

    return render_template('branding.html', form=form, settings=settings)


@settings_bp.route('/branding/remove-logo', methods=['POST'])
@login_required
def remove_logo():
    if not _can('manage_settings'):
        flash('Not allowed.', 'danger')
        return redirect(url_for('dashboard.index'))

    settings = LabSettings.get()
    if settings.logo_filename:
        old_path = os.path.join(
            current_app.root_path, 'static', 'uploads', 'branding',
            settings.logo_filename,
        )
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass
        settings.logo_filename = None
        db.session.commit()
        flash('Logo removed.', 'info')

    return redirect(url_for('settings.branding'))
# ============================================================
# REPORT SIGNATURES — panel of doctors/staff on printed reports
# ============================================================
from core.models import ReportSignature


@settings_bp.route('/report-signatures')
@login_required
def report_signatures():
    if not _can('manage_signatures'):
        flash('You do not have permission to manage report signatures.', 'danger')
        return redirect(url_for('dashboard.index'))

    sigs = ReportSignature.query.order_by(
        ReportSignature.sort_order, ReportSignature.id
    ).all()
    from modules.tests.models import LabDepartment
    depts = LabDepartment.query.filter_by(is_active=True).order_by(LabDepartment.name).all()
    return render_template('report_signatures.html', signatures=sigs, departments=depts)


@settings_bp.route('/report-signatures/create', methods=['POST'])
@login_required
def report_signature_create():
    if not _can('manage_signatures'):
        return {'ok': False, 'error': 'Not allowed'}, 403

    name = (request.form.get('name') or '').strip()
    quals = (request.form.get('qualifications') or '').strip()
    desig = (request.form.get('designation') or '').strip()

    if not name:
        flash('Name is required.', 'danger')
        return redirect(url_for('settings.report_signatures'))

    # Place new signature at end
    max_order = db.session.query(
        db.func.coalesce(db.func.max(ReportSignature.sort_order), 0)
    ).scalar()

    dept_ids = []
    for v in request.form.getlist('departments'):
        try:
            dept_ids.append(int(v))
        except (ValueError, TypeError):
            pass

    sig = ReportSignature(
        name=name,
        qualifications=quals or None,
        designation=desig or None,
        sort_order=max_order + 1,
        is_active=True,
        departments=dept_ids or None,
    )
    db.session.add(sig)
    db.session.commit()

    flash(f'Signature "{name}" added.', 'success')
    return redirect(url_for('settings.report_signatures'))


@settings_bp.route('/report-signatures/<int:sig_id>/update', methods=['POST'])
@login_required
def report_signature_update(sig_id):
    if not _can('manage_signatures'):
        return {'ok': False, 'error': 'Not allowed'}, 403

    sig = ReportSignature.query.get_or_404(sig_id)

    name = (request.form.get('name') or '').strip()
    quals = (request.form.get('qualifications') or '').strip()
    desig = (request.form.get('designation') or '').strip()

    if not name:
        flash('Name is required.', 'danger')
        return redirect(url_for('settings.report_signatures'))

    dept_ids = []
    for v in request.form.getlist('departments'):
        try:
            dept_ids.append(int(v))
        except (ValueError, TypeError):
            pass

    sig.name = name
    sig.qualifications = quals or None
    sig.designation = desig or None
    sig.departments = dept_ids or None
    db.session.commit()

    flash(f'Signature "{name}" updated.', 'success')
    return redirect(url_for('settings.report_signatures'))


@settings_bp.route('/report-signatures/<int:sig_id>/toggle', methods=['POST'])
@login_required
def report_signature_toggle(sig_id):
    if not _can('manage_signatures'):
        return {'ok': False, 'error': 'Not allowed'}, 403

    sig = ReportSignature.query.get_or_404(sig_id)
    sig.is_active = not sig.is_active
    db.session.commit()

    flash(
        f'Signature "{sig.name}" {"shown" if sig.is_active else "hidden"}.',
        'info',
    )
    return redirect(url_for('settings.report_signatures'))


@settings_bp.route('/report-signatures/<int:sig_id>/delete', methods=['POST'])
@login_required
def report_signature_delete(sig_id):
    if not _can('manage_signatures'):
        return {'ok': False, 'error': 'Not allowed'}, 403

    sig = ReportSignature.query.get_or_404(sig_id)
    name = sig.name
    db.session.delete(sig)
    db.session.commit()

    flash(f'Signature "{name}" deleted.', 'info')
    return redirect(url_for('settings.report_signatures'))


@settings_bp.route('/report-signatures/<int:sig_id>/move/<direction>', methods=['POST'])
@login_required
def report_signature_move(sig_id, direction):
    if not _can('manage_signatures'):
        return {'ok': False, 'error': 'Not allowed'}, 403

    sig = ReportSignature.query.get_or_404(sig_id)

    if direction == 'up':
        other = (
            ReportSignature.query
            .filter(ReportSignature.sort_order < sig.sort_order)
            .order_by(ReportSignature.sort_order.desc())
            .first()
        )
    elif direction == 'down':
        other = (
            ReportSignature.query
            .filter(ReportSignature.sort_order > sig.sort_order)
            .order_by(ReportSignature.sort_order.asc())
            .first()
        )
    else:
        other = None

    if other:
        sig.sort_order, other.sort_order = other.sort_order, sig.sort_order
        db.session.commit()

    return redirect(url_for('settings.report_signatures'))

# ============================================================
# Referrals + Commission
# ============================================================
@settings_bp.route('/referrals')
@login_required
def referrals():
    """List all referrals with inline commission editor."""
    if not _can('manage_referrals'):
        flash('You do not have permission to manage referrals.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.referrals.models import Referral
    from flask import request as _rq

    q_search = _rq.args.get('q', '').strip()
    query = Referral.query
    if q_search:
        query = query.filter(Referral.name.ilike(f'%{q_search}%'))
    rows = query.order_by(Referral.name.asc()).all()

    return render_template(
        'settings/referrals.html',
        rows=rows,
        q_search=q_search,
    )


@settings_bp.route('/referrals/<int:rid>/commission', methods=['POST'])
@login_required
def referral_commission(rid):
    """Update one referral's commission percent."""
    if not _can('manage_referrals'):
        flash('You do not have permission to manage referrals.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.referrals.models import Referral
    from extensions import db
    from flask import request as _rq, flash, redirect, url_for

    ref = Referral.query.get_or_404(rid)
    try:
        pct = float(_rq.form.get('commission_percent', 0))
    except (ValueError, TypeError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))
    ref.commission_percent = pct
    db.session.commit()
    flash(f'Commission updated for {ref.name}: {pct:.1f}%', 'success')
    return redirect(url_for('settings.referrals'))


@settings_bp.route('/referrals/<int:rid>/delete', methods=['POST'])
@login_required
def referral_delete(rid):
    """Remove a referral suggestion (safe — orders keep their referred_by_name)."""
    if not _can('manage_referrals'):
        flash('You do not have permission to manage referrals.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.referrals.models import Referral
    from extensions import db
    from flask import flash, redirect, url_for

    ref = Referral.query.get_or_404(rid)
    name = ref.name
    db.session.delete(ref)
    db.session.commit()
    flash(f'Referral "{name}" removed from suggestions.', 'info')
    return redirect(url_for('settings.referrals'))


@settings_bp.route('/referrals/create', methods=['POST'])
@login_required
def referral_create():
    """Add a new referral. Available in the registration typeahead immediately."""
    if not _can('manage_referrals'):
        flash('You do not have permission to manage referrals.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.referrals.models import Referral
    from extensions import db
    from flask import request as _rq, flash, redirect, url_for
    from sqlalchemy import func

    name = (_rq.form.get('name') or '').strip()
    clinic = (_rq.form.get('clinic') or '').strip()
    phone = (_rq.form.get('phone') or '').strip()
    try:
        pct = float(_rq.form.get('commission_percent', 0) or 0)
    except (ValueError, TypeError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))

    if not name:
        flash('Referral name is required.', 'warning')
        return redirect(url_for('settings.referrals'))

    existing = Referral.query.filter(
        func.lower(Referral.name) == name.lower()
    ).first()
    if existing:
        flash(f'Referral "{name}" already exists.', 'warning')
        return redirect(url_for('settings.referrals'))

    ref = Referral(
        name=name,
        clinic=clinic or None,
        phone=phone or None,
        times_used=0,
        commission_percent=pct,
    )
    db.session.add(ref)
    db.session.commit()
    flash(f'Referral "{name}" added. It will appear in the registration form.', 'success')
    return redirect(url_for('settings.referrals'))


@settings_bp.route('/referrals/recalculate', methods=['POST'])
@login_required
def referrals_recalculate():
    """Backfill commission on existing orders using current referral %."""
    if not _can('manage_referrals'):
        flash('You do not have permission to manage referrals.', 'danger')
        return redirect(url_for('dashboard.index'))
    from datetime import datetime as _dt
    from flask import flash, redirect, url_for

    d_from_str = request.form.get('date_from', '').strip()
    d_to_str = request.form.get('date_to', '').strip()
    d_from = d_to = None
    try:
        if d_from_str:
            d_from = _dt.strptime(d_from_str, '%Y-%m-%d').date()
        if d_to_str:
            d_to = _dt.strptime(d_to_str, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        pass

    from modules.orders.services import recalculate_commissions
    updated, total = recalculate_commissions(d_from, d_to)
    flash(
        f'Recalculated commission for {updated} order(s). '
        f'Total commission: {total:.2f}.',
        'success',
    )
    return redirect(url_for('settings.referrals'))

# ============================================================
# Antibiotics admin (master list for Culture & Sensitivity)
# ============================================================
@settings_bp.route('/antibiotics', methods=['GET', 'POST'])
@login_required
def antibiotics_list():
    if not _can('manage_lab_content'):
        flash('You do not have permission to manage lab content.', 'danger')
        return redirect(url_for('dashboard.index'))

    from core.models import Antibiotic

    if request.method == 'POST':
        # add
        name = (request.form.get('name') or '').strip()
        short = (request.form.get('short_name') or '').strip() or None
        grp = (request.form.get('group') or '').strip() or None
        if name:
            if Antibiotic.query.filter_by(name=name).first():
                flash(f'"{name}" already exists.', 'warning')
            else:
                Antibiotic.query.session.add(Antibiotic(name=name, short_name=short, group=grp, sort_order=(Antibiotic.query.count() + 1), is_active=True))
                db.session.commit()
                flash(f'Antibiotic "{name}" added.', 'success')
        return redirect(url_for('settings.antibiotics_list'))

    q = (request.args.get('q') or '').strip()
    query = Antibiotic.query
    if q:
        like = f'%{q}%'
        from sqlalchemy import or_
        query = query.filter(or_(
            Antibiotic.name.ilike(like),
            Antibiotic.short_name.ilike(like),
            Antibiotic.group.ilike(like),
        ))
    items = query.order_by(Antibiotic.group.asc(), Antibiotic.sort_order.asc()).all()

    # Distinct groups for dropdown
    all_items = Antibiotic.query.all()
    groups = sorted({(a.group or '').strip() for a in all_items if a.group and a.group.strip()})
    return render_template('settings/antibiotics.html', items=items, groups=groups, q=q)


@settings_bp.route('/antibiotics/<int:ab_id>/toggle', methods=['POST'])
@login_required
def antibiotic_toggle(ab_id):
    if not _can('manage_lab_content'):
        flash('Not allowed.', 'danger')
        return redirect(url_for('dashboard.index'))
    from core.models import Antibiotic
    a = Antibiotic.query.get_or_404(ab_id)
    a.is_active = not a.is_active
    db.session.commit()
    flash('Antibiotic updated.', 'success')
    return redirect(url_for('settings.antibiotics_list'))


@settings_bp.route('/antibiotics/<int:ab_id>/delete', methods=['POST'])
@login_required
def antibiotic_delete(ab_id):
    if not _can('manage_lab_content'):
        flash('Not allowed.', 'danger')
        return redirect(url_for('dashboard.index'))
    from core.models import Antibiotic
    a = Antibiotic.query.get_or_404(ab_id)
    db.session.delete(a)
    db.session.commit()
    flash('Antibiotic deleted.', 'info')
    return redirect(url_for('settings.antibiotics_list'))

# ============================================================
# Culture report label settings
# ============================================================
@settings_bp.route('/culture-labels', methods=['GET', 'POST'])
@login_required
def culture_labels():
    if not _can('manage_lab_content'):
        flash('You do not have permission to change culture labels.', 'danger')
        return redirect(url_for('dashboard.index'))

    from core.models import LabSettings
    settings = LabSettings.get()
    if not settings:
        settings = LabSettings()
        db.session.add(settings)
        db.session.commit()

    if request.method == 'POST':
        settings.culture_report_title      = (request.form.get('culture_report_title') or '').strip() or 'MICROBIOLOGY REPORT'
        settings.culture_specimen_label    = (request.form.get('culture_specimen_label') or '').strip() or 'SPECIMEN'
        settings.culture_prefix_label      = (request.form.get('culture_prefix_label') or '').strip() or 'CULTURE'
        settings.culture_legend_text       = (request.form.get('culture_legend_text') or '').strip() or 'S= Sensitive  I= Intermediate  R= Resistant'
        settings.culture_comments_label    = (request.form.get('culture_comments_label') or '').strip() or 'COMMENTS'
        settings.culture_antibiotic_header = (request.form.get('culture_antibiotic_header') or '').strip() or 'Antibiotic Sensitivity'
        settings.culture_bacteria_header   = (request.form.get('culture_bacteria_header') or '').strip() or 'Bacteria'
        db.session.commit()
        flash('Culture report labels updated.', 'success')
        return redirect(url_for('settings.culture_labels'))

    return render_template('settings/culture_labels.html', settings=settings)

@settings_bp.route('/antibiotics/<int:ab_id>/edit', methods=['POST'])
@login_required
def antibiotic_edit(ab_id):
    if not _can('manage_lab_content'):
        flash('Not allowed.', 'danger')
        return redirect(url_for('dashboard.index'))
    from core.models import Antibiotic
    a = Antibiotic.query.get_or_404(ab_id)
    new_name  = (request.form.get('name') or '').strip()
    new_short = (request.form.get('short_name') or '').strip() or None
    new_group = (request.form.get('group') or '').strip() or None
    if new_name:
        a.name = new_name
        a.short_name = new_short
        a.group = new_group
        db.session.commit()
        flash(f'Antibiotic "{new_name}" updated.', 'success')
    return redirect(url_for('settings.antibiotics_list'))


# ============================================================
# PCR TEMPLATES — per-test Methodology / Suggestion / Interp / Comments
# ============================================================
@settings_bp.route('/pcr-templates', methods=['GET', 'POST'])
@login_required
def pcr_templates():
    if not _can('manage_lab_content'):
        flash('You do not have permission to manage PCR templates.', 'danger')
        return redirect(url_for('dashboard.index'))

    from modules.tests.models import Test, PcrTemplate

    pcr_tests = (Test.query
                 .filter(Test.result_format.in_(['pcr', 'molecular']))
                 .order_by(Test.name)
                 .all())

    selected_id = request.args.get('test_id', type=int) \
                  or request.form.get('test_id', type=int)
    selected = None
    tpl = None
    if selected_id:
        selected = Test.query.get(selected_id)
        if selected:
            tpl = PcrTemplate.query.filter_by(test_id=selected_id).first()

    if request.method == 'POST' and selected:
        if tpl is None:
            tpl = PcrTemplate(test_id=selected.id)
            db.session.add(tpl)

        def _clean(v):
            v = (v or '').strip()
            if v.lower() in ('none', 'null', 'undefined'):
                return None
            return v or None

        tpl.methodology_html    = _clean(request.form.get('methodology_html'))
        tpl.suggestion_html     = _clean(request.form.get('suggestion_html'))
        tpl.interpretation_html = _clean(request.form.get('interpretation_html'))
        tpl.comments_html       = _clean(request.form.get('comments_html'))
        tpl.layout_html         = _clean(request.form.get('layout_html'))
        db.session.commit()

        flash(f'PCR template saved for {selected.name}.', 'success')
        return redirect(url_for('settings.pcr_templates', test_id=selected.id))

    return render_template(
        'settings/pcr_templates.html',
        pcr_tests=pcr_tests,
        selected=selected,
        tpl=tpl,
    )


# ============================================================
# LABORATORIES — external labs / companies
# ============================================================
@settings_bp.route('/laboratories')
@login_required
def laboratories():
    if not _can('manage_referrals'):
        flash('You do not have permission to manage laboratories.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.tests.models import RateCategory
    from modules.laboratories.models import Laboratory
    from flask import request as _rq

    q_search = _rq.args.get('q', '').strip()
    # view=ref (Administration → Reference Labs)
    # view=out (Lab Test Settings → Outsource Labs)
    # view=all (default, shows both panels)
    view = (_rq.args.get('view') or 'ref').strip().lower()
    if view not in ('all', 'ref', 'out'):
        view = 'ref'

    base = Laboratory.query
    if q_search:
        base = base.filter(Laboratory.name.ilike(f'%{q_search}%'))

    rows_ref = (base.filter(Laboratory.is_partner_lab == False)  # noqa: E712
                    .order_by(Laboratory.name.asc()).all())
    rows_out = (base.filter(Laboratory.is_partner_lab == True)   # noqa: E712
                    .order_by(Laboratory.name.asc()).all())

    return render_template('settings/laboratories.html',
                           rows_ref=rows_ref,
                           rows_out=rows_out,
                           q_search=q_search,
                           view_type='all',
                           view=view,
                             rate_categories=RateCategory.query.filter_by(is_active=True).order_by(RateCategory.code.asc()).all())


@settings_bp.route('/laboratories/create', methods=['POST'])
@login_required
def laboratory_create():
    if not _can('manage_referrals'):
        flash('You do not have permission to manage laboratories.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.laboratories.models import Laboratory
    from extensions import db
    from flask import request as _rq, flash, redirect, url_for
    from sqlalchemy import func

    name = (_rq.form.get('name') or '').strip()
    if not name:
        flash('Laboratory name is required.', 'warning')
        return redirect(url_for('settings.laboratories', view=(request.form.get('view') or request.args.get('view') or 'ref')))

    existing = Laboratory.query.filter(func.lower(Laboratory.name) == name.lower()).first()
    if existing:
        flash(f'Laboratory "{name}" already exists.', 'warning')
        return redirect(url_for('settings.laboratories', view=(request.form.get('view') or request.args.get('view') or 'ref')))
    def _i(k):
        try:
            return int(_rq.form.get(k) or 0) or None
        except (ValueError, TypeError):
            return None

    def _f(k):
        try:
            return float(_rq.form.get(k, 0) or 0)
        except (ValueError, TypeError):
            return 0.0

    lab = Laboratory(
        name=name,
        contact_person=(_rq.form.get('contact_person') or '').strip() or None,
        phone=(_rq.form.get('phone') or '').strip() or None,
        email=(_rq.form.get('email') or '').strip() or None,
        address=(_rq.form.get('address') or '').strip() or None,
        notes=(_rq.form.get('notes') or '').strip() or None,
        discount_percent=0.0,
        commission_percent=_f('commission_percent'),
        is_partner_lab=bool(_rq.form.get('is_partner_lab')),
        default_max_discount_percent=(
            _f('default_max_discount_percent')
            if _rq.form.get('default_max_discount_percent') else None
        ),
        is_active=True,
    )
    db.session.add(lab)
    db.session.commit()
    try:
        from modules.laboratories.services import sync_lab_rate_list
        sync_lab_rate_list(lab)
    except Exception as _e:
        db.session.rollback()
        print(f'[lab-create] rate list sync failed: {_e}')
    flash(f'Laboratory "{name}" added.', 'success')
    _view = 'out' if lab.is_partner_lab else 'ref'
    return redirect(url_for('settings.laboratories', view=_view))


@settings_bp.route('/laboratories/<int:lid>/edit', methods=['POST'])
@login_required
def laboratory_edit(lid):
    if not _can('manage_referrals'):
        flash('You do not have permission to manage laboratories.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.laboratories.models import Laboratory
    from extensions import db
    from flask import request as _rq, flash, redirect, url_for

    lab = Laboratory.query.get_or_404(lid)

    def _f(k, default=0.0):
        try:
            return float(_rq.form.get(k, default) or default)
        except (ValueError, TypeError):
            return default

    lab.name = (_rq.form.get('name') or lab.name).strip()
    lab.contact_person = (_rq.form.get('contact_person') or '').strip() or None
    lab.phone = (_rq.form.get('phone') or '').strip() or None
    lab.email = (_rq.form.get('email') or '').strip() or None
    lab.address = (_rq.form.get('address') or '').strip() or None
    lab.notes = (_rq.form.get('notes') or '').strip() or None
    # lab.discount_percent: read-only, derived from rate list (kept for fallback)
    lab.is_partner_lab = bool(_rq.form.get('is_partner_lab'))
    lab.default_max_discount_percent = (
        _f('default_max_discount_percent')
        if _rq.form.get('default_max_discount_percent') else None
    )
    lab.commission_percent = _f('commission_percent')
    db.session.commit()
    try:
        from modules.laboratories.services import sync_lab_rate_list
        sync_lab_rate_list(lab)
    except Exception as _e:
        db.session.rollback()
        print(f'[lab-edit] rate list sync failed: {_e}')
    flash(f'Laboratory "{lab.name}" updated.', 'success')
    return redirect(url_for('settings.laboratories', view=(request.form.get('view') or request.args.get('view') or 'ref')))


@settings_bp.route('/laboratories/<int:lid>/toggle', methods=['POST'])
@login_required
def laboratory_toggle(lid):
    if not _can('manage_referrals'):
        flash('You do not have permission to manage laboratories.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.laboratories.models import Laboratory
    from extensions import db
    from flask import flash, redirect, url_for

    lab = Laboratory.query.get_or_404(lid)
    lab.is_active = not lab.is_active
    db.session.commit()
    flash(f'Laboratory "{lab.name}" {"enabled" if lab.is_active else "disabled"}.', 'info')
    return redirect(url_for('settings.laboratories', view=(request.form.get('view') or request.args.get('view') or 'ref')))


@settings_bp.route('/laboratories/<int:lid>/delete', methods=['POST'])
@login_required
def laboratory_delete(lid):
    if not _can('manage_referrals'):
        flash('You do not have permission to manage laboratories.', 'danger')
        return redirect(url_for('dashboard.index'))
    from modules.laboratories.models import Laboratory
    from extensions import db
    from flask import flash, redirect, url_for

    lab = Laboratory.query.get_or_404(lid)
    name = lab.name
    db.session.delete(lab)
    db.session.commit()
    flash(f'Laboratory "{name}" removed.', 'info')
    return redirect(url_for('settings.laboratories', view=(request.form.get('view') or request.args.get('view') or 'ref')))


# ============================================================
# PRINTER SETTINGS — per print category
# ============================================================
@settings_bp.route('/printers', methods=['GET', 'POST'])
@login_required
def printers():
    if not _can('manage_settings'):
        flash('You do not have permission to manage printers.', 'danger')
        return redirect(url_for('dashboard.index'))
    from extensions import db
    from flask import request as _rq, flash, redirect, url_for
    from core.models import LabSettings

    s = LabSettings.get()
    if s is None:
        s = LabSettings()
        db.session.add(s)
        db.session.commit()

    if _rq.method == 'POST':
        s.printer_patient_bill = (_rq.form.get('printer_patient_bill') or '').strip() or None
        s.printer_lab_bill     = (_rq.form.get('printer_lab_bill')     or '').strip() or None
        s.printer_report       = (_rq.form.get('printer_report')       or '').strip() or None
        s.printer_barcode      = (_rq.form.get('printer_barcode')      or '').strip() or None
        db.session.commit()
        flash('Printer settings saved.', 'success')
        return redirect(url_for('settings.printers'))

    from core.printers import list_printers
    available = list_printers()
    return render_template('settings/printers.html', s=s, available=available)


# ============================================================
# REPORT PAGE SETUP
# ============================================================
@settings_bp.route('/report-setup', methods=['GET', 'POST'])
@login_required
def report_setup():
    if not _can('manage_settings'):
        flash('You do not have permission to manage report setup.', 'danger')
        return redirect(url_for('dashboard.index'))
    from extensions import db
    from flask import request as _rq, flash, redirect, url_for
    from core.models import LabSettings

    s = LabSettings.get()
    if s is None:
        s = LabSettings()
        db.session.add(s)
        db.session.commit()

    if _rq.method == 'POST':
        # ---- Branding / header (merged from /settings/branding) ----
        s.lab_name    = (_rq.form.get('lab_name') or s.lab_name or '').strip()
        s.tagline     = _rq.form.get('tagline') or ''
        s.address     = _rq.form.get('address') or ''
        s.phone       = _rq.form.get('phone') or ''
        s.email       = _rq.form.get('email') or ''
        s.website     = _rq.form.get('website') or ''
        s.license_no  = _rq.form.get('license_no') or ''
        s.footer_note = _rq.form.get('footer_note') or ''
        s.primary_color = (_rq.form.get('primary_color') or '#0d6efd').strip()
        s.header_style      = (_rq.form.get('header_style') or 'centered').strip()
        s.header_logo_size  = (_rq.form.get('header_logo_size') or 'medium').strip()
        s.header_show_divider = bool(_rq.form.get('header_show_divider'))
        s.header_show_contact = bool(_rq.form.get('header_show_contact'))
        s.header_divider_color = (_rq.form.get('header_divider_color') or '').strip() or None

        # ---- Logo upload ----
        file = _rq.files.get('logo')
        if file and file.filename:
            import os, uuid
            from flask import current_app
            ext = file.filename.rsplit('.', 1)[-1].lower()
            allowed = {'png', 'jpg', 'jpeg', 'svg', 'webp'}
            if ext not in allowed:
                flash('Unsupported logo format. Use png/jpg/svg/webp.', 'danger')
                return redirect(url_for('settings.report_setup'))
            # Delete old
            if s.logo_filename:
                old_path = os.path.join(current_app.root_path, 'static',
                                        'uploads', 'branding', s.logo_filename)
                if os.path.exists(old_path):
                    try: os.remove(old_path)
                    except OSError: pass
            new_name = f'logo_{uuid.uuid4().hex[:12]}.{ext}'
            save_dir = os.path.join(current_app.root_path, 'static',
                                    'uploads', 'branding')
            os.makedirs(save_dir, exist_ok=True)
            file.save(os.path.join(save_dir, new_name))
            s.logo_filename = new_name

        def _int(k, default):
            try:
                return int(_rq.form.get(k) or default)
            except (ValueError, TypeError):
                return default

        def _flt(k, default):
            try:
                return float(_rq.form.get(k) or default)
            except (ValueError, TypeError):
                return default

        def _str(k, default):
            return (_rq.form.get(k) or default).strip() or default

        s.report_page_size      = _str('report_page_size', 'A4')
        s.report_orientation    = _str('report_orientation', 'portrait')
        s.report_margin_top     = _flt('report_margin_top', 0.6)
        s.report_margin_bottom  = _flt('report_margin_bottom', 0.6)
        s.report_margin_left    = _flt('report_margin_left', 0.8)
        s.report_margin_right   = _flt('report_margin_right', 0.8)
        s.report_font_family    = _str('report_font_family', 'Helvetica')
        s.report_base_font_size = _int('report_base_font_size', 8)
        s.report_show_qr = bool(_rq.form.get('report_show_qr'))

        s.bill_page_size      = _str('bill_page_size', 'A4')
        s.bill_orientation    = _str('bill_orientation', 'portrait')
        s.bill_margin_top     = _flt('bill_margin_top', 0.5)
        s.bill_margin_bottom  = _flt('bill_margin_bottom', 0.5)
        s.bill_margin_left    = _flt('bill_margin_left', 0.5)
        s.bill_margin_right   = _flt('bill_margin_right', 0.5)
        s.bill_font_family    = _str('bill_font_family', 'Helvetica')
        s.bill_base_font_size = _int('bill_base_font_size', 8)

        s.label_page_size      = _str('label_page_size', 'A4')
        s.label_orientation    = _str('label_orientation', 'portrait')
        s.label_margin_top     = _flt('label_margin_top', 0.5)
        s.label_margin_bottom  = _flt('label_margin_bottom', 0.5)
        s.label_margin_left    = _flt('label_margin_left', 0.2)
        s.label_margin_right   = _flt('label_margin_right', 0.2)
        s.label_font_family    = _str('label_font_family', 'Helvetica')
        s.label_base_font_size = _int('label_base_font_size', 8)
        s.label_grid_cols      = _int('label_grid_cols', 3)
        s.label_grid_rows      = _int('label_grid_rows', 8)

        db.session.commit()
        flash('Report setup saved.', 'success')
        return redirect(url_for('settings.report_setup'))

    return render_template('settings/report_setup.html', s=s)


@settings_bp.route('/report-setup/preview')
@login_required
def report_setup_preview():
    if not _can('manage_settings'):
        flash('You do not have permission to manage report setup.', 'danger')
        return redirect(url_for('dashboard.index'))
    from flask import send_file
    from modules.reports.pdf.preview import build_preview_pdf
    buf = build_preview_pdf()
    return send_file(buf, mimetype='application/pdf',
                     download_name='report_preview.pdf',
                     as_attachment=False)
