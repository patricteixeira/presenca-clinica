"""Entrada dos inventários operacionais mantidos fora da aplicação."""

import json
from pathlib import Path


def _unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Chave duplicada no documento.")
    return result


def read_restricted(path: Path, limit: int):
    root = Path(__file__).resolve().parents[2]
    if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.resolve().is_relative_to(root):
        raise ValueError("Use um arquivo restrito externo.")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Documento acima do limite.")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
