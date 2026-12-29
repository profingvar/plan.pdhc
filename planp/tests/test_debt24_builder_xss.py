"""DEBT-24: stored names must not break out of the builder's <script> block.

The builder embeds concepts, units, value sets, plan types, existing
goals/actions and produced forms as JS literals. They are serialised with
Jinja's |tojson, which escapes <, >, & and ', so a name holding
"</script><script>alert(1)</script>" stays inside the string literal.
"""
import json
import re
import uuid

from app import db
from tests.conftest import SAMPLE_ACCESS_BLOB, set_sso_session

PAYLOAD = '</script><script>alert(1)</script>'


def _script_blocks(html):
    return re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S)


def test_tojson_escapes_script_close(app):
    with app.app_context():
        out = app.jinja_env.from_string('{{ v | tojson }}').render(v=PAYLOAD)
    assert '</script>' not in out
    assert '\\u003c/script\\u003e' in out
    assert json.loads(out) == PAYLOAD


def test_builder_escapes_stored_names(app, client):
    from app.models.concept_models import CanonicalLib, Concept, Unit, ValueSet
    from app.models.fhir_models import PlanDefinition
    from app.models.forms_models import Questionnaire

    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        lib = CanonicalLib(canonical_lib_name=f'debt24-lib-{tag}')
        db.session.add(lib)
        db.session.flush()
        unit = Unit(unit_name=f'{PAYLOAD}u{tag}')
        vs = ValueSet(canonical_lib=lib.guid, valueset_name=f'{PAYLOAD}vs{tag}')
        concept = Concept(canonical_lib=lib.guid, concept_name=f'{PAYLOAD}c{tag}')
        pd = PlanDefinition(
            title=f'debt24 plan {tag}',
            action=json.dumps([{'title': f'{PAYLOAD}act{tag}', 'is_form': True}]))
        form = Questionnaire(
            form_guid=str(uuid.uuid4()), version=1, title=f'{PAYLOAD}form{tag}',
            status='active', fhir_json={'resourceType': 'Questionnaire'})
        db.session.add_all([unit, vs, concept, pd, form])
        db.session.commit()
        fhir_id = pd.fhir_id

    set_sso_session(client, SAMPLE_ACCESS_BLOB)
    r = client.get(f'/plandefinitions/builder?plandef_id={fhir_id}')
    assert r.status_code == 200
    html = r.get_data(as_text=True)

    assert '</script><script>' not in html
    assert 'alert(1)</script>' not in html
    # Every escaped name is present, so the data still reaches the page.
    for suffix in ('u', 'vs', 'c', 'act', 'form'):
        assert f'\\u003c/script\\u003e\\u003cscript\\u003ealert(1)\\u003c/script\\u003e{suffix}{tag}' in html

    # The JS data literals still parse as JSON and round-trip the raw name.
    script = '\n'.join(_script_blocks(html))
    concepts = json.loads(re.search(r'const CONCEPTS = (.*);\n', script).group(1))
    assert f'{PAYLOAD}c{tag}' in [c['concept_name'] for c in concepts]
    actions = json.loads(re.search(r'const EXISTING_ACTIONS = (.*);\n', script).group(1))
    assert actions[0]['title'] == f'{PAYLOAD}act{tag}'
