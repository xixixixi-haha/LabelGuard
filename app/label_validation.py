"""Request-local domain checks; formal structural models remain unchanged."""

import json
from uuid import uuid4

from app.contracts import Label, Observation


class DomainError(ValueError):
    """An input fails a domain invariant (never contains user/provider text)."""


def new_id(prefix, occupied=()):
    while True:
        value = prefix + uuid4().hex
        if value not in occupied:
            return value


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise DomainError("Duplicate JSON key")
            result[key] = value
        return result

    def constant(_):
        raise DomainError("Non-JSON number")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


NUTRITION_KEYS = (
    "nutrient", "amount", "unit", "basis", "serving_amount", "serving_unit", "nrv_percent",
)


def validate_observation(observation: Observation):
    if observation.section != "nutrition":
        if any(getattr(observation, key) is not None for key in NUTRITION_KEYS):
            raise DomainError("Non-nutrition field has nutrition attributes")
        if (observation.section == "ingredients") != (observation.declaration_kind is None):
            raise DomainError("Invalid declaration attributes")
    else:
        if observation.nutrient is None or observation.basis is None or observation.declaration_kind is not None:
            raise DomainError("Invalid nutrition attributes")


def validate_refs(refs, allowed, required=False):
    if len(set(refs)) != len(refs) or not set(refs) <= allowed or (required and not refs):
        raise DomainError("Invalid source references")


def validate_label(value, product_id=None):
    # Revalidate even model instances: callers may have used model_copy(update=...).
    label = Label.model_validate(value.model_dump() if isinstance(value, Label) else value)
    if product_id is not None and label.product_id != product_id:
        raise DomainError("Product mismatch")
    source_ids = {source.source_id for source in label.sources}
    if len(source_ids) != len(label.sources) or len({s.sha256 for s in label.sources}) != len(label.sources):
        raise DomainError("Duplicate source ID or hash")
    if len({field.field_id for field in label.fields}) != len(label.fields):
        raise DomainError("Duplicate field ID")
    for field in label.fields:
        validate_observation(field.observation)
        validate_refs(field.observation.source_ids, source_ids, field.origin == "image")
    for issue in label.issues:
        validate_refs(issue.source_ids, source_ids)
    return label
