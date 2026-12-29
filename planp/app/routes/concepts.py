import io
import os
from datetime import datetime, timezone

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, session,
    current_app,
)
from app.api.auth import sso_login_required, sso_write_required
from app import db
from app.models.concept_models import (
    Concept, CanonicalLib, ConceptType, ResponseType, Unit, ValueSet,
)
from app.services.name_uniqueness import NameUniquenessService
from app.services.concept_importer import (
    parse_xlsx, parse_csv, validate_and_import, compute_sha256, ImportError_,
)
from app.services.save_guard import guard_concept, SaveBlocked  # #521 GA-5
from app.services.canonical_libs import resolve_or_local

from app.models.concept_models import (
    ConceptCategory, ConceptCategoryLink, ConceptSubset, ConceptSubsetLink,
)
from app.services import concept_subsets as subset_svc
from app.services import concept_categories as cat_svc
from app.services import concept_deletion

concepts_web_bp = Blueprint('concepts_web', __name__, url_prefix='/concepts')


#: Sortable columns of the concept list: key -> what it sorts on.
#: `class` is the concept's categories (Condition, Symptom ...): a concept with
#: several sorts by the first one alphabetically, one with none sorts last.
SORT_KEYS = ('name', 'created', 'class')

#: The filter value that lists concepts marked for deletion.
DELETION_FILTER = 'marked-for-deletion'
#: The filter value that lists archived concepts; every other view hides them
#: (except the deletion queue, which must show everything marked).
ARCHIVED_FILTER = 'archived'
SPECIAL_FILTERS = (DELETION_FILTER, ARCHIVED_FILTER)


def _list_query(sort, direction, subset_guid):
    q = Concept.query
    if subset_guid == DELETION_FILTER:
        q = q.filter(Concept.marked_for_deletion_at.isnot(None))
    elif subset_guid == ARCHIVED_FILTER:
        q = q.filter(Concept.archived.is_(True))
    elif subset_guid:
        q = q.join(ConceptSubsetLink, ConceptSubsetLink.concept_guid == Concept.guid) \
             .filter(ConceptSubsetLink.subset_guid == subset_guid)
    if subset_guid not in SPECIAL_FILTERS:
        q = q.filter(Concept.archived.is_(False))
    desc = direction == 'desc'
    if sort == 'created':
        col = Concept.date_created
        order = [col.desc().nullslast() if desc else col.asc().nullsfirst()]
    elif sort == 'class':
        first_cat = (db.session.query(
                         ConceptCategoryLink.concept_guid.label('cg'),
                         db.func.min(ConceptCategory.category_name).label('cat'))
                     .join(ConceptCategory, ConceptCategory.guid == ConceptCategoryLink.category_guid)
                     .group_by(ConceptCategoryLink.concept_guid).subquery())
        q = q.outerjoin(first_cat, first_cat.c.cg == Concept.guid)
        col = first_cat.c.cat
        order = [(col.desc() if desc else col.asc()).nullslast()]
    else:
        order = [Concept.concept_name.desc() if desc else Concept.concept_name.asc()]
    # Stable tie-break, so paging through a sort never repeats or skips a row.
    return q.order_by(*order, Concept.concept_name.asc(), Concept.id.asc())


@concepts_web_bp.route('/')
def list_concepts():
    page = max(1, request.args.get('page', 1, type=int))
    sort = request.args.get('sort', 'name')
    if sort not in SORT_KEYS:
        sort = 'name'
    direction = 'desc' if request.args.get('dir') == 'desc' else 'asc'
    subset_guid = request.args.get('subset') or None
    subsets = ConceptSubset.query.order_by(ConceptSubset.subset_name).all()
    if subset_guid and subset_guid not in SPECIAL_FILTERS and subset_guid not in {s.guid for s in subsets}:
        subset_guid = None
    pagination = _list_query(sort, direction, subset_guid).paginate(
        page=page, per_page=50, error_out=False
    )
    return render_template('concepts/list.html', pagination=pagination,
                           sort=sort, direction=direction,
                           subset_guid=subset_guid, subsets=subsets,
                           deletion_filter=DELETION_FILTER,
                           archived_filter=ARCHIVED_FILTER,
                           n_archived=Concept.query.filter(Concept.archived.is_(True)).count(),
                           categories=ConceptCategory.query.order_by(ConceptCategory.category_name).all(),
                           n_marked=Concept.query.filter(Concept.marked_for_deletion_at.isnot(None)).count())


