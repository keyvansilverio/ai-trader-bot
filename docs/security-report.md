# Relatório Executivo de Segurança — AI Trader Bot

> **Escopo:** Auditoria AppSec, Mobile Security (OWASP MASVS), IaC/Cloud Security (OCI Always Free) e Segurança Contínua sobre o monorepo `ai-trader-bot` (`backend/`, `android_app/`, `infra/`, `.github/workflows/`).  
> **Metodologia:** Análise estática (SAST), análise de composição de software (SCA), revisão de infraestrutura como código (IaC), verificação estática OWASP MASVS, bateria automatizada via `FastAPI TestClient` e testes de unidade/widget Flutter, além de smoke test em modo `APP_ENV=production`.

---

## 1. Resumo Executivo

O **AI Trader Bot** combina um motor autônomo multi-agente em Python/FastAPI com um terminal financeiro Flutter para **Samsung Galaxy Tab S8+**, preparado para execução local ou em nuvem **Oracle Cloud Infrastructure (OCI) Always Free** atrás de proxy reverso **Caddy** com TLS automático.

Todas as três camadas passaram por hardening defensivo e validação contínua automatizada em CI (`.github/workflows/ci.yml`) e no script local [`scripts/security-audit.sh`](../scripts/security-audit.sh):

| Domínio | Ferramenta / Controle Aplicado | Cobertura |
| :--- | :--- | :--- |
| **API Security (OWASP API Top 10)** | `pytest` + `TestClient` ([`test_security.py`](../backend/tests/test_security.py)) | 11 testes dedicados: validadores de produção, docs desativados em prod, headers/HSTS/`no-store`, `TrustedHost`, CORS restrito, limite de payload (`413`/`400`), rate limit (`429`), Bearer REST + `WS /ws/live`, trava dupla de live trading (`403`), validação NaN/negativos, sanitização de erros/logs e probes `/health/live` e `/health/ready` |
| **Backend SAST & Lint** | `bandit -r app -ll` + `ruff check app tests` | 6.333 linhas Python analisadas (0 achados Medium/High; 0 erros de lint) |
| **Backend & Mobile SCA** | `pip-audit` + `trivy fs --scanners vuln,misconfig,secret` | Dependências Python e Dart (`pubspec.lock`) sem vulnerabilidades conhecidas (`0` CVEs; `pytest`/`pytest-asyncio` atualizados para corrigir `PYSEC-2026-1845`) |
| **Mobile Security (OWASP MASVS)** | `flutter analyze`, `flutter test` ([`security_test.dart`](../android_app/test/security_test.dart)) + checks estáticos | Keystore (`FlutterSecureStorage`), `allowBackup="false"`, cleartext restrito a `src/debug/`, `validateServerBaseUrl` exigindo HTTPS em release para hosts remotos, sanitização PT-BR de erros, zero `print`/`debugPrint` de segredos |
| **IaC & Containers** | `checkov` + `trivy config infra` + `terraform validate` + `docker compose config` | Terraform OCI Always Free, `api.Dockerfile` non-root (`arm64`/`amd64`), Caddy TLS/headers, Docker Compose hardened e GitHub Actions com SHAs fixados |

---

## 2. Modelo de Ameaças (STRIDE & Fronteiras de Confiança)

```mermaid
flowchart LR
    Tab["Samsung Tab S8+ (Flutter Release APK)"] -->|"HTTPS / WSS TLS 1.2+ + Bearer Token"| Caddy["Caddy 2.11.9 Reverse Proxy (OCI :443)"]
    Caddy -->|"HTTP interno (:8000) + X-Real-IP + X-Forwarded-Proto"| API["FastAPI + Uvicorn (--workers 1, UID 10001)"]
    API -->|"SQL parametrizado (SQLite WAL)"| DB["SQLite WAL (/app/data -> Block Volume)"]
    API -->|"HTTPS REST Público / SDK"| Brokers["Binance / Hyperliquid / Yahoo / Alpaca"]
    Cron["Cron Backup (Host OCI)"] -->|"sqlite3.backup() + gzip + AES-256-CBC"| Bucket["OCI Object Storage (NoPublicAccess)"]
```

