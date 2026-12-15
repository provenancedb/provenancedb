from __future__ import annotations
from typing import List
from .lexer import Token, tokenize
from .ast import (
    EntityDecl,
    EnumDecl,
    FieldDecl,
    FieldModifier,
    IndexDecl,
    LifecycleBlock,
    PolicyDecl,
    ProvenanceBlock,
    RuleDecl,
    SchemaAST,
    TrustBlock,
    TypeDecl,
    TypeExpr,
)

PRIMITIVE_TYPES = {
    "text",
    "markdown",
    "integer",
    "decimal",
    "boolean",
    "date",
    "datetime",
    "url",
    "uri",
    "uuid",
    "json",
    "vector",
}


class PSLParseError(Exception):
    def __init__(self, message: str, token: Token):
        super().__init__(f"Line {token.line}, Col {token.column}: {message} (got {token.kind}:{token.value!r})")
        self.message = message
        self.token = token


class Parser:
    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0

    @property
    def current(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else self.tokens[-1]

    def advance(self) -> Token:
        tok = self.current
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def match(self, kind: str, value: str | None = None) -> bool:
        tok = self.current
        if tok.kind != kind:
            return False
        if value is not None and tok.value != value:
            return False
        self.advance()
        return True

    def expect(self, kind: str, value: str | None = None) -> Token:
        tok = self.current
        if tok.kind != kind or (value is not None and tok.value != value):
            expected = f"{kind}({value})" if value else kind
            raise PSLParseError(f"Expected {expected}", tok)
        return self.advance()

    def parse_schema(self) -> SchemaAST:
        schema = SchemaAST()
        while self.current.kind != "EOF":
            if self.match("IDENT", "namespace"):
                parts = [self.expect("IDENT").value]
                while self.match("SYMBOL", "."):
                    parts.append(self.expect("IDENT").value)
                self.expect("SYMBOL", ";")
                schema.namespace = ".".join(parts)
            elif self.match("IDENT", "import"):
                path = self.expect("STRING").value
                self.expect("SYMBOL", ";")
                schema.imports.append(path)
            elif self.match("IDENT", "entity"):
                schema.entities.append(self.parse_entity())
            elif self.match("IDENT", "enum"):
                schema.enums.append(self.parse_enum())
            elif self.match("IDENT", "type"):
                schema.types.append(self.parse_type_decl())
            elif self.match("IDENT", "policy"):
                schema.policies.append(self.parse_policy())
            else:
                raise PSLParseError("Unexpected top-level declaration", self.current)
        return schema

    def parse_entity(self) -> EntityDecl:
        name_tok = self.expect("IDENT")
        entity = EntityDecl(name=name_tok.value, line=name_tok.line)
        self.expect("SYMBOL", "{")
        while not self.match("SYMBOL", "}"):
            if self.match("IDENT", "provenance"):
                entity.provenance = self.parse_provenance_block()
            elif self.match("IDENT", "trust"):
                entity.trust = self.parse_trust_block()
            elif self.match("IDENT", "lifecycle"):
                entity.lifecycle = self.parse_lifecycle_block()
            elif self.match("IDENT", "index"):
                entity.indexes.append(self.parse_index())
            elif self.match("IDENT", "rule"):
                entity.rules.append(self.parse_rule())
            else:
                entity.fields.append(self.parse_field_decl())
        return entity

    def parse_field_decl(self) -> FieldDecl:
        name_tok = self.expect("IDENT")
        self.expect("SYMBOL", ":")
        type_expr = self.parse_type_expr()
        modifiers: List[FieldModifier] = []

        while not self.match("SYMBOL", ";"):
            mod_tok = self.expect("IDENT")
            mod_name = mod_tok.value
            args = []
            if self.match("SYMBOL", "("):
                while not self.match("SYMBOL", ")"):
                    if self.current.kind in ("NUMBER", "STRING", "DURATION", "IDENT"):
                        val_tok = self.advance()
                        if val_tok.kind == "NUMBER":
                            args.append(float(val_tok.value) if "." in val_tok.value else int(val_tok.value))
                        elif val_tok.value in ("true", "false"):
                            args.append(val_tok.value == "true")
                        else:
                            args.append(val_tok.value)
                    else:
                        raise PSLParseError(f"Invalid modifier argument in {mod_name}", self.current)
                    self.match("SYMBOL", ",")
            modifiers.append(FieldModifier(name=mod_name, args=args))

        return FieldDecl(name=name_tok.value, type_expr=type_expr, modifiers=modifiers, line=name_tok.line)

    def parse_type_expr(self) -> TypeExpr:
        tok = self.expect("IDENT")
        if tok.value == "ref":
            target = self.expect("IDENT").value
            return TypeExpr(kind="ref", name=target)
        if tok.value == "list":
            self.expect("SYMBOL", "<")
            inner = self.parse_type_expr()
            self.expect("SYMBOL", ">")
            return TypeExpr(kind="list", element_type=inner)
        if tok.value == "map":
            self.expect("SYMBOL", "<")
            key_t = self.parse_type_expr()
            self.expect("SYMBOL", ",")
            val_t = self.parse_type_expr()
            self.expect("SYMBOL", ">")
            return TypeExpr(kind="map", key_type=key_t, value_type=val_t)
        if tok.value == "enum":
            self.expect("SYMBOL", "(")
            vals = [self.expect("IDENT").value]
            while self.match("SYMBOL", ","):
                vals.append(self.expect("IDENT").value)
            self.expect("SYMBOL", ")")
            return TypeExpr(kind="inline_enum", enum_values=vals)
        if tok.value in PRIMITIVE_TYPES:
            return TypeExpr(kind="primitive", name=tok.value)
        return TypeExpr(kind="named", name=tok.value)

    def parse_provenance_block(self) -> ProvenanceBlock:
        block = ProvenanceBlock()
        self.expect("SYMBOL", "{")
        while not self.match("SYMBOL", "}"):
            if self.match("IDENT", "requires"):
                target = self.expect("IDENT").value
                self.expect("SYMBOL", ";")
                block.directives.append(f"requires {target}")
            elif self.match("IDENT", "track"):
                target = self.expect("IDENT").value
                self.expect("SYMBOL", ";")
                block.directives.append(f"track {target}")
            else:
                block.fields.append(self.parse_field_decl())
        return block

    def parse_trust_block(self) -> TrustBlock:
        block = TrustBlock()
        self.expect("SYMBOL", "{")
        while not self.match("SYMBOL", "}"):
            if self.current.kind == "IDENT" and self.current.value == "score" and self.peek(2).value == "weighted":
                self.expect("IDENT", "score")
                self.expect("SYMBOL", ":")
                self.expect("IDENT", "weighted")
                self.expect("SYMBOL", "(")
                while not self.match("SYMBOL", ")"):
                    factor = self.expect("IDENT").value
                    self.expect("SYMBOL", "=")
                    weight = float(self.expect("NUMBER").value)
                    block.weighted_factors.append((factor, weight))
                    self.match("SYMBOL", ",")
                self.expect("SYMBOL", ";")
            elif self.current.kind == "IDENT" and self.current.value == "policy":
                self.expect("IDENT", "policy")
                self.expect("SYMBOL", ":")
                block.policy = self.expect("IDENT").value
                self.expect("SYMBOL", ";")
            else:
                block.fields.append(self.parse_field_decl())
        return block

    def parse_lifecycle_block(self) -> LifecycleBlock:
        block = LifecycleBlock()
        self.expect("SYMBOL", "{")
        while not self.match("SYMBOL", "}"):
            if self.current.kind == "IDENT" and self.current.value in (
                "review_after",
                "expires_after",
                "stale_after",
                "archive_after",
            ):
                key = self.advance().value
                self.expect("SYMBOL", ":")
                dur = self.expect("DURATION").value
                self.expect("SYMBOL", ";")
                setattr(block, key, dur)
            else:
                block.fields.append(self.parse_field_decl())
        return block

    def parse_index(self) -> IndexDecl:
        name = self.expect("IDENT").value
        self.expect("IDENT", "on")
        self.expect("SYMBOL", "(")
        cols = []
        while not self.match("SYMBOL", ")"):
            parts = [self.expect("IDENT").value]
            while self.match("SYMBOL", "."):
                parts.append(self.expect("IDENT").value)
            cols.append(".".join(parts))
            self.match("SYMBOL", ",")
        self.expect("SYMBOL", ";")
        return IndexDecl(name=name, columns=cols)

    def parse_rule(self) -> RuleDecl:
        name = self.expect("IDENT").value
        self.expect("SYMBOL", ":")
        cond_tokens = []
        while not (self.current.kind == "SYMBOL" and self.current.value == "=>"):
            if self.current.kind == "EOF":
                raise PSLParseError("Expected '=>' in rule declaration", self.current)
            cond_tokens.append(self.advance().value)
        self.expect("SYMBOL", "=>")
        act_tokens = []
        while not self.match("SYMBOL", ";"):
            if self.current.kind == "EOF":
                raise PSLParseError("Expected ';' at end of rule declaration", self.current)
            act_tokens.append(self.advance().value)
        return RuleDecl(name=name, condition=" ".join(cond_tokens), action=" ".join(act_tokens))

    def parse_enum(self) -> EnumDecl:
        name = self.expect("IDENT").value
        self.expect("SYMBOL", "{")
        values = []
        while not self.match("SYMBOL", "}"):
            values.append(self.expect("IDENT").value)
            self.match("SYMBOL", ",")
        return EnumDecl(name=name, values=values)

    def parse_type_decl(self) -> TypeDecl:
        name = self.expect("IDENT").value
        self.expect("SYMBOL", "{")
        fields = []
        while not self.match("SYMBOL", "}"):
            fields.append(self.parse_field_decl())
        return TypeDecl(name=name, fields=fields)

    def parse_policy(self) -> PolicyDecl:
        name = self.expect("IDENT").value
        self.expect("SYMBOL", "{")
        rules = []
        while not self.match("SYMBOL", "}"):
            self.expect("IDENT", "rule")
            rules.append(self.parse_rule())
        return PolicyDecl(name=name, rules=rules)


def parse_psl(source: str) -> SchemaAST:
    tokens = tokenize(source)
    return Parser(tokens).parse_schema()