def _safe_back(default):
    back = request.form.get('next') or default
    return back if back.startswith('/') and not back.startswith('//') else default


@concepts_web_bp.route('/deletion-marks', methods=['POST'])
@sso_write_required
def mark_for_deletion():
    """Mark (action=mark) or unmark (action=unmark) the ticked concepts for
    deletion. Nothing is deleted here: deleting stays its own explicit step."""
    back = _safe_back(url_for('concepts_web.list_concepts'))
    guids = [g for g in request.form.getlist('concept_guid') if g]
    if not guids:
        flash('Tick at least one concept first.', 'error')
        return redirect(back)
    by = (session.get('sso_user') or {}).get('email')
    rows = Concept.query.filter(Concept.guid.in_(guids)).all()
    if request.form.get('action') == 'unmark':
        n = sum(1 for c in rows if c.marked_for_deletion_at is not None)
        for c in rows:
            c.marked_for_deletion_at = None
            c.marked_for_deletion_by = None
        db.session.commit()
        flash(f'Unmarked {n} concept(s) for deletion.', 'success')
    else:
        now = datetime.now(timezone.utc)
        n = 0
        for c in rows:
            if c.marked_for_deletion_at is None:      # keep who marked it first
                c.marked_for_deletion_at, c.marked_for_deletion_by = now, by
                n += 1
        db.session.commit()
        flash(f'Marked {n} concept(s) for deletion. Nothing is deleted until someone deletes them.', 'success')
    return redirect(back)


@concepts_web_bp.route('/subsets/mark', methods=['POST'])
@sso_write_required
def mark_subset():
    """Mark (or, with action=remove, unmark) the ticked concepts for a named
    subset. Naming a new subset creates it."""
    back = _safe_back(url_for('concepts_web.list_concepts'))   # never off-site
    guids = request.form.getlist('concept_guid')
    if not guids:
        flash('Tick at least one concept first.', 'error')
        return redirect(back)
    blob = session.get('sso_user') or {}
    author = blob.get('email')
    action = request.form.get('action', 'add')
    try:
        if action == 'remove':
            name = (request.form.get('subset_name') or '').strip()
            subset = ConceptSubset.query.filter_by(subset_name=name).first()
            if subset is None:
                flash(f'No subset named {name!r}.' if name else 'Subset name is required.', 'error')
                return redirect(back)
            n = subset_svc.unmark(guids, subset)
            db.session.commit()
            flash(f'Removed {n} concept(s) from subset "{subset.subset_name}".', 'success')
        else:
            subset = subset_svc.get_or_create(request.form.get('subset_name'), author=author)
            n = subset_svc.mark(guids, subset, author=author)
            db.session.commit()
            flash(f'Marked {n} concept(s) for subset "{subset.subset_name}" '
                  f'({len(guids) - n} already in it or unknown).', 'success')
    except subset_svc.SubsetError as e:
        db.session.rollback()
        flash(str(e), 'error')
    return redirect(back)


def _ticked():
    """The ticked concepts and where to go back to; flashes if none."""
    back = _safe_back(url_for('concepts_web.list_concepts'))
    guids = [g for g in request.form.getlist('concept_guid') if g]
    rows = (Concept.query.filter(Concept.guid.in_(guids))
            .order_by(Concept.concept_name).all()) if guids else []
    if not rows:
        flash('Tick at least one concept first.', 'error')
    return rows, back


def _names(concepts, limit=5):
    names = ', '.join(f'"{c.concept_name}"' for c in concepts[:limit])
    return names + (f' and {len(concepts) - limit} more' if len(concepts) > limit else '')


