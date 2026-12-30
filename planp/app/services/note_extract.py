"""Derived Clinical Note concepts: what cdr1's note extractor may state (T-0023).

The free text of a Clinical Note never leaves cdr1. A deterministic extractor
there derives coded Observations from it, and those are mirrored for analysis.
cdr, mirror, dashboard and analyse key on the SAME guids, so they are constants
here and never generated.

plan owns only the vocabulary: four Boolean concepts, and two Single choice
concepts with a closed value set each. Nobody is asked these; they are not meant
to be scheduled.
"""
from __future__ import annotations

from typing import NamedTuple

from app import db
from app.models.concept_models import (
    Concept, ResponseType, ValueCatalog, ValueSet, ValueSetValue,
)
from app.services.canonical_libs import ensure_local_lib

BOOLEAN = 'Boolean'
SINGLE_CHOICE = 'Single choice'

SYMPTOM_WORSENING_GUID = '00000000-0000-4000-8000-00000000c201'
MEDICATION_ADHERENCE_ISSUE_GUID = '00000000-0000-4000-8000-00000000c202'
FOLLOW_UP_REQUESTED_GUID = '00000000-0000-4000-8000-00000000c203'
RED_FLAG_MENTIONED_GUID = '00000000-0000-4000-8000-00000000c204'
LENGTH_BUCKET_GUID = '00000000-0000-4000-8000-00000000c205'
ORIGIN_TYPE_GUID = '00000000-0000-4000-8000-00000000c206'

SEED_AUTHOR = 'system (T-0023)'


class DerivedConcept(NamedTuple):
    guid: str
    name: str
    response_type: str
    valueset_guid: str | None = None
    #: (value guid, code) in display order; the code is also the value's name
    values: tuple[tuple[str, str], ...] = ()


CONCEPTS = (
    DerivedConcept(SYMPTOM_WORSENING_GUID, 'Note: Symptom Worsening', BOOLEAN),
    DerivedConcept(MEDICATION_ADHERENCE_ISSUE_GUID, 'Note: Medication Adherence Issue', BOOLEAN),
    DerivedConcept(FOLLOW_UP_REQUESTED_GUID, 'Note: Follow-up Requested', BOOLEAN),
    DerivedConcept(RED_FLAG_MENTIONED_GUID, 'Note: Red Flag Mentioned', BOOLEAN),
    DerivedConcept(LENGTH_BUCKET_GUID, 'Note: Length Bucket', SINGLE_CHOICE,
                   '00000000-0000-4000-8000-00000000c250', (
                       ('00000000-0000-4000-8000-00000000c251', 'short'),
                       ('00000000-0000-4000-8000-00000000c252', 'medium'),
                       ('00000000-0000-4000-8000-00000000c253', 'long'))),
    DerivedConcept(ORIGIN_TYPE_GUID, 'Note: Origin Type', SINGLE_CHOICE,
                   '00000000-0000-4000-8000-00000000c260', (
                       ('00000000-0000-4000-8000-00000000c261', 'scheduled'),
                       ('00000000-0000-4000-8000-00000000c262', 'spontaneous'))),
)
CONCEPT_GUIDS = frozenset(c.guid for c in CONCEPTS)


def _response_type(name: str) -> ResponseType:
    """The existing row, whatever its letter case; created only where none is."""
    rt = (ResponseType.query
          .filter(db.func.lower(ResponseType.response_type_name) == name.lower())
          .order_by(ResponseType.id).first())
    if rt is None:
        rt = ResponseType(response_type_name=name, response_type_display_text=name,
                          author=SEED_AUTHOR)
        db.session.add(rt)
        db.session.flush()
    return rt


def _row(model, guid: str, **new):
    """The row with this guid, created with ``new`` if absent."""
    row = model.query.filter_by(guid=guid).first()
    if row is None:
        row = model(guid=guid, author=SEED_AUTHOR, **new)
        db.session.add(row)
    return row


def ensure_concepts() -> list[Concept]:
    """The six concept rows, created or repaired. Idempotent; no commit.

    Matched on guid alone. Only what the shared contract fixes is repaired
    (name, response type, value set, codes and their order); display texts,
    explanations and a terminology binding somebody added are kept. The
    migration e2c201a0b0c2 does the same in SQL;
    tests/test_note_extract_t0023.py holds the two together.
    """
    lib = ensure_local_lib(author=SEED_AUTHOR).guid
    rows = []
    for spec in CONCEPTS:
        rt = _response_type(spec.response_type)
        if spec.valueset_guid:
            vs = _row(ValueSet, spec.valueset_guid, canonical_lib=lib,
                      valueset_display_text=spec.name)
            vs.valueset_name = spec.name
            db.session.flush()
            for order, (value_guid, code) in enumerate(spec.values, start=1):
                value = _row(ValueCatalog, value_guid, canonical_lib=lib,
                             value_display_text=code)
                value.value_name = value.canonical_refnumber = code
                db.session.flush()
                key = {'valueset_guid': vs.guid, 'value_guid': value_guid}
                link = ValueSetValue.query.filter_by(**key).first()
                if link is None:
                    link = ValueSetValue(**key)
                    db.session.add(link)
                link.sort_order = order
        concept = _row(Concept, spec.guid, canonical_lib=lib,
                       concept_display_text=spec.name)
        concept.concept_name = spec.name
        concept.response_type = rt.guid
        concept.valueset = spec.valueset_guid
        concept.no_of_values_connected = len(spec.values)
        db.session.flush()
        rows.append(concept)
    return rows
