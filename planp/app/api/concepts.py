import io
import os
import uuid as uuid_mod
from datetime import datetime, timezone
from flask import Blueprint, request, jsonify, g
from sqlalchemy import or_
from app import db  # limiter exemption handled globally via request_filter in app/__init__.py
from app.api.auth import requires_role
from app.models.concept_models import (
    Concept, CanonicalLib, ValueSet, ValueSetValue, ValueCatalog,
)
from app.services.name_uniqueness import make_unique_concept_name
from app.services.concept_importer import (
    parse_xlsx, parse_csv, validate_and_import, compute_sha256, ImportError_,
)
from app.services.save_guard import guard_concept, SaveBlocked  # #521 GA-5
from app.services.canonical_libs import resolve_or_local
from app.services import concept_categories as cat_svc
from app.models.concept_models import ConceptCategoryLink, ConceptImport
from app.services.html_sanitizer import clean_html

concepts_bp = Blueprint('concepts', __name__)
# Rate limiting via global RATELIMIT_DEFAULT in app/__init__.py.
# Service-key callers (sim.pdhc / cdr.pdhc canonicaliser) — loader.pdhc retired 2026-10-05
# are exempted via the global request_filter registered there — the
# burst-warmup of the canonicaliser cache used to push parallel writers
# past the limit and trigger 6/400 4xx during the first seed
# (post_seed_followups Block A).


def _is_valid_uuid(val):
    try:
        uuid_mod.UUID(str(val))
        return True
    except (ValueError, AttributeError):
        return False


def _sanitize(val):
    if val is None:
        return None
    return clean_html(str(val).strip())


# ---------------------------------------------------------------------------
# Concept CRUD
# ---------------------------------------------------------------------------

def filtered_concepts(args):
    """The concept query for `list_concepts` AND the export (#951 D.2).

    One function so the export can be narrowed by exactly what the list can.
    Raises `UnknownCategory` for a category the filter names but plan lacks:
    an empty list would read as "no concepts in that category".
    """
    query = Concept.query

    # Text search
    search = (args.get('search') or '').strip()
    if search:
        like = f'%{search}%'
        query = query.filter(or_(
            Concept.concept_name.ilike(like),
            Concept.concept_display_text.ilike(like),
            Concept.concept_explain.ilike(like),
        ))

    # Filters
    for filt, field in [
        ('concept_type', Concept.concept_type),
        ('response_type', Concept.response_type),
        ('canonical_lib', Concept.canonical_lib),
    ]:
        val = args.get(filt)
        if val:
            query = query.filter(field == val)

    # #951 A.5: category, by NAME or guid, through the one resolver. Several
    # (';'-separated) means ANY of them.
    cat = args.get('category')
    if cat:
        cats = cat_svc.resolve_all(cat)
        query = query.filter(Concept.guid.in_(
            db.session.query(ConceptCategoryLink.concept_guid)
            .filter(ConceptCategoryLink.category_guid.in_([c.guid for c in cats]))))

    if args.get('has_values') == 'true':
        query = query.filter(Concept.no_of_values_connected > 0)

    # Deterministic sort
    return query.order_by(Concept.concept_name, Concept.guid)


@concepts_bp.route('/concepts', methods=['GET'])
@requires_role('read_only')  # #1011 group 2: every consumer sends a key or a session
def list_concepts():
    try:
        query = filtered_concepts(request.args)
    except cat_svc.UnknownCategory as e:
        return jsonify({'error': str(e)}), 400

    # Pagination. `per_page` is the canonical param (server-capped at 200);
    # accept `limit` as an alias so consumers using the common `limit`
    # convention aren't silently defaulted to the first 50 rows.
    page = max(1, request.args.get('page', 1, type=int))
    _pp = request.args.get('per_page', type=int)
    if _pp is None:
        _pp = request.args.get('limit', 50, type=int)
    per_page = max(1, min(200, _pp))
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return jsonify({
        'items': [c.to_dict() for c in pagination.items],
        'total': pagination.total,
        'page': pagination.page,
        'per_page': pagination.per_page,
    }), 200


