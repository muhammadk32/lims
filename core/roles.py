"""
Central place for role definitions and permission checks.
Import: from core.roles import Role, has_permission

Each user has a *role* (their designation, e.g. receptionist) which provides
a default set of duties. An admin can additionally override duties per user
via User.permissions (custom list) — see User.can().
"""

class Role:
    ADMIN         = 'admin'
    DOCTOR        = 'doctor'
    TECHNICIAN    = 'technician'
    TECHNOLOGIST  = 'technologist'
    RECEPTIONIST  = 'receptionist'

    CHOICES = [ADMIN, DOCTOR, TECHNICIAN, TECHNOLOGIST, RECEPTIONIST]

    LABELS = {
        ADMIN:         'Administrator',
        DOCTOR:        'Doctor',
        TECHNICIAN:    'Lab Technician',
        TECHNOLOGIST:  'Lab Technologist',
        RECEPTIONIST:  'Receptionist',
    }


_ALL = {Role.ADMIN, Role.DOCTOR, Role.TECHNICIAN, Role.TECHNOLOGIST, Role.RECEPTIONIST}
_LAB_STAFF = {Role.ADMIN, Role.TECHNICIAN, Role.TECHNOLOGIST}
_FRONT_DESK = {Role.ADMIN, Role.RECEPTIONIST}


# ---------- Permission matrix (role defaults) ----------
# When a user has no custom duty list, these role defaults apply.
PERMISSIONS = {
    # ---- Patients ----
    'view_patients':          set(_ALL),
    'create_patient':         {Role.ADMIN, Role.RECEPTIONIST},
    'edit_patient':           {Role.ADMIN, Role.RECEPTIONIST},
    'delete_patient':         {Role.ADMIN},

    # ---- Orders & Registration ----
    'view_orders':            set(_ALL),
    'create_order':           {Role.ADMIN, Role.DOCTOR, Role.RECEPTIONIST},
    'update_order_status':    set(_LAB_STAFF),
    'cancel_order':           {Role.ADMIN},
    'manage_orders':          {Role.ADMIN},          # unlock / restore orders

    # ---- Laboratory workflow ----
    'receive_samples':        set(_LAB_STAFF),
    'process_tests':          set(_LAB_STAFF),
    'verify_results':         {Role.ADMIN, Role.DOCTOR},

    # ---- Results & Reports ----
    'view_results':           set(_ALL),
    'enter_results':          set(_LAB_STAFF),
    'view_reports':           set(_ALL),
    'view_analytics':         {Role.ADMIN, Role.DOCTOR, Role.RECEPTIONIST},

    # ---- Billing & Finance ----
    'view_billing':           set(_FRONT_DESK),
    'record_payment':         set(_FRONT_DESK),
    'delete_payment':         {Role.ADMIN},
    'view_revenue_reports':   {Role.ADMIN},

    # ---- Lab Test Catalog ----
    'view_tests':             set(_ALL),
    'manage_tests':           {Role.ADMIN},           # create/edit/archive tests
    'manage_test_settings':   {Role.ADMIN},           # formats, categories, units, panels, bulk

    # ---- Administration ----
    'manage_users':           {Role.ADMIN},
    'view_audit_log':         {Role.ADMIN},
    'manage_settings':        {Role.ADMIN},           # branding, report page setup, printers
    'manage_signatures':      {Role.ADMIN},           # report signature panel
    'manage_referrals':       {Role.ADMIN},           # referral doctors & partner labs
    'manage_lab_content':     {Role.ADMIN},           # antibiotics, culture labels, PCR templates
    'manage_reception_form':  {Role.ADMIN},           # reception/order form fields
}


# ============================================================
# DUTY CATALOG — grouped list shown on the user duties page.
# Each entry: (permission_key, short label, description)
# ============================================================
PERMISSION_GROUPS = [
    {
        'key': 'patients',
        'label': 'Patients',
        'duties': [
            ('view_patients',    'View Patients',      'Browse patient directory, profiles and history'),
            ('create_patient',   'Create Patients',    'Register new patient records'),
            ('edit_patient',     'Edit Patients',      'Modify patient details'),
            ('delete_patient',   'Delete Patients',    'Archive / remove patient records'),
        ],
    },
    {
        'key': 'orders',
        'label': 'Orders & Registration',
        'duties': [
            ('view_orders',         'View Orders',          'Daily ledger, order details and printing'),
            ('create_order',        'Create Orders',        'Patient registration / new test orders'),
            ('update_order_status', 'Update Order Status',  'Collect samples, start/finish tests, dispatch'),
            ('cancel_order',        'Cancel Orders',        'Cancel an order'),
            ('manage_orders',       'Manage Orders',        'Unlock orders for editing, restore cancelled orders'),
        ],
    },
    {
        'key': 'laboratory',
        'label': 'Laboratory',
        'duties': [
            ('receive_samples', 'Receive Samples',  'Sample receiving queue — mark samples received'),
            ('process_tests',   'Process Tests',    'Test in-process queue — start / move tests'),
            ('verify_results',  'Verify Results',   'Verification queue — approve or send back reports'),
        ],
    },
    {
        'key': 'results',
        'label': 'Results & Reports',
        'duties': [
            ('view_results', 'View Results',   'Open result screens and patient result history'),
            ('enter_results', 'Enter Results', 'Enter / edit test results (incl. PCR & culture)'),
            ('view_reports', 'View Reports',   'Test reports, printouts and patient reports'),
            ('view_analytics', 'View Analytics', 'Analytics, daily summaries, due & commission reports'),
        ],
    },
    {
        'key': 'billing',
        'label': 'Billing & Finance',
        'duties': [
            ('view_billing',           'View Billing',      'Cash summary, invoices and payments list'),
            ('record_payment',         'Record Payments',   'Add or remove payments on orders'),
            ('delete_payment',         'Delete Payments',   'Delete recorded payments'),
            ('view_revenue_reports',   'Revenue Reports',   'Revenue and financial analytics'),
        ],
    },
    {
        'key': 'tests',
        'label': 'Lab Test Catalog',
        'duties': [
            ('view_tests',           'View Test Catalog',  'Browse the list of available lab tests'),
            ('manage_tests',         'Manage Tests',       'Create, edit, pause or archive tests'),
            ('manage_test_settings', 'Test Settings',      'Formats, categories, units, panels, rate lists, bulk tools'),
        ],
    },
    {
        'key': 'administration',
        'label': 'Administration & Settings',
        'duties': [
            ('manage_users',          'Manage Users',          'Create users and assign their duties'),
            ('view_audit_log',        'View Audit Log',        'See the system activity log'),
            ('manage_reception_form', 'Reception Form Setup',   'Customize fields on the patient registration form'),
            ('manage_settings',       'System Settings',       'Lab branding, report page setup and printers'),
            ('manage_signatures',     'Report Signatures',     'Doctor / staff signature panel on printed reports'),
            ('manage_referrals',      'Referrals & Labs',      'Referral doctors, commissions and partner laboratories'),
            ('manage_lab_content',    'Lab Content',           'Antibiotics, culture labels and PCR templates'),
        ],
    },
]


def has_permission(role: str, permission: str) -> bool:
    """Return True if role is allowed the permission (role defaults)."""
    if not role or not permission:
        return False
    allowed = PERMISSIONS.get(permission, set())
    return role in allowed


def permissions_for_role(role: str) -> set:
    """Return the set of permission keys a role gets by default."""
    return {k for k, roles in PERMISSIONS.items() if role in roles}


def all_permission_keys():
    """Flat list of every valid permission key."""
    return [key for group in PERMISSION_GROUPS for key, _label, _desc in group['duties']]
