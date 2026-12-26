"""Cargas fictícias só podem executar em teste ou desenvolvimento."""


def ensure_demo_seed_allowed(*, app_env: str) -> None:
    """Verifica o perfil antes de construir serviços ou abrir o banco."""
    if app_env not in {"development", "test"}:
        raise RuntimeError("Carga de demonstração bloqueada. Verifique APP_ENV e use uma base exclusiva de teste.")