@concepts_bp.route('/concepts', methods=['POST'])
@requires_role('read_write')
def create_concept():
    data = request.get_json(silent=True) or {}
    name = _sanitize(data.get('concept_name'))
    # #786 item 2: an omitted canonical_lib means the term is LOCAL, so it is
    # no longer an error. `concept_name` is still required -- a concept with no
    # name is not a concept, whereas a concept with no published vocabulary is
    # simply a local one.
    #
    # Note resolve_or_local also accepts a library NAME, so a caller may send
    # "snomed" instead of its guid. An unrecognised non-empty value is handed
    # back unchanged and still fails the checks below: silently rewriting a
    # misspelled "snomd" to local would turn a typo into a wrong terminology
    # binding, which is worse than a 404.
    if not name:
        return jsonify({'error': 'concept_name is required'}), 400
    canon_lib = resolve_or_local(data.get('canonical_lib'), author=name)
    if not _is_valid_uuid(canon_lib):
        return jsonify({'error': 'Invalid canonical_lib UUID'}), 400
    if not CanonicalLib.query.filter_by(guid=canon_lib).first():
        return jsonify({'error': 'Canonical library not found'}), 404

    # Validate optional UUID refs
    for fk_field in ('concept_type', 'response_type', 'unit', 'valueset'):
        val = data.get(fk_field)
        if val and not _is_valid_uuid(val):
            return jsonify({'error': f'Invalid UUID for {fk_field}'}), 400

    # #951 A.6: categories by name or guid; unknown -> 400, never created.
    try:
        new_cats = cat_svc.resolve_all(data.get('categories') or [])
    except cat_svc.UnknownCategory as e:
        return jsonify({'error': str(e)}), 400

    name = make_unique_concept_name(name)

    try:  # #521 GA-5 — fail-closed validation (errors block; admin override audited)
        guard_concept({
            'response_type': data.get('response_type'),
            'unit': data.get('unit'),
            'valueset': data.get('valueset'),
            'canonical_lib': canon_lib,
            'canonical_refnumber': data.get('canonical_refnumber'),
            'range_low': data.get('range_low'),
            'range_high': data.get('range_high'),
        })
    except SaveBlocked as e:
        return jsonify(e.as_dict()), 422

    concept = Concept(
        concept_name=name,
        canonical_lib=canon_lib,
        canonical_refnumber=_sanitize(data.get('canonical_refnumber')),
        concept_display_text=_sanitize(data.get('concept_display_text')),
        concept_explain=_sanitize(data.get('concept_explain')),
        concept_type=data.get('concept_type'),
        response_type=data.get('response_type'),
        unit=data.get('unit'),
        range_low=data.get('range_low'),
        range_high=data.get('range_high'),
        anchor_low_text=_sanitize(data.get('anchor_low_text')),
        anchor_high_text=_sanitize(data.get('anchor_high_text')),
        valueset=data.get('valueset'),
        author=_sanitize(data.get('author')),
    )
    db.session.add(concept)
    db.session.flush()
    cat_svc.add(concept.guid, new_cats)
    db.session.commit()
    db.session.refresh(concept)
    return jsonify(concept.to_dict()), 201


