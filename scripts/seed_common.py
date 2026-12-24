"""Guarda compartilhada dos scripts de seed de demonstração.

Os seeds criam pacientes e atendimentos FICTÍCIOS (CPF-DEMO-*). Semear o banco
de produção por engano contaminaria o acervo de forma efetivamente permanente:
a trilha de auditoria com hash encadeado registra as criações e não permite
remoção sem quebrar a cadeia. Em produção, o seed exige a variável de override
``APP_ALLOW_DEMO_SEED=true`` (demonstração institucional consciente) — mesmo
padrão dos guards de biometria simulada e de plaintext em repouso.
"""

from __future__ import annotations

_TRUTHY_VALUES = {"1", "true", "yes", "on"}


def ensure_demo_seed_allowed(*, app_env: str, allow_flag: str) -> None:
    """Recusa semear dados fictícios em produção sem override explícito.

    ``app_env`` vem de ``APP_ENV``; ``allow_flag`` é o valor cru da variável
    ``APP_ALLOW_DEMO_SEED`` (normalizado aqui). Deve ser chamada ANTES de
    construir qualquer serviço — nada pode tocar o banco se o guard recusar.
    """
    if app_env != "production":
        return
    if (allow_flag or "").strip().lower() in _TRUTHY_VALUES:
        return
    raise RuntimeError(
        "Seed de demonstração bloqueado: APP_ENV=production. Os dados são "
        "fictícios e a trilha de auditoria tornaria a contaminação permanente. "
        "Para uma demonstração institucional consciente, defina "
        "APP_ALLOW_DEMO_SEED=true e rode novamente."
    )
