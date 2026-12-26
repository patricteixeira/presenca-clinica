from __future__ import annotations

import atexit
import threading
import hashlib
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from app.config import APP_ENV, DATABASE_PATH, EXPORTS_DIR

try:  # pragma: no cover - validado em ambiente com dependências instaladas.
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
except ImportError:  # pragma: no cover
    psycopg = None
    sql = None
    dict_row = None
    ConnectionPool = None

if psycopg is not None:
    DatabaseError = psycopg.Error
    DatabaseIntegrityError = psycopg.errors.UniqueViolation
else:
    DatabaseError = RuntimeError
    DatabaseIntegrityError = RuntimeError

POOL_MAX_SIZE = max(1, int(os.getenv("APP_DB_POOL_MAX_SIZE", "10") or "10"))

RADIOTHERAPY_PROCEDURES = (
    ("03.04.01.036-7", "RADIOTERAPIA DE CABEÇA E PESCOÇO", 10),
    ("03.04.01.037-5", "RADIOTERAPIA DO APARELHO DIGESTIVO", 20),
    ("03.04.01.038-3", "RADIOTERAPIA DE TRAQUEIA, BRÔNQUIO, PULMÃO, PLEURA E MEDIASTINO", 30),
    ("03.04.01.039-1", "RADIOTERAPIA DE OSSOS/CARTILAGENS/PARTES MOLES", 40),
    ("03.04.01.040-5", "RADIOTERAPIA DE PELE", 50),
    ("03.04.01.041-3", "RADIOTERAPIA DE MAMA", 60),
    ("03.04.01.042-1", "RADIOTERAPIA DE CÂNCER GINECOLÓGICO", 70),
    ("03.04.01.044-8", "RADIOTERAPIA DE PÊNIS", 80),
    ("03.04.01.045-6", "RADIOTERAPIA DE PRÓSTATA", 90),
    ("03.04.01.047-2", "RADIOTERAPIA DO APARELHO URINÁRIO", 100),
    ("03.04.01.048-0", "RADIOTERAPIA DE OLHOS E ANEXOS", 110),
    ("03.04.01.050-2", "RADIOTERAPIA DE SISTEMA NERVOSO CENTRAL", 120),
    ("03.04.01.051-0", "RADIOTERAPIA ESTEREOTÁXICA", 130),
    ("03.04.01.052-9", "RADIOTERAPIA DE METÁSTASE EM SISTEMA NERVOSO CENTRAL", 140),
    ("03.04.01.053-7", "RADIOTERAPIA DE PLASMOCITOMA / MIELOMA /METÁSTASES EM OUTRAS LOCALIZAÇÕES", 150),
    ("03.04.01.054-5", "RADIOTERAPIA DE CADEIA LINFÁTICA", 160),
    ("03.04.01.055-3", "RADIOTERAPIA DE LINFOMA E LEUCEMIA", 170),
    ("03.04.01.056-1", "RADIOTERAPIA EM CORPO INTEIRO", 180),
    ("03.04.01.057-0", "RADIOTERAPIA DE QUELOIDE E GINECOMASTIA", 190),
    ("03.04.01.058-8", "RADIOTERAPIA DE DOENÇA BENIGNA", 200),
    ("03.04.01.017-0", "NARCOSE DE CRIANÇA (POR PROCEDIMENTO)", 210),
)


@dataclass(frozen=True)
class DatabaseTarget:
    """Destino PostgreSQL resolvido para runtime ou teste isolado."""

    url: str
    schema: str


class CursorProxy:
    """Adaptador mínimo para chamadas legadas que ainda esperam `lastrowid`."""

    def __init__(self, cursor, *, lastrowid: int | None = None) -> None:
        self._cursor = cursor
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor)