@concepts_bp.route('/concepts/<guid>', methods=['GET'])
@requires_role('read_only')  # #1011 group 2: every consumer sends a key or a session
def read_concept(guid):
    if not _is_valid_uuid(guid):
        return jsonify({'error': 'Invalid GUID'}), 400
    concept = Concept.query.filter_by(guid=guid).first()
    if not concept:
        return jsonify({'error': 'Not found'}), 404

    result = concept.to_dict()

    # #935: the concept_type NAME, inline. `to_dict()` emits `concept_type` as
    # a GUID plus a `concept_type_url` pointing at
    # /api/v1/lookup/concept-types — and #925 GATED that lookup, so a consumer
    # without a credential resolves nothing. sim.pdhc has no plan credential at
    # all, and its `get_lookup_name` returns None on any non-200, so the
    # failure would be SILENT.
    #
    # This is the same answer `valueset_values` below already gives, for the
    # same reason its comment gives: serve what the consumer needs rather than
    # make it call again. #917 part 2 needs this to decide whether a simulated
    # term emits a Condition, a MedicationStatement or a Procedure instead of
    # an Observation.
    #
    # The LIST route deliberately does NOT carry it: no working consumer needs
    # it there, and resolving a name per row on a 200-row page is a cost nobody
    # asked for. `concept_type_rel` is already declared on the model, so this
    # adds no query of its own.
    if concept.concept_type:
        rel = concept.concept_type_rel
        result['concept_type_name'] = rel.concept_type_name if rel else None

    # Include valueset values if bound
    if concept.valueset:
        links = ValueSetValue.query.filter_by(
            valueset_guid=concept.valueset
        ).order_by(ValueSetValue.sort_order).all()
        values = []
        for link in links:
            val = ValueCatalog.query.filter_by(guid=link.value_guid).first()
            if val:
                d = val.to_dict()
                d['sort_order'] = link.sort_order
                values.append(d)
        result['valueset_values'] = values

    return jsonify(result), 200


@concepts_bp.route('/concepts/<guid>', methods=['PUT'])
@requires_role('read_write')
def update_concept(guid):
    if not _is_valid_uuid(guid):
        return jsonify({'error': 'Invalid GUID'}), 400
    concept = Concept.query.filter_by(guid=guid).first()
    if not concept:
        return jsonify({'error': 'Not found'}), 404

    data = request.get_json(silent=True) or {}

    # Validate UUID refs
    for fk_field in ('canonical_lib', 'concept_type', 'response_type', 'unit', 'valueset'):
        val = data.get(fk_field)
        if val and not _is_valid_uuid(val):
            return jsonify({'error': f'Invalid UUID for {fk_field}'}), 400

    # #521 GA-5 — validate the EFFECTIVE post-update state before mutating.
    def _eff(field):
        return data[field] if field in data else getattr(concept, field)
    try:
        guard_concept({f: _eff(f) for f in (
            'response_type', 'unit', 'valueset', 'canonical_lib',
            'canonical_refnumber', 'range_low', 'range_high')})
    except SaveBlocked as e:
        return jsonify(e.as_dict()), 422

    string_fields = ('concept_name', 'concept_display_text', 'concept_explain',
                     'canonical_refnumber', 'anchor_low_text', 'anchor_high_text', 'author')
    for f in string_fields:
        if f in data:
            setattr(concept, f, _sanitize(data[f]))

    direct_fields = ('canonical_lib', 'concept_type', 'response_type', 'unit',
                     'valueset', 'range_low', 'range_high')
    for f in direct_fields:
        if f in data:
            setattr(concept, f, data[f])

    if 'categories' in data:
        # A hand edit REPLACES the set (unlike an import, which only adds).
        try:
            cat_svc.replace(concept.guid, cat_svc.resolve_all(data.get('categories') or []))
        except cat_svc.UnknownCategory as e:
            db.session.rollback()
            return jsonify({'error': str(e)}), 400

    concept.vers_number = (concept.vers_number or 1) + 1
    concept.date_valid = datetime.now(timezone.utc)
    db.session.commit()
    db.session.refresh(concept)
    return jsonify(concept.to_dict()), 200


