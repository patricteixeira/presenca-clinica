"""Serviço de autenticação exposto para a aplicação, montado sobre componentes focados."""

from __future__ import annotations

import hmac
from pathlib import Path

from app.config import (
    APP_ENV,
    APP_TITLE,
    BOOTSTRAP_ADMIN_PASSWORD,
    BOOTSTRAP_ADMIN_USERNAME,
    DATABASE_PATH,
    DEV_FALLBACK_SECRET_KEY,
    LOGIN_FAILURE_LIMIT_SOURCE,
    LOGIN_FAILURE_LIMIT_USERNAME,
    LOGIN_FAILURE_WINDOW_MINUTES,
    LOGIN_LOCKOUT_MINUTES,
    REAUTH_WINDOW_MINUTES,
    SETUP_TOKEN_TTL_SECONDS,
    SESSION_ABSOLUTE_MINUTES,
    SESSION_IDLE_MINUTES,
)
from app.database import init_database
from app.models import Session, Unit, User
from app.services import auth_common as _auth_common
from app.services.auth_common import (
    AuthenticatedSession,
    AuthenticationResult,
    ROLE_ADMIN,
    ROLE_OPTIONS,
    ROLE_PERMISSIONS,
    SESSION_STAGE_ACTIVE,
    SESSION_STAGE_MFA_PENDING,
    _now_utc,
    _parse_timestamp,
)
from app.services import two_factor
from app.services.auth_lockout_repository import AuthLockoutRepository
from app.services.auth_mfa_repository import AuthMfaRepository, MfaState
from app.services.auth_security import AuthSecurityService
from app.services.auth_session_repository import AuthSessionRepository
from app.services.data_protection import DataProtector
from app.services.auth_setup_token_service import AuthSetupTokenService
from app.services.auth_user_repository import AuthUserRepository
from app.services.unit_repository import UnitRepository

ROLE_AUDITORIA = _auth_common.ROLE_AUDITORIA
ROLE_RECEPCAO = _auth_common.ROLE_RECEPCAO