class ConnectionProxy:
    """Executa SQL PostgreSQL mantendo compatibilidade mínima com o SQLite legado."""

    _INSERT_WITH_ID_PATTERN = re.compile(
        r"^\s*INSERT\s+INTO\s+"
        r"(patients|attendance_records|users|sessions|audit_logs)\b",
        re.IGNORECASE,
    )

    def __init__(self, connection) -> None:
        self._connection = connection

    def execute(self, statement: str, parameters: tuple[object, ...] = ()):
        should_return_id = (
            self._INSERT_WITH_ID_PATTERN.search(statement) is not None
            and " RETURNING " not in statement.upper()
        )
        if should_return_id:
            statement = statement.rstrip().rstrip(";") + " RETURNING id"
        cursor = self._connection.execute(statement, parameters)
        if not should_return_id:
            return CursorProxy(cursor)
        row = cursor.fetchone()
        return CursorProxy(cursor, lastrowid=int(row["id"]) if row else None)

    def executemany(self, statement: str, values):
        cursor = self._connection.cursor()
        cursor.executemany(statement, values)
        return CursorProxy(cursor)

    def commit(self) -> None:
        return None


_POOL_LOCK = threading.Lock()
_POOLS: dict[str, Any] = {}
if ConnectionPool is not None:
    atexit.register(lambda: [pool.close() for pool in _POOLS.values()])


def ensure_runtime_paths(
    database_path: Path = DATABASE_PATH,
    exports_dir: Path = EXPORTS_DIR,
) -> None:
    """Garante apenas os diretórios locais usados fora do banco."""
    _ = database_path
    exports_dir.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_connection(
    database_path: Path = DATABASE_PATH,
    *,
    write_lock: bool = False,
) -> Iterator[ConnectionProxy]:
    """Obtém conexão PostgreSQL transacional."""
    active = _operation.get()
    if active is not None:
        yield _shared_connection(active, database_path, write_lock)
        return
    ensure_runtime_paths(database_path=database_path)
    target = _resolve_target(database_path)
    pool = _pool_for(target.url)
    with pool.connection() as raw_connection:
        with raw_connection.transaction():
            _set_search_path(raw_connection, target.schema)
            if write_lock:
                raw_connection.execute("SELECT pg_advisory_xact_lock(907712810)")
            yield ConnectionProxy(raw_connection)


_operation: ContextVar[tuple[Path, ConnectionProxy] | None] = ContextVar("operation", default=None)


def _shared_connection(active: tuple[Path, ConnectionProxy], path: Path, write_lock: bool) -> ConnectionProxy:
    target, connection = active
    if target != path:
        raise RuntimeError("Uma operação não pode alterar outra base.")
    if write_lock:
        connection.execute("SELECT pg_advisory_xact_lock(907712810)")
    return connection


def in_operation() -> bool:
    return _operation.get() is not None


@contextmanager
def business_transaction(path: Path) -> Iterator[None]:
    """Compartilha a transação entre os repositórios síncronos deste caso de uso."""
    if in_operation():
        raise RuntimeError("Transação de negócio já iniciada.")
    with get_connection(path) as connection, _bind_operation(path, connection):
        yield


@contextmanager
def _bind_operation(path: Path, connection: ConnectionProxy) -> Iterator[None]:
    token = _operation.set((path, connection))
    try:
        yield
    finally:
        _operation.reset(token)


def init_database(database_path: Path = DATABASE_PATH) -> None:
    """Inicializa o schema PostgreSQL."""
    ensure_runtime_paths(database_path=database_path)
    target = _resolve_target(database_path)
    _ensure_schema(target)
    with get_connection(database_path=database_path) as connection:
        for statement in _schema_statements():
            connection.execute(statement)
        _seed_radiotherapy_procedures(connection)
        _ensure_runtime_rows(connection)
        _ensure_audit_triggers(connection)


def check_database_available(database_path: Path = DATABASE_PATH) -> bool:
    """Readiness probe: confirma que o pool obtém conexão e executa ``SELECT 1``.

    Diferente de :func:`get_connection`, não abre transação nem ajusta search_path —
    é uma sondagem barata para o endpoint /readyz. Qualquer falha (banco fora do ar,
    pool esgotado, credenciais inválidas) é capturada e reportada como indisponível.
    """
    try:
        target = _resolve_target(database_path)
        with _pool_for(target.url).connection() as connection:
            connection.execute("SELECT 1").fetchone()
        return True
    except Exception:
        return False


def database_schema_exists(database_path: Path = DATABASE_PATH) -> bool:
    """Informa se o schema isolado já existe."""
    target = _resolve_target(database_path)
    with _pool_for(target.url).connection() as connection:
        row = connection.execute(
            "SELECT 1 FROM information_schema.schemata WHERE schema_name = %s",
            (target.schema,),
        ).fetchone()
    return row is not None


