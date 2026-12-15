from __future__ import annotations
from dataclasses import dataclass
from typing import List


class PSLLexerError(Exception):
    def __init__(self, message: str, line: int, column: int):
        super().__init__(f"Line {line}, Col {column}: {message}")
        self.message = message
        self.line = line
        self.column = column


@dataclass
class Token:
    kind: str  # IDENT, NUMBER, DURATION, STRING, SYMBOL, EOF
    value: str
    line: int
    column: int


SYMBOLS = {
    "{", "}", "(", ")", "<", ">", ";", ":", ",", ".", "=", "+", "-", "*", "/"
}


def tokenize(source: str) -> List[Token]:
    tokens: List[Token] = []
    i = 0
    n = len(source)
    line = 1
    col = 1

    while i < n:
        ch = source[i]

        # Whitespace
        if ch in " \t\r":
            i += 1
            col += 1
            continue
        if ch == "\n":
            i += 1
            line += 1
            col = 1
            continue

        # Line comment
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                i += 1
            continue

        # Block comment
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            i += 2
            col += 2
            closed = False
            while i + 1 < n:
                if source[i] == "*" and source[i + 1] == "/":
                    i += 2
                    col += 2
                    closed = True
                    break
                if source[i] == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                i += 1
            if not closed:
                raise PSLLexerError("Unterminated block comment", start_line, start_col)
            continue

        # String literal
        if ch == '"':
            start_line, start_col = line, col
            i += 1
            col += 1
            chars = []
            closed = False
            while i < n:
                c = source[i]
                if c == "\\" and i + 1 < n:
                    chars.append(source[i + 1])
                    i += 2
                    col += 2
                    continue
                if c == '"':
                    i += 1
                    col += 1
                    closed = True
                    break
                if c == "\n":
                    line += 1
                    col = 1
                else:
                    col += 1
                chars.append(c)
                i += 1
            if not closed:
                raise PSLLexerError("Unterminated string literal", start_line, start_col)
            tokens.append(Token("STRING", "".join(chars), start_line, start_col))
            continue

        # Arrow =>
        if ch == "=" and i + 1 < n and source[i + 1] == ">":
            tokens.append(Token("SYMBOL", "=>", line, col))
            i += 2
            col += 2
            continue

        # Numbers & Durations (e.g. 180d, 365d, 0.35, 100)
        if ch.isdigit():
            start_line, start_col = line, col
            num_chars = []
            has_dot = False
            while i < n and (source[i].isdigit() or (source[i] == "." and not has_dot)):
                if source[i] == ".":
                    if i + 1 < n and source[i + 1].isdigit():
                        has_dot = True
                    else:
                        break
                num_chars.append(source[i])
                i += 1
                col += 1
            if not has_dot and i < n and source[i] in ("d", "w", "m", "y") and (i + 1 == n or not source[i + 1].isalnum()):
                unit = source[i]
                i += 1
                col += 1
                tokens.append(Token("DURATION", "".join(num_chars) + unit, start_line, start_col))
            else:
                tokens.append(Token("NUMBER", "".join(num_chars), start_line, start_col))
            continue

        # Identifiers / Keywords
        if ch.isalpha() or ch == "_":
            start_line, start_col = line, col
            ident_chars = []
            while i < n and (source[i].isalnum() or source[i] in "_-"):
                ident_chars.append(source[i])
                i += 1
                col += 1
            tokens.append(Token("IDENT", "".join(ident_chars), start_line, start_col))
            continue

        # Symbols
        if ch in SYMBOLS:
            tokens.append(Token("SYMBOL", ch, line, col))
            i += 1
            col += 1
            continue

        raise PSLLexerError(f"Unexpected character {ch!r}", line, col)

    tokens.append(Token("EOF", "", line, col))
    return tokens