| Ameaça (STRIDE) | Ativo / Fronteira | Vetor de Risco | Mitigação Implementada |
| :--- | :--- | :--- | :--- |
| **Spoofing** | Autenticação REST (`/api/*`) e WebSocket (`/ws/live`), Host header | Acesso não autorizado em rede pública; `APP_API_TOKEN` fraco ou placeholder em produção; Host header spoofing. | `Settings._validate_security_settings` bloqueia startup com `APP_ENV=production` se `app_api_token` estiver vazio, `< 32` caracteres ou usar placeholders (`changeme`, `secret`, `test`, `default`, `token`, `dev-token`); `verify_api_token` usa comparação em tempo constante; `TrustedHostMiddleware` restringe `Host` (sem `*` em prod). |
| **Tampering** | Payloads JSON, parâmetros de ordens e esquema de URL no app Android | Payloads gigantes (JSON bomb), valores `NaN`/negativos, injeção de `Content-Length` inválido, manipulação de URL no Flutter (`javascript:`, `file:`, `user:pass@`). | `BodySizeLimitMiddleware` (`400` para `Content-Length` inválido, `413` acima de `1 MiB`) + Caddy `request_body { max_size 1MB }`; schemas Pydantic v2 validam tipos e limites; `validateServerBaseUrl` bloqueia esquemas perigosos, `userInfo`, query/fragment e caracteres de controle; queries SQLite em `database.py` usam SQL estático parametrizado. |
| **Repudiation** | Execução de ordens, `kill-switch`, alterações de config | Falta de rastreabilidade entre requisições HTTP e logs de eventos do bot. | `CorrelationIdMiddleware` valida/gera `X-Correlation-ID` e `X-Request-ID` (rejeitando CRLF injection), propagando via `ContextVar` para logs JSON estruturados e payloads de erro; app Flutter envia `X-Request-ID` em todas as chamadas. |
| **Information Disclosure** | Armazenamento no Tab S8+, stack traces, docs OpenAPI, backups | Token `api_token` em texto puro no `SharedPreferences`; backup ADB (`allowBackup`); `/docs` e `/openapi.json` expostos em prod; vazamento de Bearer token em logs/erros; tráfego HTTP sem TLS em release. | `FlutterSecureStore` (`FlutterSecureStorage` / Android Keystore) com migração que apaga a chave legada do `SharedPreferences`; `android:allowBackup="false"` e `android:fullBackupContent="false"`; `usesCleartextTraffic="true"` restrito a `src/debug/AndroidManifest.xml`; `validateServerBaseUrl` exige `https://` em release para servidores remotos; `docs_url=None` em prod; `SecretRedactionFilter` e `formatSafeApiError`; backups SQLite criptografados no cliente com `openssl enc -aes-256-cbc -pbkdf2`. |
| **Denial of Service** | Endpoints sensíveis (`/api/bot/*`, `/api/orders/*`, `/api/config`), container API | Rajadas de requisições ou criação de ordens em loop; consumo ilimitado de CPU/RAM; corrupção SQLite com múltiplos workers. | `RateLimitMiddleware` (`InMemorySlidingWindowLimiter` thread-safe com pruning: `20 req/min` em rotas sensíveis `POST/PUT/DELETE`, `120 req/min` padrão, isentando `/health/*`, `/api/health` e `OPTIONS`, emitindo `Retry-After`); `uvicorn --workers 1` para preservar exclusividade do `TradingEngine` e SQLite WAL; `docker-compose.oci.yml` com limites de CPU (`1.5`) e RAM (`1024M`). |
| **Elevation of Privilege** | Container Docker, instância OCI, live trading real | Container rodando como `root`; exposição direta da porta `8000`; SSH aberto para `0.0.0.0/0`; ativação acidental de ordens reais (`binance_live`/`alpaca_live`). | `api.Dockerfile` com `appuser` (`UID 10001`); Compose com `no-new-privileges:true`, `cap_drop: [ALL]`, `read_only: true` + `tmpfs` (`noexec,nosuid`); VCN/Security List e UFW liberam apenas `22` (CIDR restrito), `80` e `443` (porta `8000` nunca exposta); `sshd` com `PermitRootLogin no` e `PasswordAuthentication no`; IMDSv2 obrigatório (`are_legacy_imds_endpoints_disabled = true`); trava dupla obrigatória (`.env` + payload cliente) para live trading (`403 Forbidden`). |