def drop_database_schema(database_path: Path) -> None:
    """Remove o schema de teste associado ao identificador local."""
    target = _resolve_target(database_path)
    if target.schema == "public":
        raise ValueError("O schema public não pode ser removido por teste.")
    assert sql is not None
    with _pool_for(target.url).connection() as connection:
        connection.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(target.schema))
        )
        connection.commit()


def vacuum_database(database_path: Path = DATABASE_PATH) -> None:
    """Restringe as estatísticas às tabelas migradas no esquema desta aplicação."""
    with get_connection(database_path=database_path) as connection:
        connection.execute("ANALYZE patients, attendance_records")


def require_restricted_database(database_path: Path = DATABASE_PATH) -> str:
    """Exige esquema migrado, conta limitada e identificação da chave já gravada."""
    with get_connection(database_path) as connection:
        row = connection.execute(
            """
            SELECT secret_fingerprint,
                rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication
                OR has_schema_privilege(current_schema(), 'CREATE')
                OR has_database_privilege(current_database(), 'CREATE')
                OR has_table_privilege('audit_logs', 'UPDATE,DELETE,TRUNCATE,TRIGGER')
                OR has_table_privilege('audit_chain_state', 'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
                OR has_table_privilege('attendance_records', 'DELETE,TRUNCATE,TRIGGER')
                OR has_column_privilege('attendance_records', 'patient_id', 'UPDATE')
                OR has_column_privilege('attendance_records', 'status', 'UPDATE')
                OR has_table_privilege('audit_runtime_state', 'INSERT,UPDATE,DELETE,TRUNCATE')
                OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid)
                AS excessive
            FROM pg_roles CROSS JOIN audit_runtime_state
            WHERE rolname = current_user AND id = 1
            """
        ).fetchone()
        connection.execute("SELECT access_reference, reset_until, notice FROM users LIMIT 0")
        connection.execute("SELECT last_totp_step FROM user_mfa LIMIT 0")
    if not row or row["excessive"] or not row["secret_fingerprint"]:
        raise RuntimeError("Verifique os privilégios da conta web e a preparação da base.")
    return row["secret_fingerprint"]


def validate_production_dsn(url: str) -> None:
    """Exige validação da identidade do PostgreSQL na conexão instalada."""
    if psycopg is None:
        raise RuntimeError("Driver PostgreSQL ausente.")
    try:
        from psycopg.conninfo import conninfo_to_dict
        options = conninfo_to_dict(url)
    except psycopg.Error:
        raise RuntimeError("Configuração de banco inválida.") from None
    host = str(options.get("host") or "")
    if options.get("sslmode") != "verify-full" or not host or host.startswith("/"):
        raise RuntimeError("PostgreSQL em produção exige host e sslmode=verify-full.")
    _validate_service_account(options)


def _validate_service_account(options: dict[str, Any]) -> None:
    allowed = {"host", "port", "user", "dbname", "sslmode", "sslcertmode", "gssencmode", "sslcert", "sslkey",
               "sslrootcert", "ssl_min_protocol_version", "connect_timeout", "application_name"}
    if set(options) - allowed or any(os.getenv(k) for k in ("PGPASSWORD", "PGPASSFILE", "PGSERVICE")):
        raise RuntimeError("Use identidade de serviço por certificado sem senha estática.")
    if str(options.get("user") or "").strip().lower() in {"", "postgres", "root", "admin"}:
        raise RuntimeError("Defina uma conta dedicada para o PostgreSQL.")
    if options.get("sslcertmode") != "require" or options.get("gssencmode") != "disable":
        raise RuntimeError("O PostgreSQL exige certificado do cliente e transporte TLS explícito.")
    if not all(str(options.get(key) or "").strip() for key in ("sslrootcert", "sslcert", "sslkey")):
        raise RuntimeError("Forneça CA, certificado e chave do cliente PostgreSQL.")
    minimum = options.get("ssl_min_protocol_version", os.getenv("PGSSLMINPROTOCOLVERSION", "TLSv1.2"))
    if minimum not in ("TLSv1.2", "TLSv1.3"):
        raise RuntimeError("A conexão PostgreSQL exige no mínimo TLS 1.2.")


