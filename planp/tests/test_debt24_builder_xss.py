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


# --- DEBT-77: HTML strings built in JS must escape stored values ----------

HTML_PAYLOADS = ('<img src=x onerror=alert(1)>', '" onmouseover="alert(1)')


def _builder_html(app, client):
    set_sso_session(client, SAMPLE_ACCESS_BLOB)
    r = client.get('/plandefinitions/builder')
    assert r.status_code == 200
    return r.get_data(as_text=True)


def _func_body(script, name):
    m = re.search(r'function ' + re.escape(name) + r'\(.*?\n}\n', script, re.S)
    assert m, f'{name} not found'
    return m.group(0)


def test_eschtml_helper_escapes_all_five_chars(app, client):
    script = '\n'.join(_script_blocks(_builder_html(app, client)))
    body = _func_body(script, 'escHtml')
    for ch, ent in (('&', '&amp;'), ('<', '&lt;'), ('>', '&gt;'),
                    ('"', '&quot;'), ("'", '&#39;')):
        assert f"/{ch}/g, '{ent}'" in body, ch
    # & must be replaced first so entities are not double-escaped wrongly.
    assert body.index('/&/g') < body.index('/</g')
    # The #984 helper delegates to it.
    assert 'return escHtml(v);' in _func_body(script, 'escAttr')


def test_option_builders_escape_stored_names(app, client):
    script = '\n'.join(_script_blocks(_builder_html(app, client)))
    concept = _func_body(script, 'conceptSelect')
    assert '${escHtml(c.concept_name)}' in concept
    assert 'value="${escHtml(c.guid)}"' in concept
    assert '${escHtml(selectedGuid)}' in concept
    assert '${c.concept_name}' not in concept
    unit = _func_body(script, 'unitSelect')
    assert '${escHtml(u.unit_name)}' in unit
    assert 'value="${escHtml(u.guid)}"' in unit
    assert '${u.unit_name}' not in unit


def test_goal_action_form_templates_escape_stored_values(app, client):
    script = '\n'.join(_script_blocks(_builder_html(app, client)))
    goal = _func_body(script, 'addGoal')
    assert "${escHtml(data.target_categorical_text || '')}" in goal
    assert "${escHtml(data.target_range_high || data.target_operator || '')}" in goal

    for fn in ('addAction', 'addFormAction'):
        body = _func_body(script, fn)
        assert "value=\"${escHtml(data.title || '')}\"" in body, fn
        assert "${escHtml(data.description || '')}</textarea>" in body, fn
        assert 'Activity: ${escHtml(data.guid)}' in body, fn
        assert '${data.title' not in body, fn
        assert '${data.description' not in body, fn

    form = _func_body(script, 'addFormAction')
    assert '${escHtml(q.title)}' in form
    assert 'value="${escHtml(q.form_guid)}"' in form
    assert '${q.title}' not in form

    txn = _func_body(script, 'addTransaction')
    assert "${escHtml(data.expected_value || '')}" in txn

    # Value-set values are added with textContent, never as HTML.
    cat = _func_body(script, 'populateCatValues')
    assert 'opt.textContent = v.value_display_text || v.value_name;' in cat


def test_no_raw_stored_field_interpolation_in_builder(app, client):
    """Every ${data.*}, ${c.*}, ${u.*}, ${q.*}, ${vs.*} sits inside escHtml."""
    script = '\n'.join(_script_blocks(_builder_html(app, client)))
    raw = re.findall(r'\$\{\s*(?:data|c|u|q|vs|v)\.[a-z_]+\s*(?:\|\||\})', script)
    assert raw == [], raw


def test_builder_renders_with_html_injection_names(app, client):
    from app.models.concept_models import CanonicalLib, Concept, Unit, ValueSet
    from app.models.fhir_models import PlanDefinition
    from app.models.forms_models import Questionnaire

    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        lib = CanonicalLib(canonical_lib_name=f'debt77-lib-{tag}')
        db.session.add(lib)
        db.session.flush()
        rows = []
        for i, p in enumerate(HTML_PAYLOADS):
            rows += [
                Unit(unit_name=f'{p}u{i}{tag}'),
                ValueSet(canonical_lib=lib.guid, valueset_name=f'{p}vs{i}{tag}'),
                Concept(canonical_lib=lib.guid, concept_name=f'{p}c{i}{tag}'),
                Questionnaire(form_guid=str(uuid.uuid4()), version=1,
                              title=f'{p}form{i}{tag}', status='active',
                              fhir_json={'resourceType': 'Questionnaire'}),
            ]
        pd = PlanDefinition(
            title=f'debt77 plan {tag}',
            goal=json.dumps([{'concept_name': f'{HTML_PAYLOADS[0]}g{tag}',
                              'target_type': 'categorical',
                              'target_categorical_text': HTML_PAYLOADS[1]}]),
            action=json.dumps([
                {'title': f'{HTML_PAYLOADS[0]}act{tag}', 'description': HTML_PAYLOADS[1]},
                {'title': f'{HTML_PAYLOADS[1]}form{tag}', 'is_form': True},
            ]))
        db.session.add_all(rows + [pd])
        db.session.commit()
        fhir_id = pd.fhir_id

    set_sso_session(client, SAMPLE_ACCESS_BLOB)
    r = client.get(f'/plandefinitions/builder?plandef_id={fhir_id}')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    # Raw markup never reaches the server-rendered page: names live only in
    # |tojson literals (< and > as \u003c/\u003e) and are escaped by escHtml
    # when the client builds the rows.
    assert '<img src=x onerror=alert(1)>' not in html
    assert f'\\u003cimg src=x onerror=alert(1)\\u003ec0{tag}' in html
    script = '\n'.join(_script_blocks(html))
    concepts = json.loads(re.search(r'const CONCEPTS = (.*);\n', script).group(1))
    names = [c['concept_name'] for c in concepts]
    assert f'{HTML_PAYLOADS[0]}c0{tag}' in names
    assert f'{HTML_PAYLOADS[1]}c1{tag}' in names
