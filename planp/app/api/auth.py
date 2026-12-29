import functools
import hmac
import secrets
from flask import Blueprint, abort, request, jsonify, redirect, session, url_for, current_app, g
from app import limiter  # noqa: F401  (kept for parity with sibling blueprints)

auth_bp = Blueprint('auth', __name__)


def _phases(blob):
    """Reform-canonical phases (M0 #421): prefer session_phases (Option C),
    fall back to the dual-emitted legacy effective_phases for pre-reform
    tokens. Plan is orthogonal (no patient data); 'planning' appears in both
    lists identically, so this is a consistency adoption, not a gate change."""
    return blob.get('session_phases') or blob.get('effective_phases') or []
# Rate limiting is set globally via RATELIMIT_DEFAULT='200/minute' in
# app/__init__.py. Per-view exemptions are added with @limiter.exempt
# where needed (e.g. /capability, /api/health).


# Service-key auth bypass: trusted sibling services may POST/PUT/DELETE
# without an SSO session by sending X-Source-Service + X-Service-Key.
# Each entry maps a recognised source-service name to the env var holding
# its expected key. Empty/unset key in config => that source is rejected.
# loader.pdhc was removed 2026-10-05. It named no repo — a bulk-concept loader
# identity run from the operator's machine — and held a live, never-rotated
# service key (created 2026-04-28, same batch as monitor.pdhc, #727) that
# bypassed SSO here. The operator judged the loader project not worth keeping.
#
# The two scripts that used it are now dead: plan.pdhc/tools/load_catalogue.py
# and sim.pdhc/concepts/load_to_plan.py. If bulk loading is ever needed again,
# mint a NEW identity under its own name with its own key, rather than reviving
# this one — reusing a retired credential is how the platform accumulated three
# orphan identities in the first place.
#: Service-key callers, each mapped to the config var holding its key AND
#: **the role that key grants** (#912).
#:
#: The role used to be implicit, and the implication was `admin`: a valid key
#: returned from `requires_role` before `min_role` was ever compared, so
#: `@requires_role('admin')` and `@requires_role('read_only')` were the same
#: decorator for a key holder. #736's own write-up noticed the symptom —
#: "a valid key skipped the SSO gate entirely" — and framed it as an SSO
#: bypass rather than as the role problem it is.
#:
#: Grant the NARROWEST role that works. `sim.pdhc` creates values, valuesets
#: and members, which are all `read_write`; nothing it does needs `admin`,
#: and the one admin route is `concepts.import_concepts` — bulk import into
#: the terminology store that cdr, gateway and ips all resolve codes against.
#:
#: Nothing gets `admin` here. A service that genuinely needs it should be
#: granted it visibly, which is the point of naming a role rather than
#: returning a boolean.
KNOWN_SERVICES = {
    # #931: narrowed read_write -> read_only. Every sim call to plan is a GET
    # (plandef_client, synthea_obs); the writes this grant was sized for came
    # from load_to_plan.py, dead since loader.pdhc was retired (#736).
    'sim.pdhc': ('SIM_PDHC_SERVICE_KEY', 'read_only'),
    # alert.pdhc's step 2.b-ii: registers the nineteen UMI selections — 19
    # ValueSets, 219 memberships, 218 distinct codes — and then asks
    # `$validate-code` per candidate on its own inflow gate.
    #
    # `read_write` and nothing more, measured: all 12 write routes in
    # `lookup_tables.py` are `read_write` and none is `admin`. One grant
    # covers the enumerating reads too, since level 2 >= level 1 — so alert
    # needs no second entry for `$expand` / `GET /ValueSet` after #913.
    #
    # Added only after #912 (a key used to grant `admin` regardless of
    # `min_role`) and #913 (registering a copyright-protected selection
    # behind a public `$expand`). Either one would have made this line a
    # mistake; both are closed.
    'alert.pdhc': ('ALERT_PDHC_SERVICE_KEY', 'read_write'),
    # #931: the READ consumers. Until these existed plan had no usable
    # machine-auth door, so every sibling read it unauthenticated by
    # necessity and the open reads were scaffolding for that absence.
    # `read_only` each, and one identity per running instance — cdr1/2/3
    # share a codebase but not a key, so a rotation or a log line names
    # one CDR rather than three. Who reads what was measured from plan's
    # nginx log and each client's code (2026-11-16), not assumed.
    'request.pdhc': ('REQUEST_PDHC_SERVICE_KEY', 'read_only'),
    'cdr.pdhc': ('CDR_PDHC_SERVICE_KEY', 'read_only'),
    'cdr2.pdhc': ('CDR2_PDHC_SERVICE_KEY', 'read_only'),
    'cdr3.pdhc': ('CDR3_PDHC_SERVICE_KEY', 'read_only'),
    'dashboard.pdhc': ('DASHBOARD_PDHC_SERVICE_KEY', 'read_only'),
    'onboard.pdhc': ('ONBOARD_PDHC_SERVICE_KEY', 'read_only'),
    'contract.pdhc': ('CONTRACT_PDHC_SERVICE_KEY', 'read_only'),
    'analyse.pdhc': ('ANALYSE_PDHC_SERVICE_KEY', 'read_only'),
    # #1011: the reader #931 missed. provider1's `plan_client` builds the
    # guided report form from /plandefinitions, /concepts and two lookup
    # reads, and it sent NO credential — measured in plan's read_shadow log
    # (75 unkeyed reads in two days, python-requests via the public name).
    # Its client is FAIL-SOFT, so gating those reads before this entry
    # existed would have reduced every provider form to text boxes with no
    # error anywhere. `read_only`, named for the running instance
    # (provider1), not the repo (provider.pdhc), per the rule above.
    'provider1.pdhc': ('PROVIDER1_PDHC_SERVICE_KEY', 'read_only'),
    # #1060 (record.pdhc stage 7, EEHRxF laboratory report): the export reads
    # ONE thing here -- `ConceptMap/$translate` from a platform concept GUID to
    # its canonical binding (LOINC / NPU / ...) -- because a result in cdr1
    # carries only `urn:pdhc:concept|<guid>` and the IG needs the standard
    # code. Every call is a GET, so read_only. NOT the same value as cdr's
    # RECORD_PDHC_SERVICE_KEY (record -> cdr1): one key per pair.
    'record.pdhc': ('RECORD_PDHC_SERVICE_KEY', 'read_only'),
}

