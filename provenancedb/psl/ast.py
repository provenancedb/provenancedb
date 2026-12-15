from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple


@dataclass
class TypeExpr:
    kind: str  # "primitive", "named", "ref", "list", "map", "inline_enum"
    name: Optional[str] = None
    element_type: Optional["TypeExpr"] = None
    key_type: Optional["TypeExpr"] = None
    value_type: Optional["TypeExpr"] = None
    enum_values: List[str] = field(default_factory=list)


@dataclass
class FieldModifier:
    name: str
    args: List[Any] = field(default_factory=list)


@dataclass
class FieldDecl:
    name: str
    type_expr: TypeExpr
    modifiers: List[FieldModifier] = field(default_factory=list)
    line: int = 0

    def has_modifier(self, name: str) -> bool:
        return any(m.name == name for m in self.modifiers)

    def get_modifier(self, name: str) -> Optional[FieldModifier]:
        for m in self.modifiers:
            if m.name == name:
                return m
        return None


@dataclass
class ProvenanceBlock:
    fields: List[FieldDecl] = field(default_factory=list)
    directives: List[str] = field(default_factory=list)


@dataclass
class TrustBlock:
    fields: List[FieldDecl] = field(default_factory=list)
    weighted_factors: List[Tuple[str, float]] = field(default_factory=list)
    policy: Optional[str] = None


@dataclass
class LifecycleBlock:
    review_after: Optional[str] = None
    expires_after: Optional[str] = None
    stale_after: Optional[str] = None
    archive_after: Optional[str] = None
    fields: List[FieldDecl] = field(default_factory=list)


@dataclass
class IndexDecl:
    name: str
    columns: List[str]


@dataclass
class RuleDecl:
    name: str
    condition: str
    action: str


@dataclass
class PolicyDecl:
    name: str
    rules: List[RuleDecl] = field(default_factory=list)


@dataclass
class EnumDecl:
    name: str
    values: List[str] = field(default_factory=list)


@dataclass
class TypeDecl:
    name: str
    fields: List[FieldDecl] = field(default_factory=list)


@dataclass
class EntityDecl:
    name: str
    fields: List[FieldDecl] = field(default_factory=list)
    provenance: Optional[ProvenanceBlock] = None
    trust: Optional[TrustBlock] = None
    lifecycle: Optional[LifecycleBlock] = None
    indexes: List[IndexDecl] = field(default_factory=list)
    rules: List[RuleDecl] = field(default_factory=list)
    line: int = 0


@dataclass
class SchemaAST:
    namespace: Optional[str] = None
    imports: List[str] = field(default_factory=list)
    entities: List[EntityDecl] = field(default_factory=list)
    types: List[TypeDecl] = field(default_factory=list)
    enums: List[EnumDecl] = field(default_factory=list)
    policies: List[PolicyDecl] = field(default_factory=list)
