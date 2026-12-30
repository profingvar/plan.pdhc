"""T-0023 — the six derived Clinical Note concepts."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import uuid

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app import db
from app.models.concept_models import (
    CanonicalLib, Concept, ResponseType, ValueCatalog, ValueSet, ValueSetValue,
)
from app.models.fhir_models import PlanDefinition
from app.services import note_extract as ne
from app.services import clinical_note, plandef_validation
from app.services.form_definitions_service import create_form_definition
from app.services.forms_service import _map_response_type
from tests.conftest import SAMPLE_ACCESS_BLOB, set_sso_session

P = '00000000-0000-4000-8000-00000000'
#: The shared contract, written out: not derived from the module under test.
EXPECTED = {
    P + 'c201': ('Note: Symptom Worsening', 'boolean', []),
    P + 'c202': ('Note: Medication Adherence Issue', 'boolean', []),
    P + 'c203': ('Note: Follow-up Requested', 'boolean', []),
    P + 'c204': ('Note: Red Flag Mentioned', 'boolean', []),
    P + 'c205': ('Note: Length Bucket', 'single choice', ['short', 'medium', 'long']),
    P + 'c206': ('Note: Origin Type', 'single choice', ['scheduled', 'spontaneous']),
}
MODELS = (Concept, CanonicalLib, ResponseType, ValueSet, ValueCatalog, ValueSetValue)
TABLES = [m.__tablename__ for m in MODELS]
OURS = ('boolean', 'single choice')
#: response types already in the database before seeding
TYPES = [(), ('Boolean', 'Single choice'), ('boolean', 'Single Choice'), ('Boolean',)]


def _dump(conn):
    return {t: [tuple(r) for r in conn.execute(sa.text(f'SELECT * FROM {t} ORDER BY id'))]  # noqa: S608
            for t in TABLES}


def _facts(conn):
    """{concept guid: (name, response type, codes in order)} plus fixed columns."""
    out = {}
    for r in conn.execute(sa.text(
            'SELECT c.*, l.canonical_lib_name, r.response_type_name FROM concepts c '
            'JOIN canonical_libs l ON l.guid = c.canonical_lib '
            'JOIN response_types r ON r.guid = c.response_type')).mappings().all():
        if r['guid'] not in EXPECTED:
            continue
        codes = conn.execute(sa.text(
            'SELECT v.canonical_refnumber FROM valueset_values l '
            'JOIN values_catalog v ON v.guid = l.value_guid '
            'WHERE l.valueset_guid = :vs ORDER BY l.sort_order'),
            {'vs': r['valueset']}).scalars().all()
        assert r['canonical_lib_name'].lower() == 'local'
        assert r['no_of_values_connected'] == len(codes)
        assert (r['valueset'] is None) == (not codes)
        assert not r['archived'] and r['vers_number'] == 1
        out[r['guid']] = (r['concept_name'], r['response_type_name'].lower(), codes)
    return out


# --- the helper -----------------------------------------------------------------

def test_constants_are_the_contract():
    assert {c.guid: (c.name, c.response_type.lower(), [code for _, code in c.values])
            for c in ne.CONCEPTS} == EXPECTED
    assert ne.CONCEPT_GUIDS == set(EXPECTED)


def test_seed_is_idempotent_and_canonical(db_session):
    ne.ensure_concepts()
    before = _dump(db_session.connection())
    ne.ensure_concepts()
    assert _dump(db_session.connection()) == before
    assert _facts(db_session.connection()) == EXPECTED


@pytest.mark.parametrize('existing', TYPES)
def test_seed_reuses_the_response_types(db_session, existing):
    lowered = db.func.lower(ResponseType.response_type_name)
    ResponseType.query.filter(lowered.in_(OURS)).delete()
    for n in existing:
        db_session.add(ResponseType(guid=f'rt-{n}', response_type_name=n,
                                    response_type_display_text='kept', author='someone'))
    db_session.flush()
    concepts = ne.ensure_concepts()
    ne.ensure_concepts()
    rows = ResponseType.query.filter(lowered.in_(OURS)).all()
    assert sorted(r.response_type_name.lower() for r in rows) == sorted(OURS)
    for n in existing:
        row = next(r for r in rows if r.guid == f'rt-{n}')
        assert (row.response_type_name, row.response_type_display_text, row.author) == (
            n, 'kept', 'someone')
    for c in concepts:
        name = c.response_type_rel.response_type_name
        assert _map_response_type(name) == name.lower().replace(' ', '_')
        errors = [i for i in plandef_validation.validate_concept(c.to_dict())
                  if i.severity == plandef_validation.ERROR]
        assert errors == []


def test_seed_repairs_contract_fields_and_keeps_the_rest(db_session):
    c = {x.guid: x for x in ne.ensure_concepts()}[ne.LENGTH_BUCKET_GUID]
    c.concept_name, c.valueset, c.response_type = 'wrong', None, None
    c.concept_explain = 'written by an author'
    value = ValueCatalog.query.filter_by(guid=P + 'c251').one()
    value.canonical_refnumber, value.value_display_text = 'wrong', 'Kort'
    ValueSetValue.query.filter_by(value_guid=P + 'c252').delete()
    db_session.flush()
    ne.ensure_concepts()
    assert _facts(db_session.connection()) == EXPECTED
    assert c.concept_explain == 'written by an author'
    assert value.value_display_text == 'Kort'


# --- the API --------------------------------------------------------------------

@pytest.fixture
def web(app, client):
    r = app.test_cli_runner().invoke(args=['seed-note-extract-concepts'])
    assert r.exit_code == 0 and all(g in r.output for g in EXPECTED)
    set_sso_session(client, SAMPLE_ACCESS_BLOB)
    return client


@pytest.mark.parametrize('guid', sorted(EXPECTED))
def test_concept_api_reads_each_concept(web, guid):
    name, rt_name, codes = EXPECTED[guid]
    d = web.get(f'/api/v1/concepts/{guid}').get_json()
    assert (d['concept_guid'], d['concept_name']) == (guid, name)
    rt = web.get(f"/api/v1/lookup/response-types/{d['response_type']}").get_json()
    assert rt['response_type_name'].lower() == rt_name
    assert [v['canonical_refnumber'] for v in d.get('valueset_values', [])] == codes


def test_concept_api_search_lists_all_six(web):
    d = web.get('/api/v1/concepts?search=Note: &per_page=200').get_json()
    assert set(EXPECTED) <= {i['guid'] for i in d['items']}


def test_concepts_are_in_the_fhir_codesystem(web):
    d = web.get('/api/v1/CodeSystem/plan-pdhc-local').get_json()
    assert set(EXPECTED) <= {c['code'] for c in d['concept']}


# --- the builder pickers ---------------------------------------------------------

def _plan_picker(web, query=''):
    page = web.get(f'/plandefinitions/builder{query}').get_data(as_text=True)
    return {c['guid'] for c in json.loads(re.search(r'const CONCEPTS = (.*);\n', page).group(1))}


def test_builder_pickers_leave_them_out_but_the_api_does_not(web, app):
    with app.app_context():
        clinical_note.ensure_concept()      # an ordinary concept: still offered
        db.session.commit()
        form = create_form_definition({'title': f'ne-{uuid.uuid4().hex[:8]}'})['guid']

    plan = _plan_picker(web)
    page = web.get(f'/forms/definitions/{form}/edit').get_data(as_text=True)
    offered = set(re.findall(r'name="concept_guid" value="([^"]+)"', page))
    for picker in (plan, offered):
        assert clinical_note.CONCEPT_GUID in picker
        assert not picker & set(EXPECTED)

    items = web.get('/api/v1/concepts?search=Note: &per_page=200').get_json()['items']
    assert set(EXPECTED) <= {i['guid'] for i in items}
    for guid in EXPECTED:
        assert web.get(f'/api/v1/concepts/{guid}').status_code == 200
    with app.app_context():
        rows = Concept.query.filter(Concept.guid.in_(EXPECTED)).all()
        assert [c.archived for c in rows] == [False] * 6


def test_plan_picker_keeps_one_the_plan_already_uses(web, app):
    """As for archived concepts: hiding it would drop it on the next save."""
    with app.app_context():
        pd = PlanDefinition(title=f'ne-{uuid.uuid4().hex[:8]}', status='draft', action=json.dumps(
            [{'title': 'a', 'transactions': [{'concept_guid': P + 'c201'}]}]))
        db.session.add(pd)
        db.session.commit()
        fhir_id = pd.fhir_id
    assert _plan_picker(web, f'?plandef_id={fhir_id}') & set(EXPECTED) == {P + 'c201'}


# --- the migration --------------------------------------------------------------

@pytest.fixture
def migration():
    path = (pathlib.Path(__file__).parent.parent / 'migrations' / 'versions'
            / 'e2c201a0b0c2_note_extract_concepts.py')
    spec = importlib.util.spec_from_file_location('note_extract_migration', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn():
    with sa.create_engine('sqlite://').begin() as c:
        db.metadata.create_all(c)
        yield c


def _run(conn, step):
    with Operations.context(MigrationContext.configure(conn)):
        step()


def _add_types(conn, names):
    for n in names:
        conn.execute(ResponseType.__table__.insert().values(
            guid=f'rt-{n}', response_type_name=n, author='someone'))


@pytest.mark.parametrize('existing', TYPES)
def test_migration_seeds_once_and_downgrades(conn, migration, existing):
    _add_types(conn, existing)
    if existing:
        conn.execute(CanonicalLib.__table__.insert().values(
            guid='lib-1', canonical_lib_name='Local', author='someone'))
    before = _dump(conn)
    _run(conn, migration.upgrade)
    after = _dump(conn)
    _run(conn, migration.upgrade)
    assert _dump(conn) == after
    assert _facts(conn) == EXPECTED
    assert after['response_types'][:len(existing)] == before['response_types']
    assert len(after['response_types']) == 2
    assert len(after['canonical_libs']) == 1

    _run(conn, migration.downgrade)
    down = _dump(conn)
    for t in ('concepts', 'valuesets', 'values_catalog', 'valueset_values'):
        assert down[t] == []
    for t in ('response_types', 'canonical_libs'):
        assert down[t] == after[t]


def test_migration_and_helper_write_the_same_rows(app, conn, migration):
    """Every column but ids, generated guids and dates."""
    def rows(c):
        lib = dict(c.execute(sa.text('SELECT guid, lower(canonical_lib_name) FROM canonical_libs')).all())
        rt = dict(c.execute(sa.text('SELECT guid, lower(response_type_name) FROM response_types')).all())
        out = {}
        for t in ('concepts', 'valuesets', 'values_catalog', 'valueset_values'):
            key = 'valueset_guid' if t == 'valueset_values' else 'guid'
            found = c.execute(sa.text(
                f"SELECT * FROM {t} WHERE {key} LIKE :p"), {'p': P + 'c2%'}).mappings()  # noqa: S608
            out[t] = sorted(
                repr({k: lib.get(v, v) if k == 'canonical_lib' else
                      rt.get(v, v) if k == 'response_type' else v
                      for k, v in r.items() if k != 'id' and not k.startswith('date_')})
                for r in found)
        return out

    _run(conn, migration.upgrade)
    with app.app_context():
        for model, col in ((ValueSetValue, 'valueset_guid'), (Concept, 'guid'),
                           (ValueSet, 'guid'), (ValueCatalog, 'guid')):
            model.query.filter(getattr(model, col).like(P + 'c2%')).delete()
        ne.ensure_concepts()
        ours = rows(db.session.connection())
        db.session.rollback()
    theirs = rows(conn)
    assert [len(v) for v in theirs.values()] == [6, 2, 5, 5]
    assert ours == theirs


def test_downgrade_keeps_what_is_used_or_not_ours(conn, migration):
    _run(conn, migration.upgrade)
    conn.execute(sa.text("UPDATE concepts SET author = 'someone' WHERE guid = :g"),
                 {'g': P + 'c201'})
    # Length Bucket is in a category; another concept uses the Origin Type value set
    conn.execute(sa.text(
        "INSERT INTO concepts (guid, canonical_lib, concept_name, valueset, archived) "
        "SELECT 'other', canonical_lib, 'Other', valueset, false FROM concepts WHERE guid = :g"),
        {'g': P + 'c206'})
    conn.execute(db.metadata.tables['concept_category_links'].insert().values(
        concept_guid=P + 'c205', category_guid='cat'))
    _run(conn, migration.downgrade)
    left = set(conn.execute(sa.text('SELECT guid FROM concepts')).scalars())
    assert left == {P + 'c201', P + 'c205', 'other'}
    assert len(_dump(conn)['valueset_values']) == 5      # both value sets intact
    _run(conn, migration.upgrade)
    assert _facts(conn) == EXPECTED