---

## 3. Controles de Segurança Implementados

### 3.1 Backend (`backend/`)
1. **Configuração Fail-Closed para Produção (`app/core/config.py`):**
   - `app_env` (`development` | `test` | `production`), `is_production`, `docs_enabled` (`False` em produção).
   - `@model_validator` impede inicialização em `production` com `app_api_token` ausente, `< 32` caracteres ou placeholder, ou com `*` em `CORS_ALLOWED_ORIGINS` / `TRUSTED_HOSTS`.
2. **Pilha de Middlewares e Tratamento de Erros (`app/core/middleware.py`, `rate_limit.py`, `errors.py`, `logging.py`, `main.py`):**
   - `TrustedHostMiddleware` e `CORSMiddleware` (`allow_credentials=False`, métodos e headers explícitos).
   - `CorrelationIdMiddleware`, `SecurityHeadersMiddleware` (`nosniff`, `DENY`, `Referrer-Policy`, `Permissions-Policy`, `COOP`, `CORP`, `CSP`, `HSTS` em prod/HTTPS e `Cache-Control: no-store` em rotas sensíveis), `BodySizeLimitMiddleware` (`1 MiB`) e `RateLimitMiddleware`.
   - Handlers globais sanitizados em `errors.py` retornam `correlation_id` sem stack traces ou segredos, combinados com `SecretRedactionFilter` / `redact_secrets`.
3. **Probes e Persistência (`app/api/routes.py`, `app/db/database.py`):**
   - `GET /health/live` (`{"status": "alive"}`) e `GET /health/ready` (`{"status": "ready", "database_ok": true}` ou HTTP `503` em falha no SQLite).
   - Queries em `database.py` (`update_account`, `list_trades`, `list_signals`) refatoradas para SQL estático parametrizado (0 alertas `B608` no Bandit).

### 3.2 Mobile Flutter (`android_app/`)
1. **Armazenamento Seguro no Android Keystore (`lib/services/secure_storage.dart`):**
   - Interface `SecureStore` com `FlutterSecureStore` (`FlutterSecureStorage`) e `InMemorySecureStore` para testes.
   - `migrateLegacyToken` migra qualquer `api_token` legado do `SharedPreferences` para o Keystore e remove a chave em texto puro.
2. **Validação Estrita de URL e TLS em Release (`lib/services/url_validator.dart`):**
   - `validateServerBaseUrl(raw, isReleaseMode: kReleaseMode)` rejeita URLs vazias, esquemas perigosos, `userInfo`, query/fragment e impõe `https://` em builds Release para qualquer host remoto (ex.: `https://<ip>.nip.io` ou domínio próprio), liberando `http://127.0.0.1` / `http://localhost` apenas para `adb reverse`.
   - `buildWebSocketUri` converte `https://` → `wss://` e `http://` → `ws://` no caminho `/ws/live`.
3. **Sanitização de Erros e Hardening Android (`lib/services/error_sanitizer.dart`, `AndroidManifest.xml`):**
   - `formatSafeApiError` exibe mensagens PT-BR limpas sem expor `Bearer` tokens, headers ou URLs internas.
   - `src/main/AndroidManifest.xml` define `android:allowBackup="false"`, `android:fullBackupContent="false"` e remove `android:usesCleartextTraffic="true"` (mantido exclusivamente em `src/debug/AndroidManifest.xml`).
   - `settings_screen.dart` inclui o guia **Oracle Cloud (OCI HTTPS + Bearer Token)** para configuração segura no Samsung Tab S8+.

### 3.3 Infraestrutura OCI & CI/CD (`infra/`, `.github/workflows/ci.yml`)
1. **Container & Caddy (`infra/docker/`, `infra/compose/`):**
   - `api.Dockerfile` multi-stage `python:3.12-slim-bookworm` compatível com `linux/arm64` (OCI Ampere A1) e `linux/amd64`, usuário `appuser` (`UID 10001`), `--workers 1` e `HEALTHCHECK` em `/health/live`.
   - `Caddyfile` com TLS automático, headers defensivos, remoção de `Server` / `X-Powered-By`, `max_size 1MB` e healthcheck em `/health/ready`.
   - `docker-compose.yml` (bind local `127.0.0.1:8000`) e `docker-compose.oci.yml` (`caddy:2.11.9-alpine` + `api` com `no-new-privileges:true`, `cap_drop: [ALL]`, `read_only: true`, `tmpfs noexec,nosuid`, limites de CPU/RAM).