class AuthService:
    """Coordena contas de usuário, sessões e política de bloqueio."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        secret_key: str = DEV_FALLBACK_SECRET_KEY,
        session_idle_minutes: int = SESSION_IDLE_MINUTES,
        session_absolute_minutes: int = SESSION_ABSOLUTE_MINUTES,
        login_failure_window_minutes: int = LOGIN_FAILURE_WINDOW_MINUTES,
        login_failure_limit_username: int = LOGIN_FAILURE_LIMIT_USERNAME,
        login_failure_limit_source: int = LOGIN_FAILURE_LIMIT_SOURCE,
        login_lockout_minutes: int = LOGIN_LOCKOUT_MINUTES,
        reauth_window_minutes: int = REAUTH_WINDOW_MINUTES,
        setup_token_ttl_seconds: int = SETUP_TOKEN_TTL_SECONDS,
        data_protector: DataProtector | None = None,
        initialize_runtime: bool = False,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.secret_key = secret_key.strip()
        self.reauth_window_minutes = max(1, int(reauth_window_minutes))
        self.setup_token_ttl_seconds = max(1, int(setup_token_ttl_seconds))

        if APP_ENV == "production" and not self.secret_key:
            raise RuntimeError(
                "APP_SECRET_KEY é obrigatória em produção para proteger as sessões."
            )

        self.security = AuthSecurityService(
            secret_key=self.secret_key,
        )
        self.users = AuthUserRepository(database_path=self.database_path)
        self.sessions = AuthSessionRepository(
            database_path=self.database_path,
            security=self.security,
            user_repository=self.users,
            session_idle_minutes=session_idle_minutes,
            session_absolute_minutes=session_absolute_minutes,
        )
        self.setup_tokens = AuthSetupTokenService(
            database_path=self.database_path,
            security=self.security,
            ttl_seconds=self.setup_token_ttl_seconds,
        )
        self.lockouts = AuthLockoutRepository(
            database_path=self.database_path,
            secret_key=self.secret_key,
            login_failure_window_minutes=login_failure_window_minutes,
            login_failure_limit_username=login_failure_limit_username,
            login_failure_limit_source=login_failure_limit_source,
            login_lockout_minutes=login_lockout_minutes,
        )
        self.unit_repository = UnitRepository(database_path=self.database_path)
        self.mfa = AuthMfaRepository(
            database_path=self.database_path,
            data_protector=data_protector or DataProtector(),
        )
        if initialize_runtime:
            self.initialize_runtime()

    def initialize_runtime(self) -> None:
        """Inicializa o banco, normaliza políticas e aplica o bootstrap explícito quando configurado."""

        init_database(database_path=self.database_path)
        self.bootstrap_admin_if_configured()

    def has_users(self) -> bool:
        """Informa se já existe ao menos um usuário cadastrado no sistema."""
        return self.users.has_users()

    def bootstrap_admin_if_configured(self) -> None:
        """Cria o administrador inicial quando as credenciais de bootstrap estão configuradas."""
        if self.has_users():
            return
        if BOOTSTRAP_ADMIN_USERNAME and BOOTSTRAP_ADMIN_PASSWORD:
            self.create_initial_admin(
                username=BOOTSTRAP_ADMIN_USERNAME,
                password=BOOTSTRAP_ADMIN_PASSWORD,
            )

    def create_initial_admin(self, *, username: str, password: str) -> User:
        """Cria o administrador inicial."""
        clean_username = username.strip().lower()
        self._validate_username(clean_username)
        password_hash = self.security.hash_password(self._validated_password(password))
        return self.users.create_initial_admin(
            username=clean_username,
            password_hash=password_hash,
        )

    def list_users(self, *, limit: int = 100, offset: int = 0) -> list[User]:
        """Lista os usuários."""
        return self.users.list_users(limit=limit, offset=offset)

    def count_users(self) -> int:
        """Conta os usuários cadastrados."""
        return self.users.count_users()

    def create_user(
        self,
        *,
        username: str,
        password: str,
        role: str,
        is_active: bool = True,
        unit_id: int | None = None,
    ) -> User:
        """Cria um usuário."""
        clean_username = username.strip().lower()
        self._validate_username(clean_username)
        self._validate_role(role)
        return self.users.create_user(
            username=clean_username,
            password_hash=self.security.hash_password(self._validated_password(password)),
            role=role,
            is_active=is_active,
            unit_id=unit_id,
        )

    def update_user(
        self,
        user_id: int,
        *,
        role: str,
        is_active: bool,
        new_password: str = "",
        unit_id: int | None = None,
        clear_unit: bool = False,
    ) -> User:
        """Atualiza um usuário."""
        current = self.get_user(user_id)
        if current is None:
            raise ValueError("Usuário não encontrado.")
        self._validate_role(role)
        if not is_active and current.role == ROLE_ADMIN and self.count_active_admins() <= 1:
            raise ValueError("O último administrador ativo não pode ser desativado.")
        if current.role == ROLE_ADMIN and role != ROLE_ADMIN and self.count_active_admins() <= 1:
            raise ValueError("O último administrador ativo não pode perder o papel de admin.")

        clean_password = new_password.strip()
        password_hash = ""
        if clean_password:
            password_hash = self.security.hash_password(self._validated_password(clean_password))

        user = self.users.update_user(
            user_id,
            role=role,
            is_active=is_active,
            password_hash=password_hash,
            unit_id=unit_id,
            clear_unit=clear_unit,
        )
        self.clear_login_throttles(username=user.username)
        self.revoke_user_sessions(user_id)
        return user

    # A-08: Gestão de unidades de atendimento ----------------------------------------

    def list_units(self, *, active_only: bool = False) -> list[Unit]:
        """Lista as unidades de atendimento."""
        return self.unit_repository.list_units(active_only=active_only)

    def get_unit(self, unit_id: int) -> Unit | None:
        """Obtém uma unidade pelo identificador."""
        return self.unit_repository.get_unit(unit_id)

    def create_unit(self, *, name: str) -> Unit:
        """Cria uma unidade de atendimento."""
        return self.unit_repository.create_unit(name=name)

    def update_unit(self, unit_id: int, *, name: str, is_active: bool) -> Unit:
        """Atualiza os dados de uma unidade de atendimento."""
        return self.unit_repository.update_unit(unit_id, name=name, is_active=is_active)

    def count_active_admins(self) -> int:
        """Conta quantos administradores ativos permanecem no sistema."""
        return self.users.count_active_admins()

    def has_permission(self, user: User, permission: str) -> bool:
        """Verifica se o usuário possui a permissão informada."""
        return permission in ROLE_PERMISSIONS.get(user.role, set())

    def get_user(self, user_id: int | None) -> User | None:
        """Obtém um usuário."""
        return self.users.get_user(user_id)

    def get_user_by_username(self, username: str) -> User | None:
        """Obtém o usuário pelo nome de usuário."""
        return self.users.get_user_by_username(username)

    def authenticate(
        self,
        *,
        username: str,
        password: str,
        source: str = "",
    ) -> AuthenticationResult:
        """Executa a autenticação de rotina interna."""
        clean_username = username.strip().lower()
        self.cleanup_expired_sessions()
        self.cleanup_login_throttles()

        locked_until = self.lockouts.get_locked_until(clean_username, source)
        if locked_until:
            return AuthenticationResult(
                user=None,
                status="locked",
                locked_until=locked_until,
                retry_after_seconds=self.lockouts.retry_after_seconds(locked_until),
            )

        active_user = self.users.get_active_user_with_password(clean_username)
        if active_user is None:
            self.security.fake_verify(password)
            locked_until = self.register_failed_login(clean_username, source)
            status = "locked" if locked_until else "invalid_credentials"
            return AuthenticationResult(
                user=None,
                status=status,
                locked_until=locked_until,
                retry_after_seconds=self.lockouts.retry_after_seconds(locked_until),
            )

        user, password_hash = active_user
        if not self.security.verify_password(password, password_hash):
            locked_until = self.register_failed_login(clean_username, source)
            status = "locked" if locked_until else "invalid_credentials"
            return AuthenticationResult(
                user=None,
                status=status,
                locked_until=locked_until,
                retry_after_seconds=self.lockouts.retry_after_seconds(locked_until),
            )

        self.clear_login_throttles(username=clean_username)
        return AuthenticationResult(user=user, status="success")

    def create_session(
        self,
        *,
        user: User,
        auth_stage: str = SESSION_STAGE_ACTIVE,
    ) -> tuple[str, Session]:
        """Cria uma sessão (opcionalmente já em ``mfa_pending``, sem permissões)."""
        return self.sessions.create_session(user=user, auth_stage=auth_stage)

    # MFA: segundo fator obrigatório (TOTP / RFC 6238) ------------------------------

    def is_mfa_enrolled(self, user: User) -> bool:
        """Informa se o usuário já concluiu o cadastro do segundo fator."""
        return self.mfa.is_enrolled(user.id)

    def initial_session_stage(self, user: User) -> str:
        """Define o estágio inicial da sessão pós-senha.

        Sempre ``mfa_pending``: o segundo fator é obrigatório para todos os papéis,
        tanto para confirmar o TOTP de quem já tem MFA quanto para forçar o cadastro
        de quem ainda não tem.
        """
        _ = user
        return SESSION_STAGE_MFA_PENDING

    def start_mfa_enrollment(self, user: User) -> tuple[str, list[str], str]:
        """Inicia o enrollment: gera segredo TOTP, códigos de backup e o SVG do QR.

        Retorna ``(secret, backup_codes, qr_svg)``. Nada é persistido aqui — o segredo
        e os códigos só viram estado ativo após a confirmação em :meth:`complete_mfa_enrollment`.
        """
        secret = two_factor.generate_totp_secret()
        backup_codes = two_factor.generate_backup_codes()
        uri = two_factor.provisioning_uri(
            secret,
            account_name=user.username,
            issuer=APP_TITLE,
        )
        return secret, backup_codes, two_factor.qr_svg(uri)

    def complete_mfa_enrollment(
        self,
        user: User,
        *,
        secret: str,
        code: str,
        backup_codes: list[str],
    ) -> MfaState | None:
        """Confirma o enrollment exigindo um código TOTP válido para o segredo proposto.

        Só persiste o primeiro cadastro quando o código confere; caso contrário, retorna ``None``.
        """
        if self.is_mfa_enrolled(user):
            return None
        if user.id is None or not two_factor.verify_totp(secret, code):
            return None
        backup_code_hashes = tuple(two_factor.hash_backup_code(c) for c in backup_codes)
        return self.mfa.upsert_enrollment(
            user.id,
            secret=secret,
            backup_code_hashes=backup_code_hashes,
        )

    def verify_mfa_challenge(self, user: User, code: str) -> bool:
        """Valida o segundo fator no login: aceita TOTP ou um código de backup de uso único."""
        if user.id is None:
            return False
        state = self.mfa.get_state(user.id)
        if state is None or not state.mfa_enabled:
            return False
        if two_factor.verify_totp(state.secret, code):
            return True
        # Hashes são salgados: não há como recalcular e comparar por igualdade.
        # Verifica o código contra cada hash armazenado e consome o que casar.
        matched_hash = next(
            (
                stored
                for stored in state.backup_code_hashes
                if two_factor.verify_backup_code(code, stored)
            ),
            None,
        )
        if matched_hash is None:
            return False
        return self.mfa.consume_backup_code_hash(user.id, matched_hash)

    def promote_session(self, session_id: int | None) -> Session | None:
        """Promove uma sessão ``mfa_pending`` para ``active`` após o segundo fator."""
        return self.activate_session(session_id)

    def reset_user_mfa(self, user_id: int | None) -> bool:
        """Zera o segundo fator de um usuário (recuperação administrativa).

        Remove o cadastro de MFA, forçando novo enrollment no próximo login. Necessário
        quando o usuário perde o dispositivo TOTP e os códigos de backup — não há
        autosserviço seguro para esse caso (seria um bypass do próprio MFA). É
        idempotente: retorna ``False`` se o usuário não tinha MFA cadastrado.
        """
        return self.mfa.clear_enrollment(user_id)

    def register_failed_mfa(self, username: str, source: str = "") -> str:
        """Registra falha do segundo fator no mesmo controle de lockout do login."""
        return self.lockouts.register_failed_login(username, source)

    def get_mfa_locked_until(self, username: str, source: str = "") -> str:
        """Obtém o instante de desbloqueio do segundo fator (compartilha o lockout de login)."""
        return self.lockouts.get_locked_until(username, source)

    def get_authenticated_session(self, token: str | None) -> AuthenticatedSession | None:
        """Obtém a sessão autenticada."""
        auth_session = self.sessions.get_authenticated_session(token)
        if auth_session is None:
            return None
        stage = auth_session.session.auth_stage
        # Sessões em mfa_pending são preservadas como estão: o segundo fator ainda não
        # foi confirmado, então a sessão NÃO deve ganhar permissões automaticamente.
        if stage not in (SESSION_STAGE_ACTIVE, SESSION_STAGE_MFA_PENDING):
            refreshed = self.activate_session(auth_session.session.id)
            if refreshed is None:
                return None
            auth_session = AuthenticatedSession(
                user=auth_session.user,
                session=refreshed,
                token=token or "",
            )
        if _parse_timestamp(auth_session.session.expires_at) <= _now_utc():
            self.destroy_session(token)
            return None
        return auth_session

    def get_session_by_id(self, session_id: int | None) -> Session | None:
        """Obtém a sessão pelo identificador."""
        return self.sessions.get_session_by_id(session_id)

    def touch_session(self, session: Session) -> None:
        """Atualiza uma sessão."""
        self.sessions.touch_session(session)

    def destroy_session(self, token: str | None) -> None:
        """Encerra a sessão."""
        self.sessions.destroy_session(token)

    def revoke_user_sessions(self, user_id: int | None, *, keep_session_id: int | None = None) -> None:
        """Revoga as sessões do usuário."""
        self.sessions.revoke_user_sessions(user_id, keep_session_id=keep_session_id)

    def cleanup_expired_sessions(self) -> None:
        """Limpa sessões expiradas ou temporárias."""
        self.sessions.cleanup_expired_sessions()

    def verify_user_password(self, user: User, password: str) -> bool:
        """Verifica a senha do usuário."""
        if user.id is None:
            return False
        password_hash = self.users.get_password_hash(user.id)
        if not password_hash:
            return False
        return self.security.verify_password(password, password_hash)

    def authenticate_reauth(
        self,
        *,
        user: User,
        password: str,
        source: str = "",
    ) -> AuthenticationResult:
        """Executa a autenticação de reautenticação."""
        clean_username = user.username.strip().lower()
        self.cleanup_login_throttles()

        locked_until = self.lockouts.get_reauth_locked_until(clean_username, source)
        if locked_until:
            return AuthenticationResult(
                user=None,
                status="locked",
                locked_until=locked_until,
                retry_after_seconds=self.lockouts.retry_after_seconds(locked_until),
            )

        if not self.verify_user_password(user, password):
            locked_until = self.register_failed_reauth(clean_username, source)
            status = "locked" if locked_until else "invalid_credentials"
            return AuthenticationResult(
                user=None,
                status=status,
                locked_until=locked_until,
                retry_after_seconds=self.lockouts.retry_after_seconds(locked_until),
            )

        self.clear_reauth_throttles(username=clean_username, source=source)
        return AuthenticationResult(user=user, status="success")

    def activate_session(self, session_id: int | None) -> Session | None:
        """Ativa a sessão."""
        return self.sessions.activate_session(session_id)

    def mark_session_reauthenticated(
        self,
        session_id: int,
        *,
        scope: str,
        reason: str,
        target_id: int = 0,
    ) -> Session | None:
        """Marca a sessão como reautenticada (A-05: armazena também o target_id)."""
        return self.sessions.mark_session_reauthenticated(
            session_id,
            scope=scope,
            reason_hash=self.hash_reason(reason),
            window_minutes=self.reauth_window_minutes,
            target_id=target_id,
        )

    def clear_session_reauthentication(self, session_id: int | None) -> Session | None:
        """Limpa o estado de reautenticação da sessão."""
        return self.sessions.clear_session_reauthentication(session_id)

    def is_session_reauthenticated(
        self,
        session: Session,
        *,
        scope: str,
        target_id: int = 0,
    ) -> bool:
        """Verifica se a sessão foi reautenticada (A-05: confere também o target_id).

        - target_id=0 indica escopo sem binding (audit:view, users:manage).
          A sessão precisa ter sido marcada com target_id=0 também — não casa com binding
          a outro target.
        - target_id>0 indica escopo sensível (patients:remove, receipts:view): a sessão só passa se foi
          reautenticada para EXATAMENTE este alvo. Reauth de A não libera remoção de B.
        """
        if session.auth_stage != SESSION_STAGE_ACTIVE:
            return False
        if session.reauth_scope != scope.strip():
            return False
        if session.reauth_target_id != max(0, int(target_id)):
            return False
        if not session.reauthenticated_until:
            return False
        return _parse_timestamp(session.reauthenticated_until) > _now_utc()

    def hash_reason(self, reason: str) -> str:
        """Calcula o hash de motivo."""
        clean_reason = reason.strip()
        if not clean_reason:
            return ""
        return self.security.sign_value(f"reauth-reason|{clean_reason}")[:24]

    def validate_csrf(self, session: Session, token: str) -> bool:
        """Valida o token CSRF."""
        return hmac.compare_digest(session.csrf_token, token or "")

    def create_setup_token(self, *, source: str) -> str:
        """Cria um token de configuração inicial com validade curta e uso único."""
        return self.setup_tokens.create_token(source=source)

    def validate_setup_token(self, *, source: str, token: str) -> bool:
        """Valida e consome o token de configuração inicial."""
        return self.setup_tokens.validate_token(source=source, token=token)

    def register_failed_login(self, username: str, source: str = "") -> str:
        """Registra falha de login."""
        return self.lockouts.register_failed_login(username, source)

    def clear_login_throttles(self, *, username: str = "", source: str = "") -> None:
        """Limpa os controles de limitação de login."""
        self.lockouts.clear_login_throttles(username=username, source=source)

    def register_failed_reauth(self, username: str, source: str = "") -> str:
        """Registra falha de reautenticação."""
        return self.lockouts.register_failed_reauth(username, source)

    def clear_reauth_throttles(self, *, username: str = "", source: str = "") -> None:
        """Limpa os controles de limitação da reautenticação."""
        self.lockouts.clear_reauth_throttles(username=username, source=source)

    def cleanup_login_throttles(self) -> None:
        """Limpa controles temporários ou expirados de limitação de login."""
        self.lockouts.cleanup_login_throttles()

    def _validate_username(self, username: str) -> None:
        """Valida o nome de usuário informado."""
        if len(username) < 4 or len(username) > 64:
            raise ValueError("O usuário deve possuir entre 4 e 64 caracteres.")
        allowed = set("abcdefghijklmnopqrstuvwxyz0123456789._-")
        if any(character not in allowed for character in username):
            raise ValueError("O usuário possui caracteres não permitidos.")

    def _validated_password(self, password: str) -> str:
        """Valida a senha informada."""
        self._validate_password(password)
        return password

    def _validate_password(self, password: str) -> None:
        """Valida a senha informada, limitando amplificação de PBKDF2 por senha gigante (B-03)."""
        # 128 caracteres bastam para entropia muito acima do necessário; o teto antigo de
        # 256 amplificava custo de PBKDF2 por tentativa, dando margem para DoS via senha
        # longa repetida.
        if len(password) < 12 or len(password) > 128:
            raise ValueError("A senha deve possuir entre 12 e 128 caracteres.")

    def _validate_role(self, role: str) -> None:
        """Valida o papel informado."""
        if role not in ROLE_OPTIONS:
            raise ValueError("O papel informado não é válido.")