@concepts_bp.route('/concepts/import', methods=['POST'])
@requires_role('admin')
def import_concepts():
    """Bulk-import concepts from an uploaded .xlsx or .csv.

    Ticket #134. Idempotent on concept_name (upsert). FK fields
    (canonical_lib, concept_type, response_type, unit) resolve by
    human name or GUID. canonical_lib + canonical_refnumber are
    identity fields: changing them on an existing row is a conflict
    rather than a silent overwrite.

    Form fields:
      file:    The .xlsx/.csv (multipart upload)
      dry_run: 'true' to validate-only without committing

    Returns JSON report: {accepted, rejected, summary, operator,
    filename, sha256}.
    """
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'file field required'}), 400

    raw = f.read()
    if not raw:
        return jsonify({'error': 'uploaded file is empty'}), 400
    sha = compute_sha256(raw)
    filename = f.filename or 'unnamed'

    ext = os.path.splitext(filename)[1].lower()
    try:
        if ext == '.xlsx':
            rows = parse_xlsx(io.BytesIO(raw))
        elif ext == '.csv':
            rows = parse_csv(io.BytesIO(raw))
        else:
            return jsonify({
                'error': f'unsupported file extension {ext!r}; use .xlsx or .csv'
            }), 400
    except ImportError_ as e:
        return jsonify({'error': str(e), 'filename': filename, 'sha256': sha}), 400

    dry_run = (request.form.get('dry_run', '').strip().lower() == 'true')
    operator = _operator_identity()

    report = validate_and_import(
        rows, operator=operator, filename=filename, sha256=sha, dry_run=dry_run,
        category=(request.form.get('category') or '').strip() or None, entry_point='api',
    )
    status = 200 if not report['rejected'] else 207  # 207 Multi-Status when partial
    return jsonify(report), status


def _operator_identity():
    """Best-effort identity of the current operator for audit logging."""
    blob = getattr(g, 'sso_user', None)
    if blob:
        return blob.get('email') or blob.get('user_guid') or 'sso:unknown'
    return f'service:{request.headers.get("X-Source-Service", "unknown")}'


@concepts_bp.route('/concepts/<guid>', methods=['DELETE'])
@requires_role('read_write')
def delete_concept(guid):
    if not _is_valid_uuid(guid):
        return jsonify({'error': 'Invalid GUID'}), 400
    concept = Concept.query.filter_by(guid=guid).first()
    if not concept:
        return jsonify({'error': 'Not found'}), 404
    db.session.delete(concept)
    db.session.commit()
    return jsonify({'message': 'Deleted'}), 200


# ---------------------------------------------------------------------------
# Concept ↔ Values (through ValueSet)
# ---------------------------------------------------------------------------

@concepts_bp.route('/concepts/<concept_guid>/values', methods=['GET'])
@requires_role('read_only')  # #1011 group 2: every consumer sends a key or a session
def list_concept_values(concept_guid):
    if not _is_valid_uuid(concept_guid):
        return jsonify({'error': 'Invalid GUID'}), 400
    concept = Concept.query.filter_by(guid=concept_guid).first()
    if not concept:
        return jsonify({'error': 'Concept not found'}), 404
    if not concept.valueset:
        return jsonify([]), 200

    links = ValueSetValue.query.filter_by(
        valueset_guid=concept.valueset
    ).order_by(ValueSetValue.sort_order).all()
    result = []
    for link in links:
        val = ValueCatalog.query.filter_by(guid=link.value_guid).first()
        if val:
            d = val.to_dict()
            d['sort_order'] = link.sort_order
            result.append(d)
    return jsonify(result), 200


