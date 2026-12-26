"""Lista dependências e chamadas criptográficas sem imprimir argumentos, chaves ou valores."""

import ast
from pathlib import Path

MODULES = {"cryptography", "hashlib", "hmac", "secrets", "pyotp", "ssl", "bcrypt", "argon2", "nacl"}
NATIVE = {"CryptProtectData", "CryptUnprotectData", "urandom", "compare_digest"}


def _symbols(node: ast.AST) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        return [f"{node.module}.{item.name}" for item in node.names]
    if isinstance(node, ast.Import):
        return [item.name for item in node.names]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in NATIVE:
        return [node.func.attr]
    return []


def _discover(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return {name for node in ast.walk(tree) for name in _symbols(node)
            if name.partition(".")[0] in MODULES or name in NATIVE}


def inventory(root: Path) -> list[str]:
    return sorted(f"{p.relative_to(root).as_posix()}  {s}" for p in root.rglob("*.py") for s in _discover(p))


if __name__ == "__main__":
    for entry in inventory(Path(__file__).resolve().parents[1] / "app"):
        print(entry)
