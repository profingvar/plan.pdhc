import os
from datetime import timedelta
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()


def _limiter_key():
    """Per-source rate-limit bucket.

    For requests carrying valid-shape service-key headers we use the
    source-service name as the bucket key (so each trusted sibling has
    its own bucket and cdr.pdhc + sim.pdhc + dashboard.pdhc don't compete
    against each other through the shared Docker bridge IP). For SSO /
    anonymous requests we fall back to the remote address.
    """
    # #931: only a VERIFIED key earns a per-service bucket; a forged name
    # used to buy a fresh bucket per name it guessed.
    from flask import g
    from app.api.auth import _service_key_outcome
    if isinstance(_service_key_outcome(), str):
        return f"service:{g.source_service}"
    return get_remote_address()


def _service_caller():
    """Return True when the caller IS a trusted sibling service — its key
    verified, not merely present.

    #931: this used to check only that the headers NAMED a known service
    and carried some key, so `X-Source-Service: sim.pdhc` plus any string
    lifted the rate limit for anyone. Harmless-looking while the dict held
    one unset entry; #931 adds eight read consumers, which would have made
    the hole eight names wide. The compare is constant-time and cheap."""
    from app.api.auth import _service_key_outcome
    return isinstance(_service_key_outcome(), str)


limiter = Limiter(key_func=_limiter_key, default_limits=['200/minute'])


