"""Load and query the frozen, local knowledge data used by LabelGuard."""

from collections import defaultdict
from collections.abc import Mapping
from datetime import date
import json
from pathlib import Path
import re
from types import MappingProxyType
from unicodedata import normalize
from urllib.parse import urlsplit

from app.contracts import FocusOption


DATA_DIR = Path(__file__).resolve().parents[1] / "data"
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
TERM_KINDS = {"allergen_class", "alias"}
RULE_KINDS = TERM_KINDS | {"nrv", "threshold", "project_policy"}
UNITS = {"g", "mg", "kJ"}


class KnowledgeLoadError(RuntimeError):
    """One of the local knowledge files could not be read or validated."""


class UnknownKnowledgeId(KeyError):
    """The requested rule, source or focus category ID is absent."""


def normalize_term(term: str) -> str:
    return normalize("NFKC", term).casefold().strip()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        _require(key not in value, "duplicate JSON property")
        value[key] = item
    return value


def _reject_constant(_):
    raise ValueError("non-JSON numeric constant")


def _index(items, key, *, allow_empty=False):
    _require(isinstance(items, list) and (items or allow_empty), f"missing {key} records")
    index = {}
    for item in items:
        _require(isinstance(item, dict), f"invalid {key} record")
        identifier = item[key]
        _require(isinstance(identifier, str) and ID_PATTERN.fullmatch(identifier), f"invalid {key}")
        _require(identifier not in index, f"duplicate {key}")
        index[identifier] = item
    return index


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _strings(values, *, allow_empty=False):
    return (
        isinstance(values, list)
        and (bool(values) or allow_empty)
        and all(_text(value) for value in values)
        and len(set(values)) == len(values)
    )


def _validate_source(source):
    _require(all(_text(source[key]) for key in ("title", "url", "locator", "checked_at")), "invalid source metadata")
    url = urlsplit(source["url"])
    _require(url.scheme == "https" and url.hostname and not url.username and not url.password, "invalid source URL")
    checked = source["checked_at"]
    _require(date.fromisoformat(checked).isoformat() == checked, "invalid checked_at")


def _validate_threshold(rule, unit):
    limits = _index(rule["limits"], "basis")
    _require({"per_100g", "per_100ml"} <= limits.keys() <= {"per_100g", "per_100ml", "per_420kj"}, "invalid threshold bases")
    for basis, limit in limits.items():
        value = limit["value"]
        percent = limit["nrv_percent"]
        _require(isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value), "invalid threshold value")
        _require(limit["operator"] in {"lte", "gte"} and limit["unit"] == unit, "invalid threshold operator or unit")
        _require(percent is None or (type(percent) is int and percent > 0), "invalid threshold NRV percent")
        _require(basis != "per_420kj" or (unit == "g" and percent is not None), "invalid energy alternative")


def _validate_policy(rule, allergens):
    strategy = rule["strategy"]
    _require(_text(strategy) and rule["rule_id"] == "LG_" + strategy.upper(), "invalid project strategy")
    if strategy.startswith("read_"):
        approved = {
            "read_energy": ["S_28050", "S_CAL"], "read_fat": ["S_FAT"],
            "read_saturated": ["S_FAT"], "read_palm": ["S_PALM"],
            "read_msg": ["S_MSG", "S_FLAVOR"], "read_sucrose": ["S_SUCROSE", "S_28050"],
            "read_lactose": ["S_MILK", "S_LACTOSE"],
        }
        _require(approved.get(strategy) == rule["source_ids"] and len(rule["conditions"]) == 2,
                 "invalid reading policy")
    elif strategy == "energy_split":
        _require(rule["factors"] == {"carbohydrate": 17, "fat": 37, "protein": 17}
                 and rule["source_ids"] == ["S_FACTORS", "S_CARBS", "S_FAT"], "invalid energy policy")
    elif strategy == "match":
        _require(rule["normalization"] == ["NFKC", "casefold", "trim"], "invalid match normalization")
    elif strategy == "ambiguity":
        entries = rule["entries"]
        _require(isinstance(entries, list) and entries, "missing ambiguity entries")
        seen = set()
        for entry in entries:
            _require(_strings(entry["terms"]) and _text(entry["condition"]), "invalid ambiguity entry")
            terms = {normalize_term(term) for term in entry["terms"]}
            _require(len(terms) == len(entry["terms"]) and not terms & seen, "duplicate ambiguity term")
            seen.update(terms)
            focuses = entry["focus_ids"]
            _require(_strings(focuses, allow_empty=True) and set(focuses) <= allergens.keys(), "invalid ambiguity focus")
            expected_scope = "listed_categories" if focuses else "all_selected_allergens"
            _require(entry["scope"] == expected_scope, "invalid ambiguity scope")
    elif strategy in ("detected", "potential", "unknown", "not_detected"):
        priority = ("detected", "potential", "unknown", "not_detected").index(strategy) + 1
        _require(rule["status"] == strategy and type(rule["priority"]) is int and rule["priority"] == priority, "invalid screening policy")
    elif strategy == "normalize":
        _require(rule["mass_mg_per_g"] == 1000 and rule["energy_unit"] == "kJ" and rule["reference_quantity"] == 100,
                 "invalid normalization parameters")
    elif strategy == "compare":
        _require(rule["delta_order"] == ["B", "A"], "invalid comparison order")
    else:
        _require(strategy == "coverage", "unknown project strategy")


