"""Pydantic v2 structural models for the frozen Draft 2020-12 contract.

Only JSON-tree structure is validated here. Domain and request-context checks
listed in docs/day1_contract_pending.md remain outside these models.
All fields, including nullable fields, are required.
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Literal

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field as PydanticField,
    StrictBool, StrictFloat, StrictInt, StrictStr, WithJsonSchema,
)


def _json_integer(value):
    # JSON Schema integer includes mathematically integral JSON numbers, e.g. 1.0.
    # Do not accept strings, bools or fractional numbers through coercion.
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return value


def _matches_pattern(pattern):
    def validate(value):
        # Use the same regex semantics as Draft202012Validator, including "$".
        if re.search(pattern, value) is None:
            raise ValueError("String does not match the formal contract pattern")
        return value

    return validate


JsonInteger = Annotated[StrictInt, BeforeValidator(_json_integer)]
JsonNumber = StrictInt | Annotated[StrictFloat, PydanticField(allow_inf_nan=False)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Id = Annotated[StrictStr, AfterValidator(_matches_pattern('^[A-Za-z0-9_-]{1,64}$')), WithJsonSchema({'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,64}$'})]

Section = Literal['name', 'ingredients', 'declarations', 'nutrition', 'other']

ReadStatus = Literal['readable', 'partial', 'missing']

Nutrient = Literal['energy', 'protein', 'fat', 'saturated_fat', 'carbohydrate', 'sugar', 'sodium', 'fiber', 'other']

Basis = Literal['per_100g', 'per_100ml', 'per_serving', 'unknown']

Mode = Literal['general', 'personal', 'family']

Task = Literal['analyze', 'compare', 'follow_up']

ResultStatus = Literal['complete', 'partial', 'needs_input']

ScreenStatus = Literal['detected', 'potential', 'not_detected', 'unknown']

class Sections(ContractModel):
    ingredients: ReadStatus
    declarations: ReadStatus
    nutrition: ReadStatus


class ProfileContext(ContractModel):
    profile_id: Id
    allergen_focus: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=20)]
    ingredient_focus: Annotated[list[Annotated[StrictStr, PydanticField(min_length=1, max_length=100)]], PydanticField(strict=True, min_length=0, max_length=20)]
    nutrition_focus: Annotated[list[Nutrient], PydanticField(strict=True, min_length=0, max_length=8)]


class Profile(ContractModel):
    profile_id: Id
    nickname: Annotated[StrictStr, PydanticField(min_length=1, max_length=40)]
    is_demo: StrictBool
    allergen_focus: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=20)]
    ingredient_focus: Annotated[list[Annotated[StrictStr, PydanticField(min_length=1, max_length=100)]], PydanticField(strict=True, min_length=0, max_length=20)]
    nutrition_focus: Annotated[list[Nutrient], PydanticField(strict=True, min_length=0, max_length=8)]


class Source(ContractModel):
    source_id: Id
    sha256: Annotated[StrictStr, AfterValidator(_matches_pattern('^[a-f0-9]{64}$')), WithJsonSchema({'type': 'string', 'pattern': '^[a-f0-9]{64}$'})]


class Observation(ContractModel):
    section: Literal['ingredients', 'declarations', 'nutrition']
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=200)]
    text: Annotated[StrictStr, PydanticField(min_length=1, max_length=1500)]
    source_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=6)]
    declaration_kind: Literal['contains', 'may_contain', 'other'] | None
    nutrient: Nutrient | None
    amount: Annotated[JsonNumber, PydanticField(ge=0)] | None
    unit: Annotated[StrictStr, PydanticField(min_length=1, max_length=24)] | None
    basis: Basis | None
    serving_amount: Annotated[JsonNumber, PydanticField(ge=0)] | None
    serving_unit: Literal['g', 'mL'] | None
    nrv_percent: Annotated[JsonNumber, PydanticField(ge=0)] | None


class Field(ContractModel):
    field_id: Id
    origin: Literal['image', 'user_edit']
    original_text: Annotated[StrictStr, PydanticField(min_length=1, max_length=1500)] | None
    observation: Observation


class Issue(ContractModel):
    section: Section
    code: Literal['missing', 'unclear', 'conflict', 'missing_unit', 'unsupported', 'other']
    message: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)]
    source_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=6)]


class VisionDraft(ContractModel):
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=200)] | None
    sections: Sections
    ingredients: Annotated[list[VisionIngredient], PydanticField(strict=True, min_length=0, max_length=300)]
    declarations: Annotated[list[VisionDeclaration], PydanticField(strict=True, min_length=0, max_length=300)]
    nutrition: Annotated[list[VisionNutrition], PydanticField(strict=True, min_length=0, max_length=300)]
    issues: Annotated[list[Issue], PydanticField(strict=True, min_length=0, max_length=50)]


class Label(ContractModel):
    product_id: Id
    revision: Annotated[JsonInteger, PydanticField(ge=1)]
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=200)] | None
    sections: Sections
    sources: Annotated[list[Source], PydanticField(strict=True, min_length=1, max_length=6)]
    fields: Annotated[list[Field], PydanticField(strict=True, min_length=0, max_length=300)]
    issues: Annotated[list[Issue], PydanticField(strict=True, min_length=0, max_length=50)]


class LabelVersion(ContractModel):
    product_id: Id
    revision: Annotated[JsonInteger, PydanticField(ge=1)]


class Usage(ContractModel):
    input_tokens: Annotated[JsonInteger, PydanticField(ge=0)] | None
    output_tokens: Annotated[JsonInteger, PydanticField(ge=0)] | None
    cost: Annotated[JsonNumber, PydanticField(ge=0)] | None
    currency: Literal['CNY', 'USD'] | None
    cost_kind: Literal['reported', 'estimated', 'unavailable']


class TraceEvent(ContractModel):
    event_id: Id
    kind: Literal['route', 'model', 'tool', 'verify', 'fallback', 'reuse']
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=100)]
    origin: Literal['program', 'model', 'fallback']
    status: Literal['ok', 'skipped', 'error']
    duration_ms: Annotated[JsonInteger, PydanticField(ge=0)]
    model: Annotated[StrictStr, PydanticField(min_length=1, max_length=160)] | None
    usage: Usage | None
    detail: Annotated[StrictStr, PydanticField(min_length=1, max_length=300)] | None


class ParseResponse(ContractModel):
    request_id: Id
    status: ResultStatus
    label: Label
    trace: Annotated[list[TraceEvent], PydanticField(strict=True, min_length=0, max_length=100)]


class Message(ContractModel):
    role: Literal['user', 'assistant']
    content: Annotated[StrictStr, PydanticField(min_length=1, max_length=2000)]


class AnalyzeRequest(ContractModel):
    request_id: Id
    task: Task
    mode: Mode
    labels: Annotated[list[Label], PydanticField(strict=True, min_length=1, max_length=2)]
    profiles: Annotated[list[ProfileContext], PydanticField(strict=True, min_length=0, max_length=5)]
    question: Annotated[StrictStr, PydanticField(min_length=1, max_length=800)] | None
    messages: Annotated[list[Message], PydanticField(strict=True, min_length=0, max_length=6)]


class EvidenceRef(ContractModel):
    product_id: Id
    field_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=300)]
    rule_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=30)]


class Claim(ContractModel):
    text: Annotated[StrictStr, PydanticField(min_length=1, max_length=800)]
    evidence: Annotated[list[EvidenceRef], PydanticField(strict=True, min_length=1, max_length=10)]


class IngredientNote(ContractModel):
    field_id: Id
    kind: Literal['fact', 'declaration', 'explanation']
    text: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)]
    rule_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=30)]


class NutritionValue(ContractModel):
    field_id: Id
    nutrient: Nutrient
    value: Annotated[JsonNumber, PydanticField(ge=0)] | None
    unit: Annotated[StrictStr, PydanticField(min_length=1, max_length=24)] | None
    basis: Basis
    value_status: Literal['available', 'unavailable']
    reference_note: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)] | None
    rule_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=30)]


class ProductReport(ContractModel):
    product_id: Id
    ingredient_notes: Annotated[list[IngredientNote], PydanticField(strict=True, min_length=0, max_length=300)]
    nutrition_values: Annotated[list[NutritionValue], PydanticField(strict=True, min_length=0, max_length=300)]


class ScreeningItem(ContractModel):
    focus_type: Literal['allergen', 'ingredient']
    focus_value: Annotated[StrictStr, PydanticField(min_length=1, max_length=100)]
    status: ScreenStatus
    field_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=300)]
    rule_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=30)]
    explanation: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)]


class ProfileReport(ContractModel):
    product_id: Id
    profile_id: Id
    screening: Annotated[list[ScreeningItem], PydanticField(strict=True, min_length=0, max_length=40)]
    nutrition_field_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=300)]


class Difference(ContractModel):
    nutrient: Nutrient
    field_a_id: Id | None
    field_b_id: Id | None
    basis: Basis
    unit: Annotated[StrictStr, PydanticField(min_length=1, max_length=24)] | None
    value_a: Annotated[JsonNumber, PydanticField(ge=0)] | None
    value_b: Annotated[JsonNumber, PydanticField(ge=0)] | None
    delta_b_minus_a: JsonNumber | None
    status: Literal['comparable', 'unavailable']
    note: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)] | None


class MemberSummary(ContractModel):
    profile_id: Id
    claims: Annotated[list[Claim], PydanticField(strict=True, min_length=0, max_length=10)]


class Comparison(ContractModel):
    product_a_id: Id
    product_b_id: Id
    differences: Annotated[list[Difference], PydanticField(strict=True, min_length=0, max_length=30)]
    claims: Annotated[list[Claim], PydanticField(strict=True, min_length=0, max_length=20)]
    member_summaries: Annotated[list[MemberSummary], PydanticField(strict=True, min_length=0, max_length=5)]


class Clarification(ContractModel):
    product_id: Id
    section: Section
    question: Annotated[StrictStr, PydanticField(min_length=1, max_length=300)]


class GenerationDraft(ContractModel):
    claims: Annotated[list[Claim], PydanticField(strict=True, min_length=0, max_length=20)]
    clarifications: Annotated[list[Clarification], PydanticField(strict=True, min_length=0, max_length=20)]


class AnalysisResult(ContractModel):
    request_id: Id
    status: ResultStatus
    task: Task
    mode: Mode
    label_versions: Annotated[list[LabelVersion], PydanticField(strict=True, min_length=1, max_length=2)]
    product_reports: Annotated[list[ProductReport], PydanticField(strict=True, min_length=0, max_length=2)]
    profile_reports: Annotated[list[ProfileReport], PydanticField(strict=True, min_length=0, max_length=10)]
    comparison: Comparison | None
    claims: Annotated[list[Claim], PydanticField(strict=True, min_length=0, max_length=20)]
    clarifications: Annotated[list[Clarification], PydanticField(strict=True, min_length=0, max_length=20)]
    notice: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)]
    trace: Annotated[list[TraceEvent], PydanticField(strict=True, min_length=0, max_length=100)]


class Error(ContractModel):
    request_id: Id | None
    code: Literal['invalid_input', 'too_large', 'rate_limited', 'provider_unavailable', 'timeout', 'schema_error', 'not_found', 'internal_error']
    message: Annotated[StrictStr, PydanticField(min_length=1, max_length=500)]
    retryable: StrictBool


class LookupArgs(ContractModel):
    product_id: Id
    query: Annotated[StrictStr, PydanticField(min_length=1, max_length=100)] | None


class NormalizeArgs(ContractModel):
    product_id: Id


class ScreenArgs(ContractModel):
    product_id: Id
    profile_id: Id


class CompareArgs(ContractModel):
    product_a_id: Id
    product_b_id: Id
    profile_id: Id | None


class FocusOption(ContractModel):
    id: Id
    label: Annotated[StrictStr, PydanticField(min_length=1, max_length=100)]


class ExampleProduct(ContractModel):
    slot: Literal['A', 'B']
    image_paths: Annotated[list[Annotated[StrictStr, PydanticField(min_length=1, max_length=300)]], PydanticField(strict=True, min_length=1, max_length=3)]


class Example(ContractModel):
    example_id: Id
    title: Annotated[StrictStr, PydanticField(min_length=1, max_length=100)]
    products: Annotated[list[ExampleProduct], PydanticField(strict=True, min_length=1, max_length=2)]


class Catalog(ContractModel):
    allergen_options: Annotated[list[FocusOption], PydanticField(strict=True, min_length=0, max_length=100)]
    nutrition_options: Annotated[list[FocusOption], PydanticField(strict=True, min_length=0, max_length=20)]
    demo_profiles: Annotated[list[Profile], PydanticField(strict=True, min_length=3, max_length=3)]
    examples: Annotated[list[Example], PydanticField(strict=True, min_length=0, max_length=3)]


class VisionIngredient(ContractModel):
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=200)]
    text: Annotated[StrictStr, PydanticField(min_length=1, max_length=1500)]
    source_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=6)]


class VisionDeclaration(ContractModel):
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=200)]
    text: Annotated[StrictStr, PydanticField(min_length=1, max_length=1500)]
    source_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=6)]
    declaration_kind: Literal['contains', 'may_contain', 'other']


class VisionNutrition(ContractModel):
    name: Annotated[StrictStr, PydanticField(min_length=1, max_length=200)]
    text: Annotated[StrictStr, PydanticField(min_length=1, max_length=1500)]
    source_ids: Annotated[list[Id], PydanticField(strict=True, min_length=0, max_length=6)]
    nutrient: Nutrient | None
    amount: Annotated[JsonNumber, PydanticField(ge=0)] | None
    unit: Annotated[StrictStr, PydanticField(min_length=1, max_length=24)] | None
    basis: Basis | None
    serving_amount: Annotated[JsonNumber, PydanticField(ge=0)] | None
    serving_unit: Literal['g', 'mL'] | None
    nrv_percent: Annotated[JsonNumber, PydanticField(ge=0)] | None


CONTRACT_TYPES = {
    'Id': Id,
    'Section': Section,
    'ReadStatus': ReadStatus,
    'Sections': Sections,
    'Nutrient': Nutrient,
    'Basis': Basis,
    'Mode': Mode,
    'Task': Task,
    'ResultStatus': ResultStatus,
    'ScreenStatus': ScreenStatus,
    'ProfileContext': ProfileContext,
    'Profile': Profile,
    'Source': Source,
    'Observation': Observation,
    'Field': Field,
    'Issue': Issue,
    'VisionDraft': VisionDraft,
    'Label': Label,
    'LabelVersion': LabelVersion,
    'Usage': Usage,
    'TraceEvent': TraceEvent,
    'ParseResponse': ParseResponse,
    'Message': Message,
    'AnalyzeRequest': AnalyzeRequest,
    'EvidenceRef': EvidenceRef,
    'Claim': Claim,
    'IngredientNote': IngredientNote,
    'NutritionValue': NutritionValue,
    'ProductReport': ProductReport,
    'ScreeningItem': ScreeningItem,
    'ProfileReport': ProfileReport,
    'Difference': Difference,
    'MemberSummary': MemberSummary,
    'Comparison': Comparison,
    'Clarification': Clarification,
    'GenerationDraft': GenerationDraft,
    'AnalysisResult': AnalysisResult,
    'Error': Error,
    'LookupArgs': LookupArgs,
    'NormalizeArgs': NormalizeArgs,
    'ScreenArgs': ScreenArgs,
    'CompareArgs': CompareArgs,
    'FocusOption': FocusOption,
    'ExampleProduct': ExampleProduct,
    'Example': Example,
    'Catalog': Catalog,
    'VisionIngredient': VisionIngredient,
    'VisionDeclaration': VisionDeclaration,
    'VisionNutrition': VisionNutrition,
}

for _contract_type in CONTRACT_TYPES.values():
    if isinstance(_contract_type, type) and issubclass(_contract_type, ContractModel):
        _contract_type.model_rebuild()