def create_app(testing=False):
    load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

    app = Flask(__name__)
    app.config.from_object('app.config.Config')

    if testing:
        app.config['TESTING'] = True
        app.config['SQLALCHEMY_DATABASE_URI'] = app.config.get(
            'TEST_DATABASE_URL', app.config['SQLALCHEMY_DATABASE_URI']
        )

    app.config.setdefault('RATELIMIT_DEFAULT', '200/minute')

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    limiter.init_app(app)

    # Trusted sibling services (X-Source-Service + X-Service-Key) bypass
    # the rate limiter globally — the canonicaliser warmup hits lookup +
    # concepts in burst and would otherwise trip the default. Validity of
    # the key is still enforced by requires_role's service-key path; this
    # only decides whether to BYPASS the limiter, not whether the caller
    # is trusted.
    @limiter.request_filter
    def _service_caller_bypass():
        return _service_caller()
    CORS(app, resources={r"/api/*": {"origins": "*"}})

    # #931: record API reads that still arrive with no credential.
    from app.api.read_shadow import init_read_shadow
    init_read_shadow(app)

    # Session config for SSO token storage
    app.permanent_session_lifetime = timedelta(hours=24)

    # When auth is disabled (local dev), Flask-Login treats every request
    # as authenticated so @login_required passes through.
    if app.config.get('AUTH_DISABLED'):
        from app.models.user_models import User

        @app.before_request
        def _auto_login():
            from flask_login import login_user, current_user
            if not current_user.is_authenticated:
                try:
                    user = User.query.filter_by(role='admin').first()
                    if user:
                        login_user(user)
                except Exception:  # noqa: S110 -- no users table yet; stay anonymous
                    pass

    # Import models so they are registered with SQLAlchemy
    from app.models import user_models, concept_models, fhir_models, activity_models, forms_models  # noqa: F401

    @login_manager.user_loader
    def load_user(user_id):
        return user_models.User.query.get(int(user_id))

    # Register API blueprints
    from app.api.auth import auth_bp
    app.register_blueprint(auth_bp, url_prefix='/api/v1/auth')

    from app.api.lookup_tables import lookup_bp
    app.register_blueprint(lookup_bp, url_prefix='/api/v1/lookup')

    from app.api.concepts import concepts_bp
    app.register_blueprint(concepts_bp, url_prefix='/api/v1')

    from app.api.fhir_plandefinitions import fhir_plandef_bp
    app.register_blueprint(fhir_plandef_bp, url_prefix='/api/v1')

    from app.api.plandefinitions import plandefinitions_bp
    app.register_blueprint(plandefinitions_bp, url_prefix='/api/v1')

    from app.api.capability import capability_bp
    app.register_blueprint(capability_bp, url_prefix='/api/v1')

    # Terminology surface — $validate-code + termbank proxies (platform-plan §0.2)
    from app.api.terminology import bp as terminology_bp
    app.register_blueprint(terminology_bp, url_prefix='/api/v1')

    # FHIR R5 ValueSet resource + $expand (§6.1 — conformant terminology profile).
    # Additive: does NOT replace the /api/v1/lookup/valuesets CRUD JSON.
    from app.api.fhir_valueset import fhir_valueset_bp
    app.register_blueprint(fhir_valueset_bp, url_prefix='/api/v1')

    # FHIR R5 ConceptMap + $translate (§6.4 — local↔canonical mapping).
    from app.api.fhir_conceptmap import fhir_conceptmap_bp
    app.register_blueprint(fhir_conceptmap_bp, url_prefix='/api/v1')

    # FHIR R5 CodeSystem + $lookup (§6.3 — local concepts published as
    # CodeSystem plan-pdhc-local; external systems delegate to termbank).
    from app.api.fhir_codesystem import fhir_codesystem_bp
    app.register_blueprint(fhir_codesystem_bp, url_prefix='/api/v1')

    # Opt-in guided-authoring assistant (epic #516). Gated by
    # AUTHORING_ASSISTANT_ENABLED (default off); when off the endpoints report
    # disabled and existing concept/plandef saving is unaffected.
    from app.api.authoring import authoring_bp
    app.register_blueprint(authoring_bp, url_prefix='/api/v1')

    # #786: the #530 Transfer API is RETIRED. It was a thin proxy over cdr_6's
    # engine, and `sim cdr-transfer` already does the job from the service that
    # legitimately owns the credential. See tests/test_transfer_retired.py.

    # Termbank HTTP client — one instance per app, with TTL cache
    from app.services.termbank_client import TermbankClient
    app.termbank_client = TermbankClient()
    if not app.termbank_client.configured:
        # #955: say it once, at startup, by name -- not as a widget that
        # quietly finds nothing.
        app.logger.error("TERMBANK_BASE_URL is not configured: termbank "
                         "lookups and the New Concept search are disabled")

    # Register web UI blueprints
    from app.routes.main import main_bp
    app.register_blueprint(main_bp)

    from app.routes.lookup_tables import lookup_web_bp
    app.register_blueprint(lookup_web_bp)

    from app.routes.concepts import concepts_web_bp
    app.register_blueprint(concepts_web_bp)

    from app.routes.values import values_web_bp
    app.register_blueprint(values_web_bp)

    from app.routes.valuesets import valuesets_web_bp
    app.register_blueprint(valuesets_web_bp)

    from app.routes.plandefinitions import plandef_web_bp
    app.register_blueprint(plandef_web_bp)

    from app.api.forms import forms_bp
    app.register_blueprint(forms_bp, url_prefix='/api/v1')

    from app.routes.forms import forms_web_bp
    app.register_blueprint(forms_web_bp)

    from app.api.form_definitions import form_defs_bp
    app.register_blueprint(form_defs_bp, url_prefix='/api/v1')

    from app.api.dispatch import dispatch_bp
    app.register_blueprint(dispatch_bp, url_prefix='/api/v1')

    from app.routes.form_definitions import forms_defs_web_bp
    app.register_blueprint(forms_defs_web_bp)

    # Health endpoint (required by SSO service registry).
    # Shape per CLAUDE.md §10 — matches cgm.pdhc pattern.
    @app.route('/api/health')
    @limiter.exempt
    def health():
        from flask import jsonify
        from sqlalchemy import text
        db_ok = False
        try:
            db.session.execute(text('SELECT 1'))
            db_ok = True
        except Exception:  # noqa: S110 -- reported as degraded below
            pass
        status = 'ok' if db_ok else 'degraded'
        code = 200 if db_ok else 503
        resp = jsonify({
            'status': status,
            'database': 'connected' if db_ok else 'unavailable',
            'service': 'plan.pdhc',
            'version': os.environ.get('APP_VERSION', 'dev'),
        })
        # Ticket #70 / CLAUDE.md §10: let www.pdhc.se/services.html read the
        # JSON body cross-origin so it can drive real status/DB dots. Specific
        # origin + Vary: Origin (not "*") keeps future Allow-Credentials
        # spec-compliant. Use .add() for Vary to preserve the existing
        # "Vary: Cookie" emitted by the session middleware.
        # NOTE: Flask-CORS is also active on /api/* with origins="*", so it
        # may override this header via its after_request hook. Acceptance test
        # below will flag that; if it does, we narrow Flask-CORS for this path.
        resp.headers['Access-Control-Allow-Origin'] = 'https://www.pdhc.se'
        resp.headers['Access-Control-Allow-Methods'] = 'GET'
        resp.headers.add('Vary', 'Origin')
        resp.headers['Cache-Control'] = 'no-store'
        return resp, code

    # #875: a duplicate canonical identifier is a DATA fault, and it must
    # not be answerable. Registered here rather than as a try/except at each
    # resolver call site, for two reasons: there are three call sites today
    # across valueset/codesystem/conceptmap, and the defect #875 records is
    # precisely that the resolver existed in TWO copies and a fix applied to
    # one would have left the other silent. A handler cannot be forgotten at
    # a call site that does not exist yet.
    #
    # 409 Conflict, not 500: the server is working correctly and is refusing
    # because its terminology data contradicts itself. The body names both
    # libraries, because the previous behaviour picked one by row order and
    # said nothing.
    # Imported locally, matching every blueprint import above: `fhir_valueset`
    # reaches the models, which import `db` from this package, so a
    # module-level import here would be circular.
    from app.api.fhir_valueset import AmbiguousCanonicalLib
    from app.api.fhir_helpers import operation_outcome

    @app.errorhandler(AmbiguousCanonicalLib)
    def _ambiguous_canonical_lib(exc):
        return operation_outcome('error', 'conflict', str(exc), 409)

    # Bootstrap superuser on first run
    with app.app_context():
        _bootstrap_superuser(app)

    _register_cli(app)

    return app


