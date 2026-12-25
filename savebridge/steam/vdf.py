"""Leitor do formato de texto KeyValues da Valve (libraryfolders.vdf, appmanifest_*.acf)."""
from __future__ import annotations

import re

_TOKEN = re.compile(r'\s+|//[^\n]*|"((?:\\.|[^"\\])*)"|([{}])|([^\s{}"]+)', re.S)
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


class VdfError(ValueError):
    pass


def _tokens(text: str):
    pos = 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match:
            raise VdfError(f"VDF inválido na posição {pos}")
        pos = match.end()
        quoted, brace, bare = match.groups()
        if quoted is not None:
            yield "str", re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], "\\" + m[1]), quoted)
        elif brace:
            yield brace, brace
        elif bare and not bare.startswith("["):  # ignora condicionais [$WIN32]
            yield "str", bare


def loads(text: str) -> dict:
    root: dict = {}
    stack = [root]
    key = None
    for kind, value in _tokens(text.lstrip("\ufeff")):
        if kind == "str":
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
        elif kind == "{":
            if key is None:
                raise VdfError("bloco sem nome")
            child: dict = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        else:
            if len(stack) == 1 or key is not None:
                raise VdfError("chaveta inesperada")
            stack.pop()
    if len(stack) != 1 or key is not None:
        raise VdfError("ficheiro VDF truncado")
    return root


def get(node: dict, key: str, default=None):
    """Procura sem distinguir maiúsculas, como faz a Steam."""
    for name, value in node.items():
        if name.casefold() == key.casefold():
            return value
    return default
