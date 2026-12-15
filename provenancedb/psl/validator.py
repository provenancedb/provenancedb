from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Set
from .ast import EntityDecl, FieldDecl, SchemaAST, TypeExpr


@dataclass
class ValidationIssue:
    code: str
    message: str
    entity: str | None = None
    field: str | None = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "entity": self.entity,
            "field": self.field,
        }


DURATION_RE = re.compile(r"^[1-9][0-9]*[dwmy]$")


def validate_schema(schema: SchemaAST) -> List[ValidationIssue]:
    """Validate a parsed SchemaAST against the 7 mandatory PSL rules."""
    issues: List[ValidationIssue] = []

    seen_entities: Set[str] = set()
    known_types: Set[str] = {t.name for t in schema.types} | {e.name for e in schema.enums}
    for ent in schema.entities:
        if ent.name in seen_entities:
            issues.append(
                ValidationIssue(
                    code="DUPLICATE_ENTITY",
                    message=f"Duplicate entity declaration '{ent.name}' in namespace.",
                    entity=ent.name,
                )
            )
        seen_entities.add(ent.name)

    def check_type_expr(t: TypeExpr, ent_name: str, field_name: str) -> None:
        if t.kind == "ref":
            if t.name not in seen_entities:
                issues.append(
                    ValidationIssue(
                        code="UNRESOLVED_REFERENCE",
                        message=f"Referenced entity '{t.name}' does not exist.",
                        entity=ent_name,
                        field=field_name,
                    )
                )
        elif t.kind == "named":
            if t.name not in seen_entities and t.name not in known_types:
                issues.append(
                    ValidationIssue(
                        code="UNKNOWN_TYPE",
                        message=f"Unknown type '{t.name}'.",
                        entity=ent_name,
                        field=field_name,
                    )
                )
        elif t.kind == "list" and t.element_type:
            check_type_expr(t.element_type, ent_name, field_name)
        elif t.kind == "map":
            if t.key_type:
                check_type_expr(t.key_type, ent_name, field_name)
            if t.value_type:
                check_type_expr(t.value_type, ent_name, field_name)

    def check_field(f: FieldDecl, ent_name: str, seen_fields: Set[str]) -> None:
        if f.name in seen_fields:
            issues.append(
                ValidationIssue(
                    code="DUPLICATE_FIELD",
                    message=f"Duplicate field '{f.name}' on entity '{ent_name}'.",
                    entity=ent_name,
                    field=f.name,
                )
            )
        seen_fields.add(f.name)
        check_type_expr(f.type_expr, ent_name, f.name)

        range_mod = f.get_modifier("range")
        if range_mod:
            if len(range_mod.args) != 2 or range_mod.args[0] > range_mod.args[1]:
                issues.append(
                    ValidationIssue(
                        code="INVALID_RANGE",
                        message=f"Invalid range bounds on field '{f.name}'.",
                        entity=ent_name,
                        field=f.name,
                    )
                )

        if f.name == "trust_score":
            if not range_mod or range_mod.args[0] < 0 or range_mod.args[1] > 100:
                issues.append(
                    ValidationIssue(
                        code="TRUST_SCORE_RANGE",
                        message="Numeric trust_score must define range(0, 100).",
                        entity=ent_name,
                        field=f.name,
                    )
                )

    for ent in schema.entities:
        seen_fields: Set[str] = set()
        for f in ent.fields:
            check_field(f, ent.name, seen_fields)
        if ent.provenance:
            prov_fields: Set[str] = set()
            for f in ent.provenance.fields:
                check_field(f, ent.name, prov_fields)
        if ent.trust:
            trust_fields: Set[str] = set()
            for f in ent.trust.fields:
                check_field(f, ent.name, trust_fields)
            if ent.trust.weighted_factors:
                total_w = round(sum(w for _, w in ent.trust.weighted_factors), 6)
                if abs(total_w - 1.0) > 1e-4:
                    issues.append(
                        ValidationIssue(
                            code="TRUST_WEIGHT_SUM",
                            message=f"Trust weights sum to {total_w}, expected 1.0.",
                            entity=ent.name,
                            field="trust.score",
                        )
                    )
        if ent.lifecycle:
            for attr in ("review_after", "expires_after", "stale_after", "archive_after"):
                val = getattr(ent.lifecycle, attr)
                if val is not None and not DURATION_RE.match(val):
                    issues.append(
                        ValidationIssue(
                            code="INVALID_DURATION",
                            message=f"Invalid lifecycle duration '{val}' on {attr}.",
                            entity=ent.name,
                            field=f"lifecycle.{attr}",
                        )
                    )

    return issues