#: Shared by both branches of `requires_role`, so the service path and the
#: SSO path compare the same scale. Two scales would be two policies.
ROLE_LEVELS = {'read_only': 1, 'read_write': 2, 'admin': 3}


def _service_key_outcome():
    """Look at incoming headers and decide:
        None  → no service-key headers present, fall through to SSO
        str   → valid key; the ROLE it grants, per KNOWN_SERVICES. Sets
                g.source_service and g.source_role.
        False → service-key headers present but invalid (signal 403)

    It used to return True, and `requires_role` returned on that before
    comparing `min_role` — so every role level was identical for a key
    holder (#912). Returning the role instead is what lets one comparison
    serve both branches.
    """
    source = request.headers.get('X-Source-Service', '').strip()
    key = request.headers.get('X-Service-Key', '').strip()
    if not source and not key:
        return None
    if not source or not key:
        return False
    entry = KNOWN_SERVICES.get(source)
    if not entry:
        return False
    cfg_var, granted_role = entry
    expected = current_app.config.get(cfg_var, '')
    # An UNSET key admits nobody. Checked before the compare, so a caller
    # sending an empty key cannot match a service whose key was never
    # configured — plan carried `sim.pdhc` with an unset key for months and
    # the entry admitted no one, which was correct and silent.
    if not expected:
        return False
    # Constant-time (#912). The previous `key != expected` leaked the key by
    # timing, and sso's own /api/auth/me/service says why in a comment:
    # "this endpoint gates every service's token validation". So does this
    # one. Encoded so a non-ASCII header refuses rather than raising.
    try:
        if not hmac.compare_digest(key.encode(), expected.encode()):
            return False
    except (UnicodeError, AttributeError):
        return False
    g.source_service = source
    g.source_role = granted_role
    return granted_role


