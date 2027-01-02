# =============================================================================
# Presença Clínica — imagem de container para implantação em Linux
# =============================================================================
# Build multi-stage:
#   - builder: instala dependências em um virtualenv isolado.
#   - runtime: imagem enxuta com apenas o venv pronto + código + usuário não-root.
# O multi-stage mantém ferramentas de compilação fora da imagem final e reduz a
# superfície de ataque (sem compiladores/headers no runtime).
#
# Runtime alvo: Python 3.14.x (o README cita 3.14.3). Ajuste a tag se mudar.
#
# IMPORTANTE — CRIPTOGRAFIA EM REPOUSO:
# Em Linux não existe DPAPI; a aplicação usa o envelope de software AES-256-GCM
# (backend "software", selecionado automaticamente por APP_ENCRYPTION_BACKEND=auto).
# A criptografia fica LIGADA por padrão — todos os campos de PII vão cifrados
# para o banco. Forneça APP_SECRET_KEY forte: é dela que as chaves derivam,
# e sem ela os dados não decifram (guarde-a em cofre, no mesmo ciclo de backup).
# Veja .env.example / DEPLOY.md para os detalhes.
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1 — builder: compila/instala as dependências em um venv.
# -----------------------------------------------------------------------------
FROM python:3.15-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Cria o virtualenv que será copiado intacto para o runtime.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Instala dependências primeiro para aproveitar o cache de camadas do Docker.
# Somente artefatos binários avaliados para Python 3.14 x86-64.
COPY requirements-hashes.lock ./
RUN python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements-hashes.lock

# -----------------------------------------------------------------------------
# Stage 2 — runtime: imagem final, sem toolchain de build, rodando como não-root.
# -----------------------------------------------------------------------------
FROM python:3.15-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    # Dentro do container, Waitress precisa escutar em 0.0.0.0 para aceitar
    # conexões externas (127.0.0.1 só atenderia processos do próprio container).
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    # Criptografia em repouso ligada via envelope de software (Linux não tem DPAPI).
    APP_ENCRYPT_DATA_AT_REST=true \
    APP_ENCRYPTION_BACKEND=software

# Usuário não-root dedicado (sem shell de login, sem home com privilégio).
RUN groupadd --system presenca \
    && useradd --system --gid presenca --no-create-home --shell /usr/sbin/nologin presenca

# Copia o venv pronto do builder (sem ferramentas de compilação).
COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

# Copia o código da aplicação (o .dockerignore exclui data/, exports/, .env, etc.).
COPY app ./app
COPY assets ./assets
COPY main.py requirements.lock ./
COPY scripts/prepare_database.py scripts/review_retention.py scripts/check_receipts.py scripts/review_inventory.py scripts/grant_runtime.sql ./scripts/

# Diretórios de runtime gravados pela aplicação. Em produção, monte exports/ e a
# chave via volume (ver docker-compose.yml) para persistir fora da imagem.
RUN mkdir -p /app/data /app/exports \
    && chown -R presenca:presenca /app/data /app/exports

USER presenca

EXPOSE 8000

# HEALTHCHECK usa /health (liveness — sempre {"status":"ok"} se o processo subiu).
# Para readiness (checa PostgreSQL) use /readyz no orquestrador externo.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import http.client, os; c = http.client.HTTPConnection('127.0.0.1', int(os.getenv('APP_PORT', '8000')), timeout=4); c.request('GET', '/health'); raise SystemExit(c.getresponse().status != 200)"]

CMD ["python", "main.py"]
