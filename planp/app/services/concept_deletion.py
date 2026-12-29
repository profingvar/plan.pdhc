"""Delete concepts from the web UI without orphaning authored content.

A concept used by a PlanDefinition or form definition is refused: the
database rejects some of these references (foreign keys on goals and
transactions) and silently accepts others (form items, builder JSON).
"""
from __future__ import annotations

from app import db
from app.models.activity_models import PlanDefinitionGoal, Transaction
from app.models.concept_models import ConceptCategoryLink, ConceptSubsetLink
from app.models.fhir_models import PlanDefinition
from app.models.forms_models import FormDefinitionItem


def in_use(guids) -> set[str]:
    """The subset of `guids` that authored content still refers to."""
    guids = set(guids)
    used = set()
    for model in (Transaction, PlanDefinitionGoal, FormDefinitionItem):
        used.update(g for (g,) in db.session.query(model.concept_guid)
                    .filter(model.concept_guid.in_(guids)))
    for goal, action in db.session.query(PlanDefinition.goal, PlanDefinition.action):
        text = f'{goal or ""}{action or ""}'
        used.update(g for g in guids if g in text)
    return used


def delete(concepts) -> tuple[list, list]:
    """Delete every concept not in use. Returns (deleted, refused).
    Caller commits."""
    used = in_use([c.guid for c in concepts])
    deleted, refused = [], []
    for c in concepts:
        if c.guid in used:
            refused.append(c)
            continue
        for link in (ConceptCategoryLink, ConceptSubsetLink):
            link.query.filter_by(concept_guid=c.guid).delete(synchronize_session=False)
        db.session.delete(c)
        deleted.append(c)
    return deleted, refused
