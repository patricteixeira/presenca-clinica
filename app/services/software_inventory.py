"""Inventário dos componentes Python usados na execução, sem ler credenciais."""

from importlib import metadata
from pathlib import Path
import platform
import re


def _installed(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _package(line: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+", line):
        raise ValueError("Item inválido no inventário de execução.")
    name, version = line.split("==")
    return {"nome": name, "prevista": version, "instalada": _installed(name)}


def inventory(lock: Path) -> dict:
    lines = lock.read_text(encoding="utf-8").splitlines()
    packages = [_package(line) for line in lines if line and not line.startswith("#")]
    if not packages or len({item["nome"].casefold() for item in packages}) != len(packages):
        raise ValueError("Inventário vazio ou ambíguo.")
    drift = [item["nome"] for item in packages if item["prevista"] != item["instalada"]]
    return {"plataforma": platform.system(), "python": platform.python_version(),
            "pacotes": packages, "divergencias": drift}


def require_versions() -> None:
    if inventory(Path(__file__).resolve().parents[2] / "requirements.lock")["divergencias"]:
        raise RuntimeError("A instalação diverge do inventário de execução.")