# ---------------------------------------------------------------------------
# Ticket #49: NO blob caching. Every protected request re-validates the
# stored bearer with sso.pdhc /api/auth/me/service. This makes the per-user
# session flush (SSO ticket #44) take effect immediately — a revoked token
# gets a 401 on the very next call here. `session['sso_user']` is retained
# only as a display-only cache (rendered in base.html); it is NEVER trusted
# for authorization decisions and is refreshed from each fresh validation.
# ---------------------------------------------------------------------------

def _sso_change_password_url():
    base = current_app.config['SSO_BASE_URL'].rstrip('/')
    return f'{base}/change-password'


def _refresh_blob_or_clear():
    """Re-validate the stored bearer; refresh session cache; return blob or None.

    On 401/invalid, drops the session entirely. Callers get None and MUST
    route the user to re-login.
    """
    from app.services.sso_service import validate_token
    token = session.get('sso_token')
    if not token:
        return None
    blob = validate_token(token)
    if blob is None:
        # Stale token (expired, revoked, or flushed by SU) — wipe session.
        session.pop('sso_token', None)
        session.pop('sso_user', None)
        return None
    # Refresh the display-only cache with the fresh blob.
    session['sso_user'] = blob
    return blob


# ---------------------------------------------------------------------------
# SSO-aware role decorator
# ---------------------------------------------------------------------------

def _blob_role_level(blob):
    """The role an SSO access blob grants, on the ROLE_LEVELS scale."""
    if blob.get('is_su_admin'):
        return ROLE_LEVELS['admin']
    if blob.get('user_type') == 'professional' and 'planning' in _phases(blob):
        return ROLE_LEVELS['read_write']
    return ROLE_LEVELS['read_only']  # any authenticated user


def requires_role(min_role):
    """Decorator enforcing minimum role level.

    When AUTH_DISABLED is True (local dev), all requests pass through.
    When AUTH_DISABLED is False (production), re-validates the stored bearer
    with SSO on every request (no blob caching — Rule 11).

    Role mapping (plan.pdhc → SSO access blob):
      read_only  → any authenticated session
      read_write → professional with "planning" in effective_phases, or SU admin
      admin      → is_su_admin

    A SERVICE KEY grants the role named for it in `KNOWN_SERVICES`, and that
    role is compared against `min_role` exactly as the blob's is (#912).
    Before, a key returned before the comparison and this mapping described
    only the SSO branch — the #804 shape, in an authorisation decorator.
    """
    role_levels = ROLE_LEVELS

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if current_app.config.get('AUTH_DISABLED'):
                return fn(*args, **kwargs)

            required = role_levels.get(min_role, 0)

            sk = _service_key_outcome()
            if sk is False:
                return jsonify({'error': 'Invalid service credentials'}), 403
            if sk is not None:
                # #912: a key grants a ROLE and the role is compared, on the
                # same scale the SSO branch uses below. The old code returned
                # here unconditionally, which made `min_role` decorative on
                # this path.
                granted = role_levels.get(sk, 0)
                if granted < required:
                    return jsonify({
                        'error': 'Insufficient permissions',
                        'granted_role': sk,
                        'required_role': min_role,
                    }), 403
                return fn(*args, **kwargs)

            blob = _refresh_blob_or_clear()
            if not blob:
                return jsonify({'error': 'Authentication required'}), 401

            # Ticket #43: block actions while SSO requires a password change.
            if blob.get('must_change_password'):
                return jsonify({
                    'error': 'Password change required',
                    'change_password_url': _sso_change_password_url(),
                }), 403

            if _blob_role_level(blob) < required:
                return jsonify({'error': 'Insufficient permissions'}), 403

            return fn(*args, **kwargs)
        return wrapper
    return decorator


