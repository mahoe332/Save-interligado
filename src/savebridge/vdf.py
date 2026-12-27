"""Parser mínimo do formato KeyValues da Valve (VDF/ACF), somente leitura.

Suporta pares "chave" "valor", blocos "chave" { ... }, comentários // e
escapes comuns. Não executa nada do arquivo; é só texto.
"""
from __future__ import annotations


class VdfError(ValueError):
    pass


def _tokens(text: str):
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif c in "{}":
            yield c
            i += 1
        elif c == '"':
            i += 1
            out = []
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    out.append({"n": "\n", "t": "\t", "\\": "\\", '"': '"'}.get(nxt, nxt))
                    i += 2
                else:
                    out.append(text[i])
                    i += 1
            if i >= n:
                raise VdfError("aspas não fechadas no arquivo VDF")
            i += 1
            yield "".join(out)
        else:  # token sem aspas (raro, mas existe)
            j = i
            while j < n and text[j] not in " \t\r\n{}":
                j += 1
            yield text[i:j]
            i = j


def parse_vdf(text: str) -> dict:
    """Converte o texto VDF em dict aninhado. Chaves repetidas viram lista."""
    toks = list(_tokens(text))
    pos = 0

    def parse_block() -> dict:
        nonlocal pos
        result: dict = {}
        while pos < len(toks):
            tok = toks[pos]
            if tok == "}":
                pos += 1
                return result
            key = tok
            pos += 1
            if pos >= len(toks):
                raise VdfError(f"chave {key!r} sem valor")
            if toks[pos] == "{":
                pos += 1
                value = parse_block()
            else:
                value = toks[pos]
                pos += 1
            if key in result:  # preserva repetições sem perder dados
                prev = result[key]
                result[key] = prev + [value] if isinstance(prev, list) else [prev, value]
            else:
                result[key] = value
        return result

    return parse_block()


def get_ci(d: dict, key: str, default=None):
    """Busca chave ignorando maiúsculas/minúsculas (a Steam mistura os dois)."""
    if not isinstance(d, dict):
        return default
    for k, v in d.items():
        if k.lower() == key.lower():
            return v
    return default