def _resolve_target(database_path: Path = DATABASE_PATH) -> DatabaseTarget:
    if psycopg is None or ConnectionPool is None:
        raise RuntimeError(
            'Instale as dependências PostgreSQL com: pip install "psycopg[binary,pool]"'
        )
    path = Path(database_path)
    test_url = os.getenv("APP_TEST_DATABASE_URL", "").strip()
    if APP_ENV != "production" and path != DATABASE_PATH and test_url:
        return DatabaseTarget(url=test_url, schema=_schema_name_for_path(path))
    database_url = os.getenv("PRESENCA_DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("PRESENCA_DATABASE_URL não configurado para PostgreSQL.")
    if APP_ENV == "production":
        validate_production_dsn(database_url)
    return DatabaseTarget(url=database_url, schema="public")


def _schema_name_for_path(path: Path) -> str:
    digest = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:24]
    return f"pc_{digest}"


def _pool_for(database_url: str) -> Any:
    with _POOL_LOCK:
        return _open_or_reuse_pool(database_url)


def _open_or_reuse_pool(database_url: str) -> Any:
    pool = _POOLS.get(database_url)
    if pool is not None:
        return pool
    assert ConnectionPool is not None
    assert dict_row is not None
    options: dict[str, Any] = {"row_factory": dict_row, "connect_timeout": 4}
    if APP_ENV == "production":
        # A autenticação é por certificado. Impede desafio de senha e fallback para pgpass.
        options["require_auth"] = "none"
    pool = ConnectionPool(
        conninfo=database_url,
        min_size=0,
        max_size=POOL_MAX_SIZE,
        timeout=4,
        max_waiting=16,
        reconnect_timeout=5,
        kwargs=options,
        open=True,
    )
    _POOLS[database_url] = pool
    return pool


def _ensure_schema(target: DatabaseTarget) -> None:
    if target.schema == "public":
        return
    assert sql is not None
    with _pool_for(target.url).connection() as connection:
        connection.execute(
            sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(target.schema))
        )
        connection.commit()


def _set_search_path(connection, schema_name: str) -> None:
    assert sql is not None
    connection.execute("SET LOCAL lock_timeout = '3s'")
    connection.execute("SET LOCAL statement_timeout = '10s'")
    connection.execute(
        sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema_name))
    )