def validate_record_against_entity(
    record: Dict[str, Any],
    entity: EntityDecl,
    existing_ids_by_type: Dict[str, Set[str]] | None = None,
) -> List[ValidationIssue]:
    """Validate a canonical JSON record against its EntityDecl."""
    issues: List[ValidationIssue] = []
    fields = record.get("fields", {})
    prov = record.get("provenance", {})
    trust = record.get("trust", {})

    def validate_single_field(f: FieldDecl, container: Dict[str, Any], section: str) -> None:
        val = container.get(f.name)
        if val is None:
            if f.has_modifier("required"):
                issues.append(
                    ValidationIssue(
                        code="MISSING_REQUIRED_FIELD",
                        message=f"Missing required field '{section}.{f.name}'.",
                        entity=entity.name,
                        field=f"{section}.{f.name}",
                    )
                )
            return

        t = f.type_expr
        if t.kind == "primitive":
            if t.name in ("text", "markdown", "url", "uri", "uuid", "date", "datetime") and not isinstance(val, str):
                issues.append(ValidationIssue("TYPE_MISMATCH", f"Expected string for '{f.name}'.", entity.name, f.name))
            elif t.name == "integer" and (not isinstance(val, int) or isinstance(val, bool)):
                issues.append(ValidationIssue("TYPE_MISMATCH", f"Expected integer for '{f.name}'.", entity.name, f.name))
            elif t.name == "decimal" and (not isinstance(val, (int, float)) or isinstance(val, bool)):
                issues.append(ValidationIssue("TYPE_MISMATCH", f"Expected decimal for '{f.name}'.", entity.name, f.name))
            elif t.name == "boolean" and not isinstance(val, bool):
                issues.append(ValidationIssue("TYPE_MISMATCH", f"Expected boolean for '{f.name}'.", entity.name, f.name))
        elif t.kind == "inline_enum":
            if val not in t.enum_values:
                issues.append(
                    ValidationIssue(
                        "INVALID_ENUM_VALUE",
                        f"Value {val!r} not in {t.enum_values} for '{f.name}'.",
                        entity.name,
                        f.name,
                    )
                )
        elif t.kind == "ref":
            if not isinstance(val, str):
                issues.append(ValidationIssue("TYPE_MISMATCH", f"Reference '{f.name}' must be a string ID.", entity.name, f.name))
            elif existing_ids_by_type is not None and t.name in existing_ids_by_type:
                if val not in existing_ids_by_type[t.name]:
                    issues.append(
                        ValidationIssue(
                            "BROKEN_REFERENCE",
                            f"Referenced {t.name} '{val}' not found in store.",
                            entity.name,
                            f.name,
                        )
                    )
        elif t.kind == "list":
            if not isinstance(val, list):
                issues.append(ValidationIssue("TYPE_MISMATCH", f"Field '{f.name}' must be a list.", entity.name, f.name))
            elif t.element_type and t.element_type.kind == "ref" and existing_ids_by_type is not None:
                target_type = t.element_type.name or ""
                if target_type in existing_ids_by_type:
                    for item in val:
                        if item not in existing_ids_by_type[target_type]:
                            issues.append(
                                ValidationIssue(
                                    "BROKEN_REFERENCE",
                                    f"Referenced {target_type} '{item}' not found in store.",
                                    entity.name,
                                    f.name,
                                )
                            )

        range_mod = f.get_modifier("range")
        if range_mod and isinstance(val, (int, float)) and not isinstance(val, bool):
            lo, hi = range_mod.args
            if val < lo or val > hi:
                issues.append(
                    ValidationIssue(
                        "OUT_OF_RANGE",
                        f"Value {val} out of range [{lo}, {hi}] for '{f.name}'.",
                        entity.name,
                        f.name,
                    )
                )

    for f in entity.fields:
        validate_single_field(f, fields, "fields")
    if entity.provenance:
        for f in entity.provenance.fields:
            validate_single_field(f, prov, "provenance")
    if entity.trust:
        for f in entity.trust.fields:
            validate_single_field(f, trust, "trust")

    return issues
