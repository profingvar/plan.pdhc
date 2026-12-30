"""T-0011 — Clinical Note: the canonical concept and its scheduled header."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import uuid

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app import db
from app.models.activity_models import Activity
from app.models.concept_models import CanonicalLib, Concept, ResponseType
from app.models.fhir_models import PlanDefinition
from app.services import clinical_note as cn
from app.services import plandef_validation
from app.services.forms_service import _map_response_type
from tests.conftest import SAMPLE_ACCESS_BLOB, set_sso_session

GUID = '00000000-0000-4000-8000-00000000c101'
EXT = 'urn:pdhc:fhir:extension:clinical-note-header'
MIGRATIONS = pathlib.Path(__file__).parent.parent / 'migrations'
HEADER = 'Uppföljning <A & B>'


def _note(**over):
    act = {'title': 'Monthly note', 'timing_type': 'once',
           'transactions': [{'concept_guid': GUID, 'requirement_type': 'required'}]}
    act.update(over)
    return act


@pytest.fixture
def concept(app):
    with app.app_context():
        cn.ensure_concept()
        db.session.commit()


@pytest.fixture
def web(client, concept):
    set_sso_session(client, SAMPLE_ACCESS_BLOB)
    return client


def _create(client, *actions):
    return client.post('/api/v1/plandefinitions', json={
        'title': f'cn-{uuid.uuid4().hex[:8]}', 'goals': [], 'actions': list(actions)})


def _codes(actions):
    return [i['code'] for i in cn.validate_actions(actions)]


# --- the concept ----------------------------------------------------------------

def _assert_canonical(row, lib_name, rt_name):
    assert row['guid'] == GUID
    assert row['concept_name'] == 'Clinical Note'
    assert row['canonical_refnumber'] == '34109-9'
    assert row['max_length'] == 1024
    assert lib_name.lower() == 'loinc' and rt_name.lower() in ('free text', 'text')


def test_seed_is_idempotent_and_canonical(app):
    with app.app_context():
        first = cn.ensure_concept().id
        db.session.commit()
        counts = [m.query.count() for m in (Concept, CanonicalLib, ResponseType)]
        assert cn.ensure_concept().id == first
        db.session.commit()
        assert counts == [m.query.count() for m in (Concept, CanonicalLib, ResponseType)]
        c = Concept.query.filter_by(guid=GUID).one()
        _assert_canonical(c.to_dict(), c.canonical_lib_rel.canonical_lib_name,
                          c.response_type_rel.response_type_name)


def test_seed_repairs_contract_fields_and_keeps_the_rest(app):
    with app.app_context():
        c = cn.ensure_concept()
        c.max_length, c.canonical_refnumber = None, 'wrong'
        c.concept_explain = 'written by an author'
        db.session.commit()
        cn.ensure_concept()
        db.session.commit()
        c = Concept.query.filter_by(guid=GUID).one()
        assert (c.max_length, c.canonical_refnumber) == (1024, '34109-9')
        assert c.concept_explain == 'written by an author'


def test_seed_matches_on_the_guid_not_the_loinc_code(app):
    with app.app_context():
        c = cn.ensure_concept()
        other = Concept(guid=str(uuid.uuid4()), canonical_lib=c.canonical_lib,
                        canonical_refnumber='34109-9', concept_name='Local note')
        db.session.add(other)
        db.session.delete(c)
        db.session.commit()
        assert cn.ensure_concept().guid == GUID
        db.session.commit()
        kept = Concept.query.filter_by(guid=other.guid).one()
        assert (kept.concept_name, kept.max_length) == ('Local note', None)
        db.session.delete(kept)
        db.session.commit()


#: (response types already there, the one the note must use)
TYPES = [((), 'Free text'), (('Free text',), 'Free text'), (('FREE TEXT',), 'FREE TEXT'),
         (('Text',), 'Text'), (('Text', 'Free text'), 'Free text')]


@pytest.mark.parametrize('existing,used', TYPES)
def test_seed_reuses_the_free_text_type(db_session, existing, used):
    ResponseType.query.filter(db.func.lower(ResponseType.response_type_name)
                              .in_(['free text', 'text'])).delete()
    for n in existing:
        db.session.add(ResponseType(guid=f'rt-{n}', response_type_name=n,
                                    response_type_display_text='kept', author='someone'))
    db.session.flush()
    c = cn.ensure_concept()
    db.session.expire_all()
    assert cn.ensure_concept().response_type == c.response_type
    assert c.response_type_rel.response_type_name == used
    rows = ResponseType.query.filter(db.func.lower(ResponseType.response_type_name)
                                     .in_(['free text', 'text'])).all()
    assert sorted(r.response_type_name for r in rows) == sorted(existing or ['Free text'])
    if existing:
        assert c.response_type == f'rt-{used}'
        assert {(r.guid, r.response_type_display_text, r.author) for r in rows} == {
            (f'rt-{n}', 'kept', 'someone') for n in existing}
    # plan's own readers of the name see text, whichever row it is
    assert _map_response_type(used) == 'text'
    assert plandef_validation.validate_concept(c.to_dict()) == []


def test_cli_seeds_the_concept(app):
    r = app.test_cli_runner().invoke(args=['seed-clinical-note'])
    assert r.exit_code == 0 and GUID in r.output


def test_concept_api_carries_max_length(web):
    d = web.get(f'/api/v1/concepts/{GUID}').get_json()
    assert d['max_length'] == 1024 and d['concept_guid'] == GUID


def _migration():
    path = MIGRATIONS / 'versions' / 'e1c101a0b0c1_clinical_note.py'
    spec = importlib.util.spec_from_file_location('clinical_note_migration', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize('existing,used', TYPES)
def test_migration_seeds_the_same_concept(existing, used):
    """On a schema without the two columns, as production is today."""
    mod = _migration()
    engine = sa.create_engine('sqlite://')
    old = sa.MetaData()
    for t in db.metadata.sorted_tables:
        t.to_metadata(old)
    for table, column in (('concepts', 'max_length'), ('activities', 'note_header')):
        old.tables[table]._columns.remove(old.tables[table].c[column])
    with engine.begin() as conn:
        old.create_all(conn)
        types = 'SELECT * FROM response_types ORDER BY guid'
        for n in existing:
            conn.execute(old.tables['response_types'].insert().values(
                guid=f'rt-{n}', response_type_name=n, author='someone'))
        before = conn.execute(sa.text(types)).all()
        if existing:
            conn.execute(old.tables['canonical_libs'].insert().values(
                guid='lib-1', canonical_lib_name='LOINC', canonical_lib_url='http://loinc.org'))
            # another free-text concept on the same LOINC code: not the canonical one
            conn.execute(old.tables['concepts'].insert().values(
                guid='c-other', canonical_lib='lib-1', canonical_refnumber='34109-9',
                concept_name='Local note', response_type=f'rt-{used}'))
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()
            mod.seed(conn)                      # a second run changes nothing
        rows = conn.execute(sa.text(
            'SELECT c.*, l.canonical_lib_name, r.response_type_name FROM concepts c '
            'JOIN canonical_libs l ON l.guid = c.canonical_lib '
            'JOIN response_types r ON r.guid = c.response_type')).mappings().all()
        if existing:
            other = next(r for r in rows if r['guid'] == 'c-other')
            assert (other['concept_name'], other['max_length'], other['response_type']) == (
                'Local note', None, f'rt-{used}')
            rows = [r for r in rows if r['guid'] != 'c-other']
        assert len(rows) == 1
        _assert_canonical(rows[0], rows[0]['canonical_lib_name'], rows[0]['response_type_name'])
        assert rows[0]['response_type_name'] == used
        after = conn.execute(sa.text(types)).all()
        if existing:
            assert (rows[0]['canonical_lib'], rows[0]['response_type']) == ('lib-1', f'rt-{used}')
            assert after == before              # no row added, renamed or altered
        else:
            assert len(after) == 1
        assert 'note_header' in {c['name'] for c in sa.inspect(conn).get_columns('activities')}
        with Operations.context(MigrationContext.configure(conn)):
            mod.downgrade()
        assert conn.execute(sa.text(types)).all() == after
        assert 'max_length' not in {c['name'] for c in sa.inspect(conn).get_columns('concepts')}


# --- note_header rule -----------------------------------------------------------

@pytest.mark.parametrize('given,stored', [
    (None, 'Clinical Note'), ('', 'Clinical Note'), ('   ', 'Clinical Note'),
    ('  Discharge ', 'Discharge'), ('å' * 120, 'å' * 120), ('😀' * 120, '😀' * 120)])
def test_header_is_normalised(given, stored):
    act = _note(note_header=given)
    assert cn.validate_actions([act]) == []
    assert act['note_header'] == stored


def test_missing_header_gets_the_default():
    act = _note()
    assert cn.validate_actions([act]) == [] and act['note_header'] == 'Clinical Note'


def test_bad_headers_are_refused_by_name():
    other = {'title': 'BP', 'transactions': [{'concept_guid': 'x'}]}
    assert _codes([_note(note_header='x' * 121)]) == ['note_header_too_long']
    assert _codes([_note(note_header=7)]) == ['note_header_invalid']
    assert _codes([{**other, 'note_header': 'H'}]) == ['note_header_without_note']
    assert _codes([_note(is_form=True, note_header='H')]) == ['note_header_without_note']


def test_other_activities_are_untouched():
    act = {'title': 'BP', 'note_header': None, 'transactions': [{'concept_guid': 'x'}]}
    before = json.dumps(act)
    assert cn.validate_actions([act]) == [] and json.dumps(act) == before


# --- API: stored and exported ---------------------------------------------------

def _header_ext(action):
    return [e['valueString'] for e in action['extension'] if e['url'] == EXT]


def test_api_create_persists_and_exports_the_header(web, app):
    r = _create(web, _note(note_header=HEADER),
                {'title': 'Plain', 'timing_type': 'once', 'transactions': []})
    assert r.status_code == 201
    body = web.get(f"/api/v1/plandefinitions/{r.get_json()['guid']}").get_json()
    note, plain = body['activities']
    assert note['note_header'] == HEADER             # as typed, not HTML-escaped
    assert note['transactions'][0]['max_length'] == 1024
    assert plain['note_header'] is None

    action, other = body['fhir_data']['action']
    assert action['note_header'] == HEADER and _header_ext(action) == [HEADER]
    assert action['code']['coding'] == [
        {'system': 'https://plan.pdhc.se/concepts', 'code': GUID, 'display': 'Clinical Note'},
        {'system': 'http://loinc.org', 'code': '34109-9', 'display': 'Note'}]
    assert action['timingTiming'] == {'repeat': {'count': 1}}
    assert 'extension' not in other and 'code' not in other

    fhir = web.get(f"/api/v1/PlanDefinition/{body['fhir_id']}").get_json()
    assert _header_ext(fhir['action'][0]) == [HEADER]


def test_api_default_header(web):
    body = _create(web, _note()).get_json()
    assert body['activities'][0]['note_header'] == 'Clinical Note'
    assert _header_ext(body['fhir_data']['action'][0]) == ['Clinical Note']


def test_api_refuses_a_long_header_on_create_and_update(web, app):
    bad = _create(web, _note(note_header='x' * 121))
    assert bad.status_code == 422 and bad.get_json()['error'] == 'note_header_invalid'

    guid = _create(web, _note(note_header='First')).get_json()['guid']
    url = f'/api/v1/plandefinitions/{guid}'
    assert web.put(url, json={'actions': [_note(note_header='x' * 121)]}).status_code == 422
    assert web.get(url).get_json()['activities'][0]['note_header'] == 'First'


def test_api_update_changes_the_header_of_the_same_activity(web):
    body = _create(web, _note(note_header='First')).get_json()
    act = body['activities'][0]['guid']
    r = web.put(f"/api/v1/plandefinitions/{body['guid']}",
                json={'actions': [_note(id=act, note_header='Second')]})
    out = r.get_json()
    assert [(a['guid'], a['note_header']) for a in out['activities']] == [(act, 'Second')]
    assert _header_ext(out['fhir_data']['action'][0]) == ['Second']


# --- web editor -----------------------------------------------------------------

def test_editor_create_and_edit(web, app):
    title = f'cn-web-{uuid.uuid4().hex[:8]}'
    r = web.post('/plandefinitions/create', data={
        'title': title, 'goal': '[]', 'action': json.dumps([_note(note_header='First')])})
    assert r.status_code == 302 and '/builder' not in r.headers['Location']
    with app.app_context():
        pd = PlanDefinition.query.filter_by(title=title).one()
        fhir_id = pd.fhir_id
        assert json.loads(pd.action)[0]['note_header'] == 'First'
        act = Activity.query.filter_by(title='Monthly note', note_header='First').first().guid

    def edit(header):
        return web.post(f'/plandefinitions/{fhir_id}/edit', data={
            'title': title, 'goal': '[]',
            'action': json.dumps([_note(id=act, note_header=header)])})

    assert '/builder' in edit('x' * 121).headers['Location']
    with app.app_context():
        assert Activity.query.filter_by(guid=act).one().note_header == 'First'
    edit('Second')
    with app.app_context():
        assert Activity.query.filter_by(guid=act).one().note_header == 'Second'
    page = web.get(f'/plandefinitions/builder?plandef_id={fhir_id}').get_data(as_text=True)
    assert 'action-note-header' in page and '"note_header": "Second"' in page
    assert f"CLINICAL_NOTE_GUID = '{GUID}'" in page
    assert f'NOTE_HEADER_MAX = {cn.HEADER_MAX_LENGTH};' in page