def sso_login_required(fn):
    """Decorator for web routes: re-validates SSO per request; redirects
    to SSO login if stored bearer is missing or stale, or to SSO
    /change-password if SSO flagged a forced password change.

    When AUTH_DISABLED is True, does nothing (Flask-Login auto-login handles it).
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if current_app.config.get('AUTH_DISABLED'):
            return fn(*args, **kwargs)

        blob = _refresh_blob_or_clear()
        if not blob:
            from app.services.sso_service import get_sso_login_url
            state = secrets.token_urlsafe(32)
            session['sso_state'] = state
            return redirect(get_sso_login_url(state))

        # Ticket #43: forced password reset — send user to SSO's change-password
        # page. Once they change it, SSO clears the flag and future blobs will
        # pass this check.
        if blob.get('must_change_password'):
            return redirect(_sso_change_password_url())

        return fn(*args, **kwargs)
    return wrapper


def sso_write_required(fn):
    """`sso_login_required` plus the `read_write` role, for web pages that
    edit data. Same rule as `requires_role('read_write')` on the API."""
    @functools.wraps(fn)
    def check(*args, **kwargs):
        if not current_app.config.get('AUTH_DISABLED'):
            # sso_login_required has just refreshed this from SSO.
            blob = session.get('sso_user') or {}
            if _blob_role_level(blob) < ROLE_LEVELS['read_write']:
                abort(403, description='Your account can read but not change '
                                       'data here (planning role required).')
        return fn(*args, **kwargs)
    return sso_login_required(check)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@auth_bp.route('/login', methods=['GET'])
def login():
    """H1 — redirect to SSO for authentication.

    When AUTH_DISABLED is True, returns a message (local dev uses auto-login).
    """
    if current_app.config.get('AUTH_DISABLED'):
        return jsonify({'message': 'Auth disabled — auto-login active'}), 200

    from app.services.sso_service import get_sso_login_url
    state = secrets.token_urlsafe(32)
    session['sso_state'] = state
    return redirect(get_sso_login_url(state))


@auth_bp.route('/callback', methods=['GET'])
def callback():
    """H3→H4 — receive JWT from SSO redirect, validate, store access blob."""
    if current_app.config.get('AUTH_DISABLED'):
        return jsonify({'error': 'Auth disabled'}), 400

    # Check for SSO error response
    error = request.args.get('error')
    if error:
        desc = request.args.get('error_description', 'Authentication failed')
        return jsonify({'error': error, 'message': desc}), 401

    # CSRF state validation
    state = request.args.get('state', '')
    expected_state = session.pop('sso_state', None)
    if not state or state != expected_state:
        return jsonify({'error': 'CSRF state mismatch'}), 403

    token = request.args.get('token', '')
    if not token:
        return jsonify({'error': 'No token received'}), 400

    # H4 — validate token with SSO
    from app.services.sso_service import validate_token
    blob = validate_token(token)
    if blob is None:
        return jsonify({'error': 'Token validation failed'}), 401

    # Ticket #49: keep only the bearer in session for later re-validation.
    # session['sso_user'] is a display-only cache refreshed on every
    # validated request — the decorators do not trust it for auth.
    session['sso_token'] = token
    session['sso_user'] = blob
    session.permanent = True

    # Ticket #43: if SSO flagged this user for forced password change, go
    # straight to the SSO change-password page rather than the dashboard.
    if blob.get('must_change_password'):
        return redirect(_sso_change_password_url())

    # Redirect to dashboard
    return redirect(url_for('main.dashboard'))


@auth_bp.route('/logout', methods=['GET', 'POST'])
def logout():
    """Clear SSO session."""
    session.pop('sso_user', None)
    session.pop('sso_token', None)
    session.pop('sso_state', None)

    if current_app.config.get('AUTH_DISABLED'):
        return jsonify({'message': 'Logged out'}), 200

    return redirect(url_for('main.dashboard'))


@auth_bp.route('/me', methods=['GET'])
def me():
    """Return current user's access blob, freshly re-validated with SSO.

    Ticket #49: re-validates per request so the client learns about session
    flushes (SSO #44) and forced password resets (SSO #43) as soon as they
    happen — no stale session copy.
    """
    if current_app.config.get('AUTH_DISABLED'):
        from app.models.user_models import User
        user = User.query.filter_by(role='admin').first()
        if user:
            return jsonify(user.to_dict()), 200
        return jsonify({'error': 'No user'}), 404

    blob = _refresh_blob_or_clear()
    if not blob:
        return jsonify({'error': 'Not authenticated'}), 401
    return jsonify(blob), 200