def _delete_and_report(concepts):
    who = (session.get('sso_user') or {}).get('email') or 'unknown'
    deleted, refused = concept_deletion.delete(concepts)
    removed = [f'{c.guid} {c.concept_name}' for c in deleted]
    message = f'Deleted {len(deleted)} concept(s): {_names(deleted)}.' if deleted else ''
    kept = (f'Not deleted because a PlanDefinition or form definition uses them: '
            f'{_names(refused)}. Archive them instead.') if refused else ''
    db.session.commit()
    if removed:
        current_app.logger.warning('concepts deleted by %s: %s', who, '; '.join(removed))
        flash(message, 'success')
    if kept:
        flash(kept, 'error')
    return deleted


@concepts_web_bp.route('/bulk/delete', methods=['POST'])
@sso_write_required
def bulk_delete():
    rows, back = _ticked()
    if rows:
        _delete_and_report(rows)
    return redirect(back)


@concepts_web_bp.route('/bulk/archive', methods=['POST'])
@sso_write_required
def bulk_archive():
    """action=archive (default) or unarchive."""
    rows, back = _ticked()
    if rows:
        archive = request.form.get('action') != 'unarchive'
        changed = [c for c in rows if c.archived != archive]
        for c in changed:
            c.archived = archive
        db.session.commit()
        flash(f'{"Archived" if archive else "Unarchived"} {len(changed)} concept(s).', 'success')
    return redirect(back)


@concepts_web_bp.route('/bulk/groups', methods=['POST'])
@sso_write_required
def bulk_assign_groups():
    """Add the ticked concepts to several groups at once. A group is a subset
    (`subset:<guid>`, or a new name) or a category (`category:<guid>`). Only
    adds: existing memberships stay."""
    rows, back = _ticked()
    if not rows:
        return redirect(back)
    author = (session.get('sso_user') or {}).get('email')
    chosen = request.form.getlist('group')
    new_name = (request.form.get('new_group_name') or '').strip()
    if not chosen and not new_name:
        flash('Choose at least one group or name a new one.', 'error')
        return redirect(back)
    try:
        subsets, categories = [], []
        for ref in chosen:
            kind, _, guid = ref.partition(':')
            if kind == 'subset':
                subset = ConceptSubset.query.filter_by(guid=guid).first()
                if subset is None:
                    raise subset_svc.SubsetError('Unknown group.')
                subsets.append(subset)
            else:
                categories.extend(cat_svc.resolve_all([guid]))
        if new_name:
            subsets.append(subset_svc.get_or_create(new_name, author=author))
        guids = [c.guid for c in rows]
        n = sum(subset_svc.mark(guids, s, author=author) for s in dict.fromkeys(subsets))
        for guid in guids:
            n += cat_svc.add(guid, categories)
        db.session.commit()
    except (subset_svc.SubsetError, cat_svc.UnknownCategory) as e:
        db.session.rollback()
        flash(str(e), 'error')
        return redirect(back)
    group_names = ([s.subset_name for s in dict.fromkeys(subsets)]
                   + [c.category_name for c in categories])
    flash(f'Assigned {len(rows)} concept(s) to {", ".join(group_names)} '
          f'({n} new membership(s)).', 'success')
    return redirect(back)