def _validate_rules(rules, sources, allergens, nutrients):
    classes, nrv_units = set(), {}
    for rule in rules.values():
        kind, refs = rule["kind"], rule["source_ids"]
        _require(kind in RULE_KINDS, "invalid rule kind")
        _require(_strings(refs, allow_empty=kind == "project_policy") and set(refs) <= sources.keys(), "invalid source reference")
        _require(_text(rule["locator"]) and _strings(rule["conditions"]), "missing rule conditions or locator")
        if kind in TERM_KINDS:
            focus = rule["focus_id"]
            terms = rule["terms"]
            _require(focus in allergens and _strings(terms), "invalid term rule")
            _require(len({normalize_term(term) for term in terms}) == len(terms), "duplicate normalized term")
            if kind == "allergen_class":
                _require(focus not in classes, "duplicate allergen category rule")
                classes.add(focus)
            else:
                _require(_text(rule["explanation"]), "missing alias explanation")
        elif kind == "nrv":
            nutrient, unit, value, reference = (
                rule[key] for key in ("nutrient", "unit", "value", "reference_kind")
            )
            _require(nutrient in nutrients and nutrient not in nrv_units and unit in UNITS, "invalid NRV nutrient or unit")
            if reference == "not_defined":
                _require(value is None, "undefined NRV has a value")
            else:
                _require(reference in {"upper_bound", "reference"} and type(value) is int and value > 0, "invalid NRV reference")
            nrv_units[nutrient] = unit
        elif kind == "project_policy":
            _validate_policy(rule, allergens)
    _require(classes == allergens.keys() and nrv_units.keys() == nutrients.keys(), "option without an associated rule")
    for rule in rules.values():
        if rule["kind"] == "threshold":
            _require(_text(rule["label"]), "missing threshold label")
            _validate_threshold(rule, nrv_units[rule["nutrient"]])


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _lookup(index, identifier, category):
    try:
        return index[identifier]
    except KeyError:
        raise UnknownKnowledgeId(category, identifier) from None


class KnowledgeRepository:
    """An immutable data snapshot. An empty term result means no knowledge match."""

    def __init__(self, data_dir: Path = DATA_DIR):
        filename = "sources.json"
        try:
            sources = _index(self._read(data_dir / filename), "source_id")
            for source in sources.values():
                _validate_source(source)

            filename = "knowledge.json"
            data = self._read(data_dir / filename)
            version = data["knowledge_version"]
            _require(_text(version), "missing knowledge version")
            allergens = _index(data["allergen_options"], "id")
            nutrients = _index(data["nutrition_options"], "id")
            for option in (*allergens.values(), *nutrients.values()):
                FocusOption.model_validate(option)
            rules = _index(data["rules"], "rule_id")
            _validate_rules(rules, sources, allergens, nutrients)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            raise KnowledgeLoadError(f"Cannot load or validate {filename}") from exc

        self._version = version
        self._allergens = _freeze(list(allergens.values()))
        self._nutrients = _freeze(list(nutrients.values()))
        self._sources = _freeze(sources)
        self._rules = _freeze(rules)
        by_focus, by_term = defaultdict(list), defaultdict(list)
        for rule in self._rules.values():
            if rule["kind"] in TERM_KINDS:
                by_focus[rule["focus_id"]].append(rule)
                for term in rule["terms"]:
                    by_term[normalize_term(term)].append(rule)
        self._by_focus = MappingProxyType({key: tuple(items) for key, items in by_focus.items()})
        self._by_term = MappingProxyType({key: tuple(items) for key, items in by_term.items()})

    @staticmethod
    def _read(path):
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)

    @property
    def knowledge_version(self):
        return self._version

    @property
    def allergen_options(self):
        return self._allergens

    @property
    def nutrition_options(self):
        return self._nutrients

    @property
    def rule_ids(self):
        return tuple(self._rules)

    @property
    def source_ids(self):
        return tuple(self._sources)

    def get_rule(self, rule_id: str) -> Mapping:
        return _lookup(self._rules, rule_id, "rule")

    def get_source(self, source_id: str) -> Mapping:
        return _lookup(self._sources, source_id, "source")

    def rules_for_allergen(self, focus_id: str) -> tuple[Mapping, ...]:
        return _lookup(self._by_focus, focus_id, "allergen")

    def match_term(self, term: str, *, focus_id: str | None = None) -> tuple[Mapping, ...]:
        if focus_id is not None:
            self.rules_for_allergen(focus_id)
        matches = self._by_term.get(normalize_term(term), ())
        return tuple(rule for rule in matches if focus_id is None or rule["focus_id"] == focus_id)
