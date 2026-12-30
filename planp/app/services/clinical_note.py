"""Clinical Note: the canonical free-text concept and its scheduled header (T-0011).

PDHC Clinical Note v1.0 is a shared contract: plan, request, gateway, cdr1,
dashboard and the provider/patient apps all key on the SAME concept guid, so it
is a constant here and never generated.

A Clinical Note is scheduled as an ordinary measurement activity holding a
transaction on that concept. The activity may carry ``note_header``, the
heading the author of the note sees; without one it is "Clinical Note".
This module owns the concept row, the header rule and the FHIR shape.
"""
from __future__ import annotations

from app import db
from app.models.concept_models import (
    PLAN_BASE, CanonicalLib, Concept, ResponseType,
)
from app.services.canonical_libs import REGISTERED_SYSTEM_URLS

CONCEPT_GUID = '00000000-0000-4000-8000-00000000c101'
CONCEPT_NAME = 'Clinical Note'
#: Names plan uses for free text, in order of preference; every consumer maps
#: both onto the wire's `text`. The first is the live row's name, and the one
#: given to a new row where neither exists.
RESPONSE_TYPE_NAMES = ('Free text', 'Text')
MAX_LENGTH = 1024

LOINC_CODE = '34109-9'
LOINC_DISPLAY = 'Note'  # LOINC's own name for the code, not ours
LOINC_SYSTEM = REGISTERED_SYSTEM_URLS['loinc']
CONCEPT_SYSTEM = f'{PLAN_BASE}/concepts'

DEFAULT_HEADER = CONCEPT_NAME
HEADER_MAX_LENGTH = 120
HEADER_EXTENSION_URL = 'urn:pdhc:fhir:extension:clinical-note-header'

SEED_AUTHOR = 'system (T-0011)'


def ensure_concept() -> Concept:
    """The canonical concept row, created or repaired. Idempotent; no commit.

    Matched on the concept GUID alone: another concept may hold the same LOINC
    code and is left as it is. Only the fields the shared contract fixes are repaired, so a display text
    or explanation somebody wrote is kept. The migration e1c101a0b0c1 does the
    same in SQL; tests/test_clinical_note_t0011.py holds the two together.
    """
    lib = CanonicalLib.query.filter(
        db.func.lower(CanonicalLib.canonical_lib_name) == 'loinc').first()
    if lib is None:
        lib = CanonicalLib(canonical_lib_name='loinc',
                           canonical_lib_display_text='LOINC',
                           canonical_lib_url=LOINC_SYSTEM, author=SEED_AUTHOR)
        db.session.add(lib)
    rt = None
    for name in RESPONSE_TYPE_NAMES:
        rt = rt or ResponseType.query.filter(
            db.func.lower(ResponseType.response_type_name) == name.lower()).first()
    if rt is None:
        rt = ResponseType(response_type_name=RESPONSE_TYPE_NAMES[0],
                          response_type_display_text=RESPONSE_TYPE_NAMES[0],
                          author=SEED_AUTHOR)
        db.session.add(rt)
    db.session.flush()

    concept = Concept.query.filter_by(guid=CONCEPT_GUID).first()
    if concept is None:
        concept = Concept(guid=CONCEPT_GUID, concept_display_text=CONCEPT_NAME,
                          author=SEED_AUTHOR)
        db.session.add(concept)
    concept.concept_name = CONCEPT_NAME
    concept.canonical_lib = lib.guid
    concept.canonical_refnumber = LOINC_CODE
    concept.response_type = rt.guid
    concept.max_length = MAX_LENGTH
    db.session.flush()
    return concept


def is_clinical_note(act) -> bool:
    """True when a measurement action asks for a Clinical Note."""
    if not isinstance(act, dict) or act.get('is_form') or act.get('is_diagnosis_review'):
        return False
    return any(isinstance(t, dict) and t.get('concept_guid') == CONCEPT_GUID
               for t in act.get('transactions') or [])


def validate_actions(actions) -> list[dict]:
    """Check every ``note_header`` and normalise it IN PLACE.

    Returns issues ``{"code", "message", "action_index"}`` (same shape as
    diagnosis_review.validate_actions). A header is trimmed; an absent or blank
    one becomes the default. On any other activity a header is refused by name
    rather than silently ignored.
    """
    issues: list[dict] = []
    if not isinstance(actions, list):
        return issues

    def refuse(idx, code, message):
        issues.append({'code': code, 'message': message, 'action_index': idx})

    for idx, act in enumerate(actions):
        if not isinstance(act, dict):
            continue
        label = f'"{act.get("title") or f"activity {idx + 1}"}"'
        header = act.get('note_header')
        if header is not None and not isinstance(header, str):
            refuse(idx, 'note_header_invalid', f'{label}: note_header must be text')
            continue
        header = (header or '').strip()
        if not is_clinical_note(act):
            if header:
                refuse(idx, 'note_header_without_note',
                       f'{label}: note_header is only allowed on an activity '
                       f'with the {CONCEPT_NAME} concept')
            continue
        if len(header) > HEADER_MAX_LENGTH:
            refuse(idx, 'note_header_too_long',
                   f'{label}: note_header is {len(header)} characters; '
                   f'at most {HEADER_MAX_LENGTH} are allowed')
            continue
        act['note_header'] = header or DEFAULT_HEADER
    return issues


def issue_messages(issues) -> list[str]:
    return [i['message'] for i in issues]


def fhir_code() -> dict:
    """The concept as a CodeableConcept: plan's own identity first, then LOINC."""
    return {'coding': [
        {'system': CONCEPT_SYSTEM, 'code': CONCEPT_GUID, 'display': CONCEPT_NAME},
        {'system': LOINC_SYSTEM, 'code': LOINC_CODE, 'display': LOINC_DISPLAY},
    ], 'text': CONCEPT_NAME}


def fhir_extension(act) -> dict:
    return {'url': HEADER_EXTENSION_URL,
            'valueString': act.get('note_header') or DEFAULT_HEADER}