@concepts_web_bp.route('/create', methods=['GET', 'POST'])
@sso_write_required
def create_concept():
    if request.method == 'POST':
        name = request.form.get('concept_name', '').strip()
        # #786 item 2: no canonical library chosen means the term is local.
        # Resolved before guard_concept() so the validator sees the real value
        # rather than an empty string it would reject.
        canon_lib = resolve_or_local(request.form.get('canonical_lib'),
                                     author=name or None)

        error = NameUniquenessService.validate_name_for_manual_entry(
            name, Concept, 'concept_name'
        )
        if error:
            flash(error, 'error')
            return redirect(url_for('concepts_web.create_concept'))

        # #521 GA-5 — full fail-closed validation (supersedes the single-choice-only check)
        response_type_guid = request.form.get('response_type')
        valueset_guid = request.form.get('valueset')
        try:
            guard_concept({
                'response_type': response_type_guid or None,
                'unit': request.form.get('unit') or None,
                'valueset': valueset_guid or None,
                'canonical_lib': canon_lib,
                'canonical_refnumber': request.form.get('canonical_refnumber'),
                'range_low': request.form.get('range_low', type=float),
                'range_high': request.form.get('range_high', type=float),
            })
        except SaveBlocked as e:
            for m in e.messages():
                flash(m, 'error')
            return redirect(url_for('concepts_web.create_concept'))

        concept = Concept(
            concept_name=name,
            canonical_lib=canon_lib,
            canonical_refnumber=request.form.get('canonical_refnumber'),
            concept_display_text=request.form.get('concept_display_text'),
            concept_explain=request.form.get('concept_explain'),
            concept_type=request.form.get('concept_type') or None,
            response_type=response_type_guid or None,
            unit=request.form.get('unit') or None,
            valueset=valueset_guid or None,
            range_low=request.form.get('range_low', type=float),
            range_high=request.form.get('range_high', type=float),
            anchor_low_text=request.form.get('anchor_low_text') or None,
            anchor_high_text=request.form.get('anchor_high_text') or None,
        )
        db.session.add(concept)
        db.session.flush()
        # #951 A.6: categories chosen in the form (guids; the one resolver).
        cat_svc.add(concept.guid, cat_svc.resolve_all(request.form.getlist('categories')))
        db.session.commit()
        flash('Concept created.', 'success')
        return redirect(url_for('concepts_web.list_concepts'))

    return render_template('concepts/create.html',
                           canonical_libs=CanonicalLib.query.all(),
                           concept_types=ConceptType.query.all(),
                           response_types=ResponseType.query.all(),
                           units=Unit.query.all(),
                           valuesets=ValueSet.query.all(),
                           categories=ConceptCategory.query.order_by(ConceptCategory.category_name).all())


@concepts_web_bp.route('/<guid>')
def view_concept(guid):
    concept = Concept.query.filter_by(guid=guid).first_or_404()
    return render_template('concepts/view.html', concept=concept)


@concepts_web_bp.route('/<guid>/edit', methods=['GET', 'POST'])
@sso_write_required
def edit_concept(guid):
    concept = Concept.query.filter_by(guid=guid).first_or_404()

    if request.method == 'POST':
        name = request.form.get('concept_name', '').strip()

        # Check uniqueness only if name changed
        if name != concept.concept_name:
            error = NameUniquenessService.validate_name_for_manual_entry(
                name, Concept, 'concept_name'
            )
            if error:
                flash(error, 'error')
                return redirect(url_for('concepts_web.edit_concept', guid=guid))

        # #521 GA-5 — full fail-closed validation (supersedes the single-choice-only check)
        response_type_guid = request.form.get('response_type')
        valueset_guid = request.form.get('valueset')
        try:
            guard_concept({
                'response_type': response_type_guid or None,
                'unit': request.form.get('unit') or None,
                'valueset': valueset_guid or None,
                'canonical_lib': resolve_or_local(request.form.get('canonical_lib')),
                'canonical_refnumber': request.form.get('canonical_refnumber'),
                'range_low': request.form.get('range_low', type=float),
                'range_high': request.form.get('range_high', type=float),
            })
        except SaveBlocked as e:
            for m in e.messages():
                flash(m, 'error')
            return redirect(url_for('concepts_web.edit_concept', guid=guid))

        concept.concept_name = name
        # #786 item 2: same rule on edit. Clearing the field means local --
        # it must not write NULL into a NOT NULL column.
        concept.canonical_lib = resolve_or_local(
            request.form.get('canonical_lib'))
        concept.canonical_refnumber = request.form.get('canonical_refnumber')
        concept.concept_display_text = request.form.get('concept_display_text')
        concept.concept_explain = request.form.get('concept_explain')
        concept.concept_type = request.form.get('concept_type') or None
        concept.response_type = response_type_guid or None
        concept.unit = request.form.get('unit') or None
        concept.valueset = valueset_guid or None
        concept.range_low = request.form.get('range_low', type=float)
        concept.range_high = request.form.get('range_high', type=float)
        concept.anchor_low_text = request.form.get('anchor_low_text') or None
        concept.anchor_high_text = request.form.get('anchor_high_text') or None
        # #951 A.6: the hidden marker says the form HAD the field, so an empty
        # selection means "no categories" rather than "not on this form".
        if request.form.get('categories_present'):
            cat_svc.replace(concept.guid, cat_svc.resolve_all(request.form.getlist('categories')))

        db.session.commit()
        flash('Concept updated.', 'success')
        return redirect(url_for('concepts_web.view_concept', guid=guid))

    return render_template('concepts/edit.html',
                           concept=concept,
                           canonical_libs=CanonicalLib.query.all(),
                           concept_types=ConceptType.query.all(),
                           response_types=ResponseType.query.all(),
                           units=Unit.query.all(),
                           valuesets=ValueSet.query.all(),
                           categories=ConceptCategory.query.order_by(ConceptCategory.category_name).all())


