from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.models import Session, Unit, User

ROLE_ADMIN = "admin"
ROLE_RECEPCAO = "recepcao"
ROLE_AUDITORIA = "auditoria"

ROLE_OPTIONS = (ROLE_ADMIN, ROLE_RECEPCAO, ROLE_AUDITORIA)

SESSION_STAGE_ACTIVE = "active"
# Estágio intermediário: senha validada, mas o segundo fator (TOTP) ainda não.
# Sessões neste estágio NÃO carregam permissões — só liberam as rotas /mfa.
SESSION_STAGE_MFA_PENDING = "mfa_pending"

ROLE_PERMISSIONS: dict[str, set[str]] = {
    ROLE_ADMIN: {
        "dashboard:view",
        "patients:view",
        "patients:edit",
        "attendance:create",
        "records:view",
        "receipts:view",
        "api:read",
        "users:manage",
        "audit:view",
    },
    ROLE_RECEPCAO: {
        "dashboard:view",
        "patients:view",
        "patients:edit",
        "attendance:create",
        "records:view",
        "receipts:view",
    },
    ROLE_AUDITORIA: {
        "dashboard:view",
        "patients:view",
        "records:view",
        "receipts:view",
        "audit:view",
    },
}


def _now_utc() -> datetime:
    """Obtém o instante atual em UTC."""
    return datetime.now(UTC)


def _local_timezone():
    """Obtém o fuso horário local."""
    return datetime.now().astimezone().tzinfo or UTC


def _coerce_utc(value: datetime) -> datetime:
    """Normaliza a data e hora para UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=_local_timezone()).astimezone(UTC)
    return value.astimezone(UTC)


def _as_timestamp(value: datetime | None = None) -> str:
    """Converte a data e hora para texto ISO em UTC."""
    return _coerce_utc(value or _now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_timestamp(value: str) -> datetime:
    """Interpreta um timestamp."""
    clean = value.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            parsed = datetime.strptime(clean, fmt)
            if fmt.endswith("Z"):
                return parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC)
        except ValueError:
            continue
    parsed = datetime.strptime(clean, "%Y-%m-%d %H:%M:%S")
    return _coerce_utc(parsed)


# Sentinel de escopo para não-admin SEM unidade: nunca corresponde a uma unidade
# real (ids do Postgres começam em 1), então o filtro SQL
# "unit_id = %s OR unit_id IS NULL" reduz a visão ao pool de pacientes sem
# unidade. Evita reformar as dezenas de assinaturas viewer_unit_id: int | None.
UNASSIGNED_UNIT_SENTINEL = -1


def can_access_patient(user: User, patient_unit_id: int | None) -> bool:
    """Verifica se o usuário pode acessar um paciente com base em controle horizontal (A-08).

    Regras:
    - Administradores sempre têm acesso irrestrito.
    - Paciente sem unidade (patient_unit_id=None) é acessível por todos os usuários.
    - Caso contrário, o acesso exige usuário e paciente na MESMA unidade — em
      particular, não-admin sem unidade NÃO acessa pacientes de unidade alguma
      (a regra antiga de acesso irrestrito era o bypass do item 3 das
      recomendações de segurança de 2026-05-31).
    """
    if user.role == ROLE_ADMIN:
        return True
    if patient_unit_id is None:
        return True
    return user.unit_id == patient_unit_id


# Re-export Unit para conveniência dos importadores deste módulo.
__all__ = [
    "ROLE_ADMIN",
    "ROLE_RECEPCAO",
    "ROLE_AUDITORIA",
    "ROLE_OPTIONS",
    "UNASSIGNED_UNIT_SENTINEL",
    "ROLE_PERMISSIONS",
    "SESSION_STAGE_ACTIVE",
    "SESSION_STAGE_MFA_PENDING",
    "Unit",
    "can_access_patient",
    "AuthenticatedSession",
    "AuthenticationResult",
]


@dataclass(slots=True)
class AuthenticatedSession:
    """Representa a sessão autenticada trocada entre os serviços."""
    user: User
    session: Session
    token: str


@dataclass(slots=True)
class AuthenticationResult:
    """Representa o resultado de autenticação trocado entre os serviços."""
    user: User | None
    status: str
    auth_stage: str = SESSION_STAGE_ACTIVE
    locked_until: str = ""
    retry_after_seconds: int = 0