def _register_cli(app):
    """Register flask-cli commands. Currently: import-concepts (#134)."""
    import io as _io
    import os as _os
    import json as _json
    import click

    @app.cli.command('plandef-set-range')
    @click.argument('plandef_guid')
    @click.argument('concept_guid')
    @click.option('--min', 'lo', type=float, required=True)
    @click.option('--max', 'hi', type=float, required=True)
    @click.option('--reviewer', required=True, help='The clinician who decided the limit.')
    @click.option('--apply', 'do_apply', is_flag=True, help='Write. Omit for a dry run.')
    def plandef_set_range_cmd(plandef_guid, concept_guid, lo, hi, reviewer, do_apply):
        """Change one transaction's reference range, with review recorded (#987)."""
        from app.services.plandef_range import set_range, RangeChangeRefused
        try:
            r = set_range(plandef_guid, concept_guid, lo, hi, reviewer=reviewer, apply=do_apply)
        except RangeChangeRefused as e:
            click.echo(f'REFUSED: {e}', err=True)
            raise SystemExit(1)
        click.echo(_json.dumps(r, default=str))
        if not do_apply:
            click.echo('dry run -- nothing written. Re-run with --apply.')

    @app.cli.command('seed-clinical-note')
    def seed_clinical_note_cmd():
        """Create or repair the canonical Clinical Note concept (T-0011). Idempotent."""
        from app.services.clinical_note import ensure_concept
        concept = ensure_concept()
        db.session.commit()
        click.echo(f'{concept.concept_name} {concept.guid}')

    @app.cli.command('seed-note-extract-concepts')
    def seed_note_extract_concepts_cmd():
        """Create or repair the six derived Clinical Note concepts (T-0023). Idempotent."""
        from app.services.note_extract import ensure_concepts
        concepts = ensure_concepts()
        db.session.commit()
        for concept in concepts:
            click.echo(f'{concept.concept_name} {concept.guid}')

    @app.cli.command('export-concepts')
    @click.argument('path', type=click.Path(dir_okay=False))
    @click.option('--category', default=None, help="Only concepts in this category (name or guid; ';' = any of).")
    def export_concepts_cmd(path, category):
        """Write the concept catalogue as .xlsx in the import format (#951 D)."""
        from app.api.concepts import filtered_concepts
        from app.services.concept_export import build_xlsx
        concepts = filtered_concepts({'category': category} if category else {}).all()
        with open(path, 'wb') as fh:
            fh.write(build_xlsx(concepts).read())
        click.echo(f'{len(concepts)} concept(s) -> {path}')

    @app.cli.command('import-concepts')
    @click.argument('path', type=click.Path(exists=True, dir_okay=False))
    @click.option('--operator', default=None,
                  help='Identity to record in the audit log.')
    @click.option('--dry-run', is_flag=True,
                  help='Validate only; do not commit changes.')
    @click.option('--json-out', 'json_out', is_flag=True,
                  help='Emit the report as JSON instead of a human summary.')
    @click.option('--category', default=None,
                  help="Category name(s), ';'-separated, applied to every row "
                       "without its own `category` cell (#951).")
    def import_concepts_cmd(path, operator, dry_run, json_out, category):
        """Bulk-import concepts from a .xlsx or .csv file (ticket #134)."""
        from app.services.concept_importer import (
            parse_xlsx, parse_csv, validate_and_import,
            compute_sha256, ImportError_,
        )

        with open(path, 'rb') as fh:
            raw = fh.read()
        sha = compute_sha256(raw)
        ext = _os.path.splitext(path)[1].lower()
        try:
            if ext == '.xlsx':
                rows = parse_xlsx(_io.BytesIO(raw))
            elif ext == '.csv':
                rows = parse_csv(_io.BytesIO(raw))
            else:
                click.echo(f'unsupported extension {ext!r}; use .xlsx or .csv',
                           err=True)
                raise SystemExit(2)
        except ImportError_ as e:
            click.echo(f'parse error: {e}', err=True)
            raise SystemExit(2)

        op = operator or f'cli:{_os.environ.get("USER", "unknown")}'
        report = validate_and_import(
            rows, operator=op, filename=_os.path.basename(path),
            sha256=sha, dry_run=dry_run, category=category, entry_point='cli',
        )

        if json_out:
            click.echo(_json.dumps(report, indent=2))
        else:
            s = report['summary']
            click.echo(
                f'rows: {s["n_in"]}  accepted: {s["n_accepted"]} '
                f'(created {s["n_created"]} / updated {s["n_updated"]})  '
                f'rejected: {s["n_rejected"]}'
                + ('  (dry-run)' if s['dry_run'] else '')
            )
            for rej in report['rejected']:
                click.echo(
                    f'  row {rej["row"]}: {rej.get("concept_name") or "?"} '
                    f'— {rej["reason"]}'
                )

        raise SystemExit(0 if not report['rejected'] else 1)


def _bootstrap_superuser(app):
    """Create the bootstrap superuser if no users exist (Rule 23)."""
    from app.models.user_models import User

    try:
        if User.query.count() == 0:
            su_username = os.environ.get('BOOTSTRAP_SU_USERNAME', 'admin')
            su_password = os.environ.get('BOOTSTRAP_SU_PASSWORD')
            if su_password:
                su = User(
                    username=su_username,
                    role='admin',
                    is_active=True,
                )
                su.set_password(su_password)
                db.session.add(su)
                db.session.commit()
                app.logger.info(f'Bootstrap superuser "{su_username}" created.')
            else:
                app.logger.warning(
                    'No BOOTSTRAP_SU_PASSWORD set — skipping superuser creation.'
                )
    except Exception:  # noqa: S110 -- table may not exist before the first migration
        # Table may not exist yet (before first migration)
        pass