def _schema_statements() -> tuple[str, ...]:
    return (
        """
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
            full_name TEXT NOT NULL,
            document_id TEXT NOT NULL,
            document_id_lookup TEXT NOT NULL DEFAULT '',
            medical_record TEXT NOT NULL DEFAULT '',
            medical_record_lookup TEXT NOT NULL DEFAULT '',
            attendance TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT '',
            district TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT '',
            doctor TEXT NOT NULL DEFAULT '',
            bed TEXT NOT NULL DEFAULT '',
            appointment_datetime TEXT NOT NULL DEFAULT '',
            same_registration TEXT NOT NULL DEFAULT '',
            cns TEXT NOT NULL DEFAULT '',
            sex TEXT NOT NULL DEFAULT '',
            marital_status TEXT NOT NULL DEFAULT '',
            apac_number TEXT NOT NULL DEFAULT '',
            apac_validity TEXT NOT NULL DEFAULT '',
            birth_date TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            biometric_template TEXT,
            photo_data TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            anonymized_at TEXT NOT NULL DEFAULT ''
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS attendance_records (
            id INTEGER PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
            patient_id INTEGER NOT NULL REFERENCES patients (id),
            check_in_at TEXT NOT NULL,
            biometric_score DOUBLE PRECISION NOT NULL,
            biometric_mode TEXT NOT NULL,
            status TEXT NOT NULL,
            exported_file TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT ''
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS radiotherapy_procedures (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            display_order INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS patient_radiotherapy_procedures (
            patient_id INTEGER NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
            procedure_code TEXT NOT NULL REFERENCES radiotherapy_procedures (code),
            position INTEGER NOT NULL DEFAULT 0,
            linked_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (patient_id, procedure_code)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'admin',
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        # MFA (RFC 6238): segundo fator obrigatório por usuário. O segredo TOTP é cifrado
        # em repouso (DataProtector) e os códigos de backup ficam como hash SHA-256.
        """
        CREATE TABLE IF NOT EXISTS user_mfa (
            user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
            secret_ciphertext TEXT NOT NULL DEFAULT '',
            mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            enrolled_at TEXT NOT NULL DEFAULT '',
            backup_codes_json TEXT NOT NULL DEFAULT '[]'
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
            user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            token_digest TEXT NOT NULL UNIQUE,
            csrf_token TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            auth_stage TEXT NOT NULL DEFAULT 'active',
            reauthenticated_at TEXT NOT NULL DEFAULT '',
            reauthenticated_until TEXT NOT NULL DEFAULT '',
            reauth_scope TEXT NOT NULL DEFAULT '',
            reauth_reason_hash TEXT NOT NULL DEFAULT '',
            reauth_target_id INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
            actor_user_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL DEFAULT '',
            entity_id INTEGER,
            status TEXT NOT NULL,
            route TEXT NOT NULL DEFAULT '',
            source_hash TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            prev_hash TEXT NOT NULL DEFAULT '',
            event_hash TEXT NOT NULL DEFAULT ''
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS audit_chain_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            revision INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS audit_runtime_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            secret_fingerprint TEXT NOT NULL DEFAULT ''
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS login_throttles (
            scope_type TEXT NOT NULL,
            scope_key TEXT NOT NULL,
            failure_count INTEGER NOT NULL DEFAULT 0,
            first_failed_at TEXT NOT NULL,
            last_failed_at TEXT NOT NULL,
            locked_until TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (scope_type, scope_key)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS setup_tokens (
            token_id TEXT PRIMARY KEY,
            source_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS document_id_lookup TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS medical_record TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS medical_record_lookup TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS attendance TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS city TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS district TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS state TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS doctor TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS bed TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS appointment_datetime TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS same_registration TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS cns TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS sex TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS marital_status TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS apac_number TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS apac_validity TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS anonymized_at TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS photo_data TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS auth_stage TEXT NOT NULL DEFAULT 'active'",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS reauthenticated_at TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS reauthenticated_until TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS reauth_scope TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS reauth_reason_hash TEXT NOT NULL DEFAULT ''",
        # A-05: target_id binda a reautenticação a um alvo específico (ex.: patient_id).
        # 0 = sem binding (escopos read-only como audit:view). Operações destrutivas
        # passam o id concreto e checam igualdade antes de liberar.
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS reauth_target_id INTEGER NOT NULL DEFAULT 0",
        # MFA: migração compatível com bancos existentes (tabela criada acima via
        # CREATE TABLE IF NOT EXISTS; estas colunas garantem schemas mais antigos).
        "ALTER TABLE user_mfa ADD COLUMN IF NOT EXISTS last_totp_step BIGINT NOT NULL DEFAULT -1",
        "ALTER TABLE user_mfa ADD COLUMN IF NOT EXISTS secret_ciphertext TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE user_mfa ADD COLUMN IF NOT EXISTS mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE user_mfa ADD COLUMN IF NOT EXISTS enrolled_at TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE user_mfa ADD COLUMN IF NOT EXISTS backup_codes_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS prev_hash TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS event_hash TEXT NOT NULL DEFAULT ''",
        # M-11: o index sobre LOWER(full_name) era inútil porque full_name é cifrado em
        # repouso (LOWER do ciphertext não bate com nenhuma busca real). Removido do schema
        # e dropado em instâncias existentes para liberar espaço.
        "DROP INDEX IF EXISTS idx_patients_full_name_lower",
        "CREATE INDEX IF NOT EXISTS idx_attendance_check_in_at ON attendance_records (check_in_at DESC)",
        # FK sem índice não é indexada automaticamente no PostgreSQL: histórico do
        # paciente e folha de frequência filtram por patient_id em toda consulta.
        "CREATE INDEX IF NOT EXISTS idx_attendance_patient_id ON attendance_records (patient_id)",
        "CREATE INDEX IF NOT EXISTS idx_patient_radiotherapy_patient ON patient_radiotherapy_procedures (patient_id, position)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions (expires_at)",
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs (created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_actor_user_id ON audit_logs (actor_user_id)",
        "CREATE INDEX IF NOT EXISTS idx_login_throttles_locked_until ON login_throttles (locked_until)",
        "CREATE INDEX IF NOT EXISTS idx_setup_tokens_expires_at ON setup_tokens (expires_at)",
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_patients_document_id_lookup
        ON patients (document_id_lookup)
        WHERE document_id_lookup <> ''
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_patients_medical_record_lookup
        ON patients (medical_record_lookup)
        WHERE medical_record_lookup <> ''
        """,
        # A-07: garante no schema que uma origem só pode ter um token de bootstrap pendente.
        # O serviço já faz DELETE+INSERT, mas sob concorrência podiam coexistir; a UNIQUE
        # transforma o segundo INSERT em IntegrityError, prevenindo dois tokens válidos.
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_setup_tokens_source_hash "
        "ON setup_tokens (source_hash)",
        # A-08: RBAC horizontal — unidades de atendimento para escopo de acesso.
        # Um usuário não administrador sem unidade só vê pacientes sem unidade.
        """
        CREATE TABLE IF NOT EXISTS units (
            id INTEGER PRIMARY KEY GENERATED BY DEFAULT AS IDENTITY,
            name TEXT NOT NULL UNIQUE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TEXT NOT NULL
        )
        """,
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS unit_id INTEGER REFERENCES units(id)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS notice TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS notice_at TIMESTAMPTZ",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS reset_until TIMESTAMPTZ",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS context_hash TEXT NOT NULL DEFAULT ''",
        """
        CREATE TABLE IF NOT EXISTS photo_usage (
            actor INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            used_on DATE NOT NULL, quantity INTEGER NOT NULL, total INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS pending_approvals (
            operation TEXT NOT NULL, target INTEGER NOT NULL,
            actor INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            revision TEXT NOT NULL, expires TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (operation, target)
        )
        """,
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS access_reference TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS unit_id INTEGER REFERENCES units(id)",
        "CREATE INDEX IF NOT EXISTS idx_patients_unit_id ON patients(unit_id)",
        "CREATE INDEX IF NOT EXISTS idx_users_unit_id ON users(unit_id)",
        # M-03: índice cego de trigramas de nome para shortlist sem descriptografar a base.
        # full_name é cifrado; full_name_trigrams armazena HMACs de trigramas normalizados.
        # O índice GIN acelera containment (@>): O(1) DB vs O(n) descriptografias DPAPI.
        "ALTER TABLE patients ADD COLUMN IF NOT EXISTS full_name_trigrams TEXT[] NOT NULL DEFAULT '{}'",
        "CREATE INDEX IF NOT EXISTS idx_patients_full_name_trigrams ON patients USING GIN(full_name_trigrams)",
    )


def _seed_radiotherapy_procedures(connection: ConnectionProxy) -> None:
    connection.executemany(
        """
        INSERT INTO radiotherapy_procedures (code, name, display_order)
        VALUES (%s, %s, %s)
        ON CONFLICT(code) DO UPDATE SET
            name = excluded.name,
            display_order = excluded.display_order
        """,
        RADIOTHERAPY_PROCEDURES,
    )


def _ensure_runtime_rows(connection: ConnectionProxy) -> None:
    connection.execute(
        """
        INSERT INTO audit_chain_state (id, revision)
        VALUES (1, 0)
        ON CONFLICT(id) DO NOTHING
        """
    )
    connection.execute(
        """
        INSERT INTO audit_runtime_state (id, secret_fingerprint)
        VALUES (1, '')
        ON CONFLICT(id) DO NOTHING
        """
    )


def _ensure_audit_triggers(connection: ConnectionProxy) -> None:
    schema = connection.execute("SELECT current_schema() AS name").fetchone()["name"]
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
        raise RuntimeError("Esquema de auditoria inválido.")
    connection.execute(
        f"""
        CREATE OR REPLACE FUNCTION increment_audit_chain_revision()
        RETURNS trigger AS $$
        BEGIN
            UPDATE "{schema}".audit_chain_state
            SET revision = revision + 1
            WHERE id = 1;
            RETURN COALESCE(NEW, OLD);
        END;
        $$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
        """
    )
    connection.execute("REVOKE ALL ON FUNCTION increment_audit_chain_revision() FROM PUBLIC")
    for event in ("insert", "update", "delete"):
        trigger_name = f"trg_audit_logs_revision_{event}"
        connection.execute(f"DROP TRIGGER IF EXISTS {trigger_name} ON audit_logs")
        connection.execute(
            f"""
            CREATE TRIGGER {trigger_name}
            AFTER {event.upper()} ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION increment_audit_chain_revision()
            """
        )
