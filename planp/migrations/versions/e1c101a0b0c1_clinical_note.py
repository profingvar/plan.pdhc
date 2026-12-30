"""T-0011: Clinical Note -- concept, max_length, scheduled note_header.

Revision ID: e1c101a0b0c1
Revises: a7b8c9d0e1f2
Create Date: 2026-12-30

Additive only: two nullable columns and one canonical concept.

  * concepts.max_length      longest answer a text concept accepts; NULL = no limit
  * activities.note_header   heading of a scheduled Clinical Note; NULL elsewhere
  * the concept 00000000-0000-4000-8000-00000000c101, plus its `loinc` library
    where this database has none. The response type is the existing `Free text`
    (else `Text`), used as it is; `Free text` is created only where neither exists

Idempotent on the guid. Same rows as app/services/clinical_note.ensure_concept,
written as SQL because a migration must not follow later changes to the app.
"""
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = 'e1c101a0b0c1'
down_revision = 'a7b8c9d0e1f2'
branch_labels = None
depends_on = None

CONCEPT_GUID = '00000000-0000-4000-8000-00000000c101'
AUTHOR = 'system (T-0011)'


def _guid_or_insert(bind, select, insert, **values):
    found = bind.execute(sa.text(select)).scalar()
    if found:
        return found
    guid = str(uuid.uuid4())
    bind.execute(sa.text(insert), {'guid': guid, 'author': AUTHOR,
                                   'now': datetime.now(timezone.utc), **values})
    return guid


def seed(bind):
    lib = _guid_or_insert(
        bind,
        "SELECT guid FROM canonical_libs WHERE lower(canonical_lib_name) = 'loinc'",
        "INSERT INTO canonical_libs (guid, canonical_lib_name, canonical_lib_display_text, "
        "canonical_lib_url, author, vers_number, date_created, date_valid) "
        "VALUES (:guid, 'loinc', 'LOINC', :url, :author, 1, :now, :now)",
        url='http://loinc.org')
    rt = _guid_or_insert(
        bind,
        "SELECT guid FROM response_types WHERE lower(response_type_name) IN ('free text', 'text') "
        "ORDER BY CASE lower(response_type_name) WHEN 'free text' THEN 0 ELSE 1 END, id LIMIT 1",
        "INSERT INTO response_types (guid, response_type_name, response_type_display_text, "
        "author, vers_number, date_created, date_valid) "
        "VALUES (:guid, 'Free text', 'Free text', :author, 1, :now, :now)")
    fixed = {'guid': CONCEPT_GUID, 'lib': lib, 'rt': rt}
    updated = bind.execute(sa.text(
        "UPDATE concepts SET concept_name = 'Clinical Note', canonical_lib = :lib, "
        "canonical_refnumber = '34109-9', response_type = :rt, max_length = 1024 "
        "WHERE guid = :guid"), fixed)
    if updated.rowcount == 0:
        bind.execute(sa.text(
            "INSERT INTO concepts (guid, canonical_lib, canonical_refnumber, concept_name, "
            "concept_display_text, status, response_type, max_length, no_of_values_connected, "
            "author, vers_number, date_created, date_valid, archived) "
            "VALUES (:guid, :lib, '34109-9', 'Clinical Note', 'Clinical Note', 'draft', :rt, "
            "1024, 0, :author, 1, :now, :now, false)"),
            {**fixed, 'author': AUTHOR, 'now': datetime.now(timezone.utc)})


def upgrade():
    op.add_column('concepts', sa.Column('max_length', sa.Integer(), nullable=True))
    op.add_column('activities', sa.Column('note_header', sa.String(120), nullable=True))
    seed(op.get_bind())


def downgrade():
    # The concept stays: plans and stored notes may refer to it, and it is an
    # ordinary concept row without the two columns. Its library and response
    # type stay too, whether or not upgrade() created them: other concepts may
    # use them.
    op.drop_column('activities', 'note_header')
    op.drop_column('concepts', 'max_length')
