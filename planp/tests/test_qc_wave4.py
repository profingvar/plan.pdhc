"""QC wave 4: auth defaults and gates, and bulk concept operations."""
from unittest.mock import patch

import pytest

from app import db
from app.models.concept_models import (
    CanonicalLib, Concept, ConceptCategory, ConceptCategoryLink, ConceptSubset,
    ConceptSubsetLink,
)
from app.models.forms_models import FormDefinition, FormDefinitionItem
from app.services import dispatch_service
from tests.conftest import (
    SAMPLE_ACCESS_BLOB, SAMPLE_READONLY_BLOB, SAMPLE_SU_BLOB, set_sso_session,
)


def test_AUTH_DISABLED_unset_means_auth_is_enforced(app, monkeypatch):
    from app.config import _auth_disabled
    monkeypatch.delenv('AUTH_DISABLED', raising=False)
    assert _auth_disabled() is False
    monkeypatch.setenv('AUTH_DISABLED', 'true')
    assert _auth_disabled() is True


# --- web write routes -------------------------------------------------------

_WRITE_BLUEPRINTS = ('concepts_web.', 'values_web.', 'valuesets_web.',
                     'plandefinitions_web.', 'forms_web.', 'forms_defs_web.', 'lookup_web.')


def _write_urls(app):
    for rule in app.url_map.iter_rules():
        if 'POST' in rule.methods and rule.endpoint.startswith(_WRITE_BLUEPRINTS):
            url = rule.rule
            for arg in rule.arguments:
                url = url.replace(f'<{arg}>', 'nope')
            yield url


def test_every_web_POST_refuses_a_read_only_account(app, client):
    set_sso_session(client, SAMPLE_READONLY_BLOB)
    urls = list(_write_urls(app))
    assert len(urls) > 30
    allowed = [u for u in urls
               if u != '/concepts/import'     # SU-only, checked below
               and client.post(u).status_code != 403]
    assert allowed == []
    r = client.post('/concepts/import', follow_redirects=True)
    assert 'Only SU admins' in r.get_data(as_text=True)


def test_every_web_POST_refuses_an_anonymous_caller(app, client):
    for url in _write_urls(app):
        r = client.post(url)
        assert r.status_code == 302 and '/login' in r.headers['Location'], url


@pytest.mark.parametrize('blob', [SAMPLE_ACCESS_BLOB, SAMPLE_SU_BLOB])
def test_planning_role_and_su_may_write(client, blob):
    set_sso_session(client, blob)
    assert client.post('/concepts/bulk/archive').status_code == 302


def test_AUTH_DISABLED_bypasses_the_write_gate(app, client, monkeypatch):
    monkeypatch.setitem(app.config, 'AUTH_DISABLED', True)
    assert client.post('/concepts/bulk/archive').status_code == 302


# --- dispatch, forms API key, contract paging --------------------------------

DISPATCH = '/api/v1/PlanDefinition/nope/dispatch'


def test_dispatch_needs_authentication(client):
    assert client.post(DISPATCH, json={'provider_guid': 'x'}).status_code == 401


def test_dispatch_accepts_a_session_or_a_service_key(app, client, monkeypatch):
    monkeypatch.setitem(app.config, 'SIM_PDHC_SERVICE_KEY', 'k-sim')
    headers = {'X-Source-Service': 'sim.pdhc', 'X-Service-Key': 'k-sim'}
    r = client.post(DISPATCH, json={'provider_guid': 'x'}, headers=headers)
    assert r.status_code == 404  # authenticated; no such PlanDefinition
    set_sso_session(client, SAMPLE_READONLY_BLOB)
    assert client.post(DISPATCH, json={'provider_guid': 'x'}).status_code == 404


def test_forms_api_key_is_compared_in_constant_time(app, client, monkeypatch):
    import hmac
    monkeypatch.setitem(app.config, 'API_KEY', 'k-forms')
    with patch('app.api.forms.hmac.compare_digest', wraps=hmac.compare_digest) as spy:
        assert client.get('/api/v1/forms', headers={'X-API-Key': 'k-forms'}).status_code == 200
        assert client.get('/api/v1/forms', headers={'X-API-Key': 'k-wrong'}).status_code == 401
        assert client.get('/api/v1/forms', headers={'X-API-Key': 'nyckel-å'}).status_code == 401
    assert spy.call_count == 3


class _Page:
    def __init__(self, entries, next_url=None, status=200):
        self.status_code = status
        self._body = {'entry': entries,
                      'link': [{'relation': 'next', 'url': next_url}] if next_url else []}

    def json(self):
        return self._body


def test_contract_paging_follows_next_on_the_configured_host_only():
    pages = [_Page([{'n': 1}], 'https://elsewhere.example/fhir/Contract?_count=200&page=2'),
             _Page([{'n': 2}])]
    with patch.object(dispatch_service.http_requests, 'get', side_effect=pages) as get:
        entries = list(dispatch_service._contract_entries('http://contract'))
    assert entries == [{'n': 1}, {'n': 2}]
    assert [c.args[0] for c in get.call_args_list] == [
        'http://contract/fhir/Contract?_count=200',
        'http://contract/fhir/Contract?_count=200&page=2']