2. **Terraform OCI Always Free & Scripts (`infra/oci/`):**
   - `ampere_single` padrão (`VM.Standard.A1.Flex`, 2 OCPUs, 12 GB RAM) e fallback `micro_single` (`VM.Standard.E2.1.Micro`).
   - Security List restritiva (`22` via `var.ssh_allowed_cidr` default `203.0.113.0/32`, `80`, `443`, ICMP PMTUD; egress restrito a `443/80/53` TCP e `53/123` UDP); `is_pv_encryption_in_transit_enabled = true`, `are_legacy_imds_endpoints_disabled = true`; bucket privado `NoPublicAccess` com versionamento, eventos e ciclo de vida de 30 dias.
   - Exceções documentadas com `#checkov:skip` em `infra/oci/terraform/main.tf`: `CKV_OCI_2` (`backup_policy_id` depreciado no provider v6; backups via `backup-db.sh`), `CKV_OCI_3` e `CKV_OCI_9` (KMS CMK do OCI Vault gera custo fora da cota Always Free; mantida criptografia gerenciada pela Oracle + criptografia AES-256-CBC no cliente em `backup-db.sh`).
3. **CI/CD Hardened (`.github/workflows/ci.yml`):**
   - `permissions: contents: read`, todas as GitHub Actions fixadas por SHA completo de 40 caracteres e 5 jobs independentes (`api-tests`, `api-security`, `iac-security`, `mobile-tests`, `docker-build-check`).

---

## 4. Matriz de Conformidade OWASP

### 4.1 OWASP API Security Top 10 (2023)

| Categoria | Risco Aplicável | Controles Implementados | Evidência / Teste |
| :--- | :--- | :--- | :--- |
| **API1: Broken Object Level Authorization** | Manipulação/fechamento indevido de símbolos não normalizados | Normalização canônica de símbolos (`canonical_symbol`) no SQLite e nos brokers antes de persistir/consultar posições. | `test_manual_order_and_close_position_normalization` |
| **API2: Broken Authentication** | Acesso sem token, token fraco em prod, bypass em `/ws/live` | `verify_api_token` obrigatório em `/api/*` e `/ws/live` quando `APP_API_TOKEN` configurado; validador exige `>= 32` chars sem placeholders em `production`. | `test_bearer_auth_enforced_on_rest_and_websocket`, `test_production_config_rejects_weak_tokens_and_wildcards` |
| **API3: Broken Object Property Level Authorization** | Injeção de campos inválidos ou ativação silenciosa de live trading | Schemas Pydantic v2 tipados + dupla verificação servidor (`.env`) e cliente (`PUT /api/config`) para `binance_live`/`alpaca_live`. | `test_live_broker_double_lock_returns_403` |
| **API4: Unrestricted Resource Consumption** | JSON payloads gigantes, `Content-Length` forjado, brute-force/flood | `BodySizeLimitMiddleware` (`1 MiB`, `413`/`400`), Caddy `max_size 1MB`, `RateLimitMiddleware` (`20/min` sensível, `120/min` padrão). | `test_body_size_limit_and_invalid_content_length`, `test_rate_limiting_enforced_while_health_endpoints_stay_exempt` |
| **API5: Broken Function Level Authorization** | Execução de ordens reais ou endpoints administrativos sem autorização | Separação entre `public_router` (`/api/health`, `/health/live`, `/health/ready`) e `protected_router`; live trading bloqueado com `403` sem opt-in duplo. | `test_bearer_auth_enforced_on_rest_and_websocket`, `test_live_broker_double_lock_returns_403` |
| **API6: Unrestricted Access to Sensitive Business Flows** | Abuso automatizado de `/api/bot/*`, `/api/orders/*`, `/api/config` | Rate limiting estrito (`20/min`) em fluxos mutáveis sensíveis + `RiskGuardian` com kill switch, circuit breakers de drawdown/perda diária e cooldown. | `test_rate_limiting_enforced_while_health_endpoints_stay_exempt` |
| **API7: Server Side Request Forgery (SSRF)** | Manipulação de URLs de conectores ou servidores no cliente | Endpoints externos fixos no backend (`binance`, `hyperliquid`, `yfinance`, `alphavantage`, `alpaca`); `validateServerBaseUrl` restringe esquemas/hosts no app mobile. | `security_test.dart`, `price_fetcher.py` |
| **API8: Security Misconfiguration** | `/docs` aberto em prod, CORS `*`, headers ausentes, stack traces | `docs_enabled=False` em `production`; `CORS` sem `*` e `allow_credentials=False`; `TrustedHostMiddleware`; `SecurityHeadersMiddleware`; handlers sanitizados. | `test_docs_disabled_in_production_and_enabled_in_dev`, `test_security_headers_hsts_no_store_and_correlation_id_sanitization`, `test_cors_*`, `test_trusted_host_rejection` |
| **API9: Improper Inventory Management** | Exposição acidental de OpenAPI ou porta 8000 na internet | Contrato congelado em `docs/api_contract.md`; schema OpenAPI desativado em produção; Docker Compose OCI expõe somente Caddy `:80/:443`. | `test_docs_disabled_in_production_and_enabled_in_dev`, `docker-compose.oci.yml` |
| **API10: Unsafe Consumption of APIs** | HTTP 429/5xx em feeds de mercado ou valores não finitos | Cache TTL e cooldown automático no `PriceFetcher` com fallback Binance → Hyperliquid e `yfinance` → Alpha Vantage; rejeição `422` para `NaN` e valores negativos. | `test_validation_nan_negative_and_sanitized_errors_and_log_redaction`, `test_price_fetcher_*` |