@concepts_web_bp.route('/<guid>/delete', methods=['POST'])
@sso_write_required
def delete_concept(guid):
    concept = Concept.query.filter_by(guid=guid).first_or_404()
    if _delete_and_report([concept]):
        return redirect(url_for('concepts_web.list_concepts'))
    return redirect(url_for('concepts_web.view_concept', guid=guid))


@concepts_web_bp.route('/import', methods=['GET', 'POST'])
@sso_login_required
def import_concepts_page():
    """Admin upload page for bulk-importing concepts (ticket #134).

    Requires SU admin: a non-admin SSO user reaches the page but the
    POST handler refuses with a flashed error.
    """
    blob = session.get('sso_user') or {}
    is_admin = bool(blob.get('is_su_admin'))
    report = None

    if request.method == 'POST':
        if not is_admin:
            flash('Only SU admins can bulk-import concepts.', 'error')
            return redirect(url_for('concepts_web.import_concepts_page'))

        f = request.files.get('file')
        if not f or not f.filename:
            flash('Please choose a file to upload.', 'error')
            return redirect(url_for('concepts_web.import_concepts_page'))

        raw = f.read()
        if not raw:
            flash('Uploaded file is empty.', 'error')
            return redirect(url_for('concepts_web.import_concepts_page'))

        sha = compute_sha256(raw)
        ext = os.path.splitext(f.filename)[1].lower()
        try:
            if ext == '.xlsx':
                rows = parse_xlsx(io.BytesIO(raw))
            elif ext == '.csv':
                rows = parse_csv(io.BytesIO(raw))
            else:
                flash(f'Unsupported file extension {ext!r}; use .xlsx or .csv', 'error')
                return redirect(url_for('concepts_web.import_concepts_page'))
        except ImportError_ as e:
            flash(f'Parse error: {e}', 'error')
            return redirect(url_for('concepts_web.import_concepts_page'))

        dry_run = (request.form.get('dry_run', '').strip().lower() == 'true')
        operator = blob.get('email') or blob.get('user_guid') or 'sso:unknown'
        report = validate_and_import(
            rows, operator=operator, filename=f.filename,
            sha256=sha, dry_run=dry_run,
            category=(request.form.get('category') or '').strip() or None, entry_point='web',
        )
        if report['rejected']:
            flash(
                f'{report["summary"]["n_accepted"]} imported, '
                f'{report["summary"]["n_rejected"]} rejected.',
                'warning',
            )
        else:
            flash(
                f'{report["summary"]["n_accepted"]} concept(s) imported '
                + ('(dry-run).' if report['summary']['dry_run'] else 'successfully.'),
                'success',
            )

    from app.models.concept_models import ConceptCategory
    return render_template('concepts/import.html', report=report,
                           categories=ConceptCategory.query.order_by(ConceptCategory.category_name).all())