def test_contract_paging_stops_when_next_repeats():
    page = _Page([{'n': 1}], 'http://contract/fhir/Contract?_count=200')
    with patch.object(dispatch_service.http_requests, 'get', return_value=page) as get:
        assert list(dispatch_service._contract_entries('http://contract')) == [{'n': 1}]
    assert get.call_count == 1


# --- bulk concept operations -------------------------------------------------

@pytest.fixture
def concepts(app, client):
    with app.app_context():
        lib = CanonicalLib.query.filter_by(canonical_lib_name='local').first()
        if lib is None:
            lib = CanonicalLib(canonical_lib_name='local')
            db.session.add(lib)
            db.session.flush()
        rows = [Concept(concept_name=f'bulk-{n}', canonical_lib=lib.guid) for n in 'abc']
        cat = ConceptCategory(category_name='bulk-cat')
        subset = ConceptSubset(subset_name='bulk-old')
        db.session.add_all(rows + [cat, subset])
        db.session.commit()
        ids = {'guids': [c.guid for c in rows], 'cat': cat.guid, 'subset': subset.guid}
    set_sso_session(client, SAMPLE_SU_BLOB)
    yield ids
    with app.app_context():
        for model in (FormDefinitionItem, FormDefinition, ConceptSubsetLink,
                      ConceptSubset, ConceptCategoryLink, ConceptCategory):
            model.query.delete()
        Concept.query.filter(Concept.concept_name.like('bulk-%')).delete()
        db.session.commit()


def _post(client, op, **data):
    return client.post(f'/concepts/bulk/{op}', data=data, follow_redirects=True)


def test_bulk_delete_removes_the_ticked_concepts_and_their_links(app, client, concepts):
    a, b, c = concepts['guids']
    _post(client, 'groups', concept_guid=[a, b], group=[f'category:{concepts["cat"]}'])
    r = _post(client, 'delete', concept_guid=[a, b])
    assert 'Deleted 2 concept(s)' in r.get_data(as_text=True)
    with app.app_context():
        assert [x.guid for x in Concept.query.filter(Concept.guid.in_([a, b, c]))] == [c]
        assert ConceptCategoryLink.query.count() == 0


def test_delete_keeps_a_concept_that_a_form_definition_uses(app, client, concepts):
    a, b, _ = concepts['guids']
    with app.app_context():
        fd = FormDefinition(name='bulk-form', title='bulk-form')
        db.session.add(fd)
        db.session.flush()
        db.session.add(FormDefinitionItem(form_definition_guid=fd.guid, concept_guid=a))
        db.session.commit()
    html = _post(client, 'delete', concept_guid=[a, b]).get_data(as_text=True)
    assert 'Not deleted' in html and 'Deleted 1 concept(s)' in html
    client.post(f'/concepts/{a}/delete')
    with app.app_context():
        assert Concept.query.filter_by(guid=a).count() == 1
        assert Concept.query.filter_by(guid=b).count() == 0


def test_archive_hides_from_the_list_but_not_from_lookups(app, client, concepts):
    a = concepts['guids'][0]
    _post(client, 'archive', concept_guid=[a], action='archive')
    assert 'bulk-a' not in client.get('/concepts/').get_data(as_text=True)
    assert 'bulk-a' in client.get('/concepts/?subset=archived').get_data(as_text=True)
    assert client.get(f'/api/v1/concepts/{a}').status_code == 200
    _post(client, 'archive', concept_guid=[a], action='unarchive')
    assert 'bulk-a' in client.get('/concepts/').get_data(as_text=True)


def test_assign_several_concepts_to_several_groups(app, client, concepts):
    a, b, c = concepts['guids']
    groups = [f'subset:{concepts["subset"]}', f'category:{concepts["cat"]}']
    for _ in range(2):  # repeating must not duplicate memberships
        _post(client, 'groups', concept_guid=[a, b], group=groups, new_group_name='bulk-new')
    with app.app_context():
        for guid in (a, b):
            concept = Concept.query.filter_by(guid=guid).one()
            assert [s.subset_name for s in concept.subsets] == ['bulk-new', 'bulk-old']
            assert [x.category_name for x in concept.categories] == ['bulk-cat']
        assert Concept.query.filter_by(guid=c).one().subsets == []
        assert ConceptSubsetLink.query.count() == 4


@pytest.mark.parametrize('group', ['subset:nope', 'category:nope'])
def test_assign_to_an_unknown_group_writes_nothing(app, client, concepts, group):
    _post(client, 'groups', concept_guid=concepts['guids'], group=[group],
          new_group_name='bulk-never')
    with app.app_context():
        assert ConceptSubsetLink.query.count() == 0
        assert ConceptSubset.query.filter_by(subset_name='bulk-never').count() == 0