### 4.2 OWASP MASVS (Mobile Application Security Verification Standard)

| Categoria MASVS | Requisito Aplicado | Implementação em `android_app/` | Verificação |
| :--- | :--- | :--- | :--- |
| **MASVS-STORAGE-1** | Armazenamento criptografado de credenciais | `FlutterSecureStore` (`FlutterSecureStorage` via Android Keystore) para `api_token` + limpeza automática de chaves legadas em `SharedPreferences`. | `security_test.dart` + `security-audit.sh` |
| **MASVS-STORAGE-2** | Bloqueio de backup ADB e vazamento na UI | `android:allowBackup="false"`, `android:fullBackupContent="false"` em `src/main/AndroidManifest.xml`; `formatSafeApiError` oculta detalhes brutos. | `AndroidManifest.xml` + `security_test.dart` |
| **MASVS-NETWORK-1** | Transporte seguro TLS obrigatório em release | `validateServerBaseUrl` exige `https://` em `kReleaseMode` para hosts remotos (liberando `127.0.0.1`/`localhost` para `adb reverse`); `usesCleartextTraffic="true"` isolado em `src/debug/`. | `url_validator.dart` + `security_test.dart` |
| **MASVS-CODE-2** | Ausência de logs sensíveis e validação de entrada | Zero ocorrências de `print`/`debugPrint` expondo tokens/credenciais em `android_app/lib/`; `X-Request-ID` adicionado às chamadas REST. | `security-audit.sh` + `api_client.dart` |

---

## 5. Resultados Consolidados Pós-Hardening

Resultados observados na execução local após todos os commits de hardening:

