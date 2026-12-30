"""T-0023: the six derived Clinical Note concepts (note extract).

Revision ID: e2c201a0b0c2
Revises: e1c101a0b0c1
Create Date: 2026-12-30

Rows only, no schema change:

  * concepts ...c201 - ...c204   Boolean
  * concepts ...c205, ...c206    Single choice, each with its value set and values

The response types are the existing `Boolean` and `Single choice` rows, used as
they are; one is created only where this database has none. The same goes for
the `local` library.

Idempotent on the guid. Same rows as app/services/note_extract.ensure_concepts,
written as SQL because a migration must not follow later changes to the app.
"""
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = 'e2c201a0b0c2'
down_revision = 'e1c101a0b0c1'
branch_labels = None
depends_on = None

AUTHOR = 'system (T-0023)'
PREFIX = '00000000-0000-4000-8000-00000000'

#: (concept, name, response type, value set, ((value, code), ...))
CONCEPTS = (
    ('c201', 'Note: Symptom Worsening', 'Boolean', None, ()),
    ('c202', 'Note: Medication Adherence Issue', 'Boolean', None, ()),
    ('c203', 'Note: Follow-up Requested', 'Boolean', None, ()),
    ('c204', 'Note: Red Flag Mentioned', 'Boolean', None, ()),
    ('c205', 'Note: Length Bucket', 'Single choice', 'c250',
     (('c251', 'short'), ('c252', 'medium'), ('c253', 'long'))),
    ('c206', 'Note: Origin Type', 'Single choice', 'c260',
     (('c261', 'scheduled'), ('c262', 'spontaneous'))),
)


def _local_lib(bind, common):
    found = bind.execute(sa.text(
        "SELECT guid FROM canonical_libs WHERE lower(canonical_lib_name) = 'local' "
        "ORDER BY id LIMIT 1")).scalar()
    if found:
        return found
    guid = str(uuid.uuid4())
    bind.execute(sa.text(
        "INSERT INTO canonical_libs (guid, canonical_lib_name, canonical_lib_display_text, "
        "canonical_lib_url, whole_system_answer_space, author, vers_number, date_created, "
        "date_valid) VALUES (:guid, 'local', 'Local (no canonical vocabulary)', "
        "'https://plan.pdhc.se/fhir/CodeSystem/plan-pdhc-local', false, :author, 1, :now, :now)"),
        {**common, 'guid': guid})
    return guid


def _response_type(bind, common, name):
    found = bind.execute(sa.text(
        "SELECT guid FROM response_types WHERE lower(response_type_name) = :name "
        "ORDER BY id LIMIT 1"), {'name': name.lower()}).scalar()
    if found:
        return found
    guid = str(uuid.uuid4())
    bind.execute(sa.text(
        "INSERT INTO response_types (guid, response_type_name, response_type_display_text, "
        "author, vers_number, date_created, date_valid) "
        "VALUES (:guid, :name, :name, :author, 1, :now, :now)"),
        {**common, 'guid': guid, 'name': name})
    return guid


def _upsert(bind, update, insert, params):
    if bind.execute(sa.text(update), params).rowcount == 0:
        bind.execute(sa.text(insert), params)


def seed(bind):
    common = {'author': AUTHOR, 'now': datetime.now(timezone.utc)}
    lib = _local_lib(bind, common)
    for suffix, name, rt_name, vs_suffix, values in CONCEPTS:
        rt = _response_type(bind, common, rt_name)
        vs = PREFIX + vs_suffix if vs_suffix else None
        if vs:
            _upsert(
                bind,
                "UPDATE valuesets SET valueset_name = :name WHERE guid = :guid",
                "INSERT INTO valuesets (guid, canonical_lib, valueset_name, "
                "valueset_display_text, author, vers_number, date_created, date_valid) "
                "VALUES (:guid, :lib, :name, :name, :author, 1, :now, :now)",
                {**common, 'guid': vs, 'lib': lib, 'name': name})
        for order, (value_suffix, code) in enumerate(values, start=1):
            value = PREFIX + value_suffix
            _upsert(
                bind,
                "UPDATE values_catalog SET value_name = :code, canonical_refnumber = :code "
                "WHERE guid = :guid",
                "INSERT INTO values_catalog (guid, canonical_lib, canonical_refnumber, "
                "value_name, value_display_text, author, vers_number, date_created, date_valid) "
                "VALUES (:guid, :lib, :code, :code, :code, :author, 1, :now, :now)",
                {**common, 'guid': value, 'lib': lib, 'code': code})
            _upsert(
                bind,
                "UPDATE valueset_values SET sort_order = :n "
                "WHERE valueset_guid = :vs AND value_guid = :value",
                "INSERT INTO valueset_values (valueset_guid, value_guid, sort_order) "
                "VALUES (:vs, :value, :n)",
                {'vs': vs, 'value': value, 'n': order})
        _upsert(
            bind,
            "UPDATE concepts SET concept_name = :name, response_type = :rt, valueset = :vs, "
            "no_of_values_connected = :n WHERE guid = :guid",
            "INSERT INTO concepts (guid, canonical_lib, concept_name, concept_display_text, "
            "status, response_type, valueset, no_of_values_connected, author, vers_number, "
            "date_created, date_valid, archived) "
            "VALUES (:guid, :lib, :name, :name, 'draft', :rt, :vs, :n, :author, 1, :now, :now, "
            "false)",
            {**common, 'guid': PREFIX + suffix, 'lib': lib, 'name': name, 'rt': rt, 'vs': vs,
             'n': len(values)})


def _referenced(bind, table, guid):
    """True when any foreign key in the database points at table.guid = guid."""
    inspector = sa.inspect(bind)
    for other in inspector.get_table_names():
        for fk in inspector.get_foreign_keys(other):
            if fk['referred_table'] != table or fk['referred_columns'] != ['guid']:
                continue
            column = sa.column(fk['constrained_columns'][0])
            if bind.execute(sa.select(sa.literal(1)).select_from(sa.table(other, column))
                            .where(column == guid).limit(1)).first():
                return True
    return False


def _delete_ours(bind, table, guid):
    if _referenced(bind, table, guid):
        return
    t = sa.table(table, sa.column('guid'), sa.column('author'))
    bind.execute(sa.delete(t).where(t.c.guid == guid, t.c.author == AUTHOR))


def upgrade():
    seed(op.get_bind())


def downgrade():
    # Removes what upgrade() created and nothing else: a row by another author,
    # or one something still refers to, stays. The guids are fixed, so a later
    # upgrade restores the same identities. The `local` library and the
    # response types stay: other concepts may use them.
    bind = op.get_bind()
    for suffix, _name, _rt, vs_suffix, values in CONCEPTS:
        _delete_ours(bind, 'concepts', PREFIX + suffix)
        if not vs_suffix:
            continue
        vs = PREFIX + vs_suffix
        in_use = bind.execute(sa.text("SELECT 1 FROM concepts WHERE valueset = :vs LIMIT 1"),
                              {'vs': vs}).first()
        if in_use:
            continue
        for value_suffix, _code in values:
            bind.execute(sa.text("DELETE FROM valueset_values "
                                 "WHERE valueset_guid = :vs AND value_guid = :value"),
                         {'vs': vs, 'value': PREFIX + value_suffix})
            _delete_ours(bind, 'values_catalog', PREFIX + value_suffix)
        _delete_ours(bind, 'valuesets', vs)