@concepts_bp.route('/concepts/<concept_guid>/values', methods=['POST'])
@requires_role('read_write')
def add_concept_value(concept_guid):
    if not _is_valid_uuid(concept_guid):
        return jsonify({'error': 'Invalid GUID'}), 400
    concept = Concept.query.filter_by(guid=concept_guid).first()
    if not concept:
        return jsonify({'error': 'Concept not found'}), 404
    if not concept.valueset:
        return jsonify({'error': 'Concept does not have a valueset'}), 400

    data = request.get_json(silent=True) or {}
    value_guid = data.get('value_guid')
    if not value_guid or not _is_valid_uuid(value_guid):
        return jsonify({'error': 'Valid value_guid is required'}), 400
    if not ValueCatalog.query.filter_by(guid=value_guid).first():
        return jsonify({'error': 'Value not found'}), 404

    existing = ValueSetValue.query.filter_by(
        valueset_guid=concept.valueset, value_guid=value_guid
    ).first()
    if existing:
        return jsonify({'error': 'Value already in this ValueSet'}), 409

    link = ValueSetValue(
        valueset_guid=concept.valueset,
        value_guid=value_guid,
        sort_order=data.get('sort_order'),
    )
    db.session.add(link)

    concept.no_of_values_connected = ValueSetValue.query.filter_by(
        valueset_guid=concept.valueset
    ).count() + 1
    db.session.commit()
    return jsonify(link.to_dict()), 201


@concepts_bp.route('/concepts/<concept_guid>/values/<value_guid>', methods=['DELETE'])
@requires_role('read_write')
def remove_concept_value(concept_guid, value_guid):
    if not _is_valid_uuid(concept_guid) or not _is_valid_uuid(value_guid):
        return jsonify({'error': 'Invalid GUID'}), 400
    concept = Concept.query.filter_by(guid=concept_guid).first()
    if not concept:
        return jsonify({'error': 'Concept not found'}), 404
    if not concept.valueset:
        return jsonify({'error': 'Concept does not have a valueset'}), 400

    link = ValueSetValue.query.filter_by(
        valueset_guid=concept.valueset, value_guid=value_guid
    ).first()
    if not link:
        return jsonify({'error': 'Membership not found'}), 404
    db.session.delete(link)

    concept.no_of_values_connected = max(
        0, ValueSetValue.query.filter_by(valueset_guid=concept.valueset).count() - 1
    )
    db.session.commit()
    return jsonify({'message': 'Removed'}), 200



# ---------------------------------------------------------------------------
# #951 stage D -- export, and stage C -- the import records
# ---------------------------------------------------------------------------

@concepts_bp.route('/concepts/export.xlsx', methods=['GET'])
@requires_role('read_only')
def export_concepts():
    """The catalogue as .xlsx in the import template's column order (D.1).

    Takes the list's own filters (D.2). GATED, unlike the paged list: a bulk
    export of the whole catalogue is a different exposure from a search, and
    the decision is visible here (D.5).
    """
    from flask import send_file
    from app.services.concept_export import build_xlsx
    try:
        concepts = filtered_concepts(request.args).all()
    except cat_svc.UnknownCategory as e:
        return jsonify({'error': str(e)}), 400
    buf = build_xlsx(concepts)
    return send_file(buf, as_attachment=True, download_name='plan_concepts.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@concepts_bp.route('/concept-imports', methods=['GET'])
@requires_role('read_only')
def list_concept_imports():
    rows = ConceptImport.query.order_by(ConceptImport.created_at.desc()).limit(200).all()
    return jsonify({'items': [r.to_dict() for r in rows], 'total': len(rows)}), 200


@concepts_bp.route('/concept-imports/<guid>', methods=['GET'])
@requires_role('read_only')
def read_concept_import(guid):
    """One import, with exactly what it produced (C.3): the concepts it
    CREATED and the category links it added."""
    rec = ConceptImport.query.filter_by(guid=guid).first()
    if rec is None:
        return jsonify({'error': 'Not found'}), 404
    d = rec.to_dict()
    d['created_concepts'] = [c.guid for c in Concept.query.filter_by(import_guid=guid).order_by(Concept.concept_name)]
    d['category_links'] = [{'concept_guid': l.concept_guid, 'category_guid': l.category_guid}
                           for l in ConceptCategoryLink.query.filter_by(import_guid=guid)]
    return jsonify(d), 200