| Ferramenta / Suíte | Comando | Resultado Observado |
| :--- | :--- | :--- |
| **Ruff (Backend Lint)** | `backend/.venv/bin/ruff check app tests` | `All checks passed!` (`0` erros) |
| **Bandit (Backend SAST)** | `backend/.venv/bin/bandit -r app -ll` | `No issues identified.` (`0` Medium/High em `6.333` LOC) |
| **pip-audit (Backend SCA)** | `backend/.venv/bin/pip-audit` | `No known vulnerabilities found` |
| **Pytest (Segurança)** | `backend/.venv/bin/pytest -v tests/test_security.py` | `11 passed` |
| **Pytest (Suíte Completa)** | `backend/.venv/bin/pytest -v` | `42 passed` (`31` funcionais/estratégia + `11` de segurança) |
| **Flutter Analyze** | `cd android_app && flutter analyze` | `No issues found!` |
| **Flutter Test** | `cd android_app && flutter test` | `18 passed` (`security_test.dart` + `widget_test.dart`) |
| **Checkov (Infra)** | `checkov -d infra --skip-path terraform.tfvars --compact --quiet` | Terraform: `11 passed, 0 failed, 3 skipped` (`CKV_OCI_2`, `CKV_OCI_3`, `CKV_OCI_9`); Dockerfile: `9 passed, 0 failed` |
| **Checkov (CI/CD)** | `checkov -d .github/workflows --compact --quiet` | `131 passed, 0 failed, 0 skipped` |
| **Trivy Config & FS** | `trivy config infra` + `trivy fs --scanners vuln,misconfig,secret ... .` | `0` vulnerabilidades (`android_app/pubspec.lock`), `0` misconfigs (`api.Dockerfile`, `oci/terraform`), `0` segredos |
| **Auditoria Consolidada** | `./scripts/security-audit.sh --strict` | **`PASS: 17 \| FAIL: 0 \| SKIP: 0`** |
| **APK Release Android** | `cd android_app && flutter build apk --release` | `android_app/build/app/outputs/flutter-apk/app-release.apk` (`54.247.630` bytes / `52 MiB`) |

### Smoke Test em Modo Produção (`APP_ENV=production`, porta `8012`)

Executado contra `uvicorn app.main:app` com `APP_API_TOKEN` de 54 caracteres, `TRUSTED_HOSTS=127.0.0.1`, `CORS_ALLOWED_ORIGINS=https://trader.example.com` e SQLite temporário (`/tmp/aitrader_prod_smoke.db`, removido após o teste):

- `GET /health/live` → **HTTP `200`** (`{"status":"alive"}`)
- `GET /health/ready` → **HTTP `200`** (`{"status":"ready","database_ok":true}`)
- `GET /docs` → **HTTP `404`** (documentação interativa desabilitada em produção)
- `GET /api/dashboard` (sem token) → **HTTP `401`**
- `GET /api/dashboard` (com `Authorization: Bearer ...`) → **HTTP `200`** + headers `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `Referrer-Policy: strict-origin-when-cross-origin`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`

---

## 6. Checklist Pré-Produção OCI

- [ ] **Firewall & SSH OCI:** Preencher `ssh_allowed_cidr` em `infra/oci/terraform/terraform.tfvars` com `<SEU_IP_FIXO>/32` (nunca `0.0.0.0/0` em produção).
- [ ] **Domínio HTTPS & Caddy:** Definir `DOMAIN_NAME` no `.env` (domínio próprio com registro `A` ou `<IP_PUBLICO>.nip.io`) e confirmar emissão do certificado TLS Let's Encrypt pelo Caddy (`docker compose -f infra/compose/docker-compose.oci.yml logs caddy`).
- [ ] **Segredos Fortes no `.env` da VM:**
  - `APP_ENV=production`
  - `APP_API_TOKEN` aleatório com `>= 48` caracteres (`openssl rand -hex 32`)
  - `TRUSTED_HOSTS` e `CORS_ALLOWED_ORIGINS` explícitos (sem `*`)
  - `BACKUP_ENCRYPTION_KEY` aleatória para backups em `infra/oci/backup-db.sh`
- [ ] **Build Release do Tab S8+ apontando para OCI:** Compilar o APK com `--dart-define=API_BASE_URL=https://<seu-dominio-ou-ip>.nip.io` e inserir o `APP_API_TOKEN` na tela **Configurações** (persistido no Android Keystore).
- [ ] **Live Trading (Opcional):** Manter `DEFAULT_BROKER=paper` e `LIVE_TRADING_ENABLED=false` até validar o comportamento em Paper/Testnet; nunca habilitar live sem revisão explícita dos limites do `RiskGuardian`.
- [ ] **Backups & Auditoria Contínua:** Agendar `infra/oci/backup-db.sh` no `cron` do host OCI, validar restauração do snapshot e manter `./scripts/security-audit.sh --strict` verde antes de cada release.
