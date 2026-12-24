from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RadiotherapyProcedure:
    """Representa um procedimento de radioterapia disponível para seleção."""
    code: str
    name: str


@dataclass(slots=True)
class Patient:
    """Representa a entidade de paciente usada pelo domínio."""
    id: int | None
    full_name: str
    document_id: str
    medical_record: str
    attendance: str
    city: str
    district: str
    state: str
    doctor: str
    bed: str
    appointment_datetime: str
    same_registration: str
    cns: str
    sex: str
    marital_status: str
    apac_number: str
    apac_validity: str
    birth_date: str
    phone: str
    notes: str
    biometric_template: str | None
    photo_data: str
    created_at: str | None
    updated_at: str | None
    is_active: bool = True
    anonymized_at: str | None = None
    procedures: tuple[RadiotherapyProcedure, ...] = ()
    unit_id: int | None = None  # A-08: None = sem unidade atribuída (legado / irrestrito)

    @property
    def has_biometrics(self) -> bool:
        """Informa se o paciente possui biometria cadastrada."""
        return bool(self.biometric_template)

    @property
    def has_photo(self) -> bool:
        """Informa se o paciente possui foto cadastrada."""
        return bool(self.photo_data)


@dataclass(slots=True)
class AttendanceRecord:
    """Representa a entidade de presença registro usada pelo domínio."""
    id: int | None
    patient_id: int
    patient_name: str
    check_in_at: str
    biometric_score: float
    biometric_mode: str
    status: str
    exported_file: str
    notes: str


@dataclass(frozen=True, slots=True)
class Unit:
    """Representa uma unidade de atendimento para controle de acesso horizontal (A-08)."""
    id: int | None
    name: str
    is_active: bool
    created_at: str | None


@dataclass(slots=True)
class User:
    """Representa a entidade de usuário usada pelo domínio."""
    id: int | None
    username: str
    role: str
    is_active: bool
    created_at: str | None
    updated_at: str | None
    unit_id: int | None = None  # A-08: None = sem restrição de unidade


@dataclass(slots=True)
class Session:
    """Representa a entidade de sessão usada pelo domínio."""
    id: int | None
    user_id: int
    token_digest: str
    csrf_token: str
    created_at: str
    last_seen_at: str
    expires_at: str
    auth_stage: str
    reauthenticated_at: str
    reauthenticated_until: str
    reauth_scope: str
    reauth_reason_hash: str
    reauth_target_id: int = 0


@dataclass(slots=True)
class AuditLog:
    """Representa a entidade de log de auditoria usada pelo domínio."""
    id: int | None
    actor_user_id: int | None
    actor_username: str
    action: str
    entity_type: str
    entity_id: int | None
    status: str
    route: str
    source_hash: str
    metadata_json: str
    created_at: str
    prev_hash: str
    event_hash: str
