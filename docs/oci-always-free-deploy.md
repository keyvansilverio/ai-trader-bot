# Guia de Deploy na Oracle Cloud Infrastructure (OCI) — Plano Always Free

Este guia descreve como provisionar, endurecer e publicar o backend do **AI Trader Bot** com custo zero dentro das cotas **Always Free** da OCI, com TLS automático via **Caddy** e conexão segura com o aplicativo **Samsung Galaxy Tab S8+**.

---

## 1. Pré-requisitos e Cotas Always Free

Ao criar sua conta Oracle Cloud, selecione como **Home Region** a região mais próxima (ex.: `sa-saopaulo-1` para menor latência no Brasil ou `us-ashburn-1` para maior disponibilidade de instâncias). *Recursos Always Free só podem ser criados na Home Region.*

Recursos utilizados (100% dentro da cota Always Free):
- **Compute (`ampere_single`, padrão):** 1x `VM.Standard.A1.Flex` (Ampere ARM64) com **2 OCPUs e 12 GB de RAM** (ou até 4 OCPUs / 24 GB RAM).
  - *Fallback (`micro_single`):* caso a região esteja sem capacidade ARM64, altere `deployment_mode = "micro_single"` para usar 1x `VM.Standard.E2.1.Micro` (AMD64).
- **Block Volume:** Boot Volume (`50 GB`) + Block Volume dedicado para o banco SQLite WAL (`100 GB` em `/data/ai-trader`) = **150 GB** (dentro do limite gratuito de 200 GB).
- **Rede (VCN + Security List):** Apenas portas `22` (restrita ao seu IP `/32`), `80` (ACME HTTP-01) e `443` (HTTPS / WebSocket WSS via Caddy). **A porta `8000` da API nunca é exposta publicamente.**
- **Object Storage:** 1 bucket privado (`ai-trader-backups`, `NoPublicAccess`) para backups criptografados do SQLite (dentro dos 20 GB gratuitos).

---

## 2. Provisionamento Automatizado (OCI CLI + Terraform)

A stack Terraform está em [`infra/oci/terraform`](../infra/oci/terraform/main.tf) e já aplica hardening de instância (`is_pv_encryption_in_transit_enabled = true`, `are_legacy_imds_endpoints_disabled = true`), `sshd` endurecido, `unattended-upgrades`, UFW (`22/80/443`), Docker + Compose plugin e montagem automática do volume em `/data/ai-trader` com UID `10001`.

1. Autentique na OCI CLI na sua Home Region:
   ```bash
   oci session authenticate --region sa-saopaulo-1 --profile-name ai-trader
   ```
2. Copie e preencha `terraform.tfvars` com seu `compartment_ocid`, região e **seu IP público `/32`** em `ssh_allowed_cidr` (`curl -s ifconfig.me`):
   ```bash
   cd infra/oci/terraform
   cp terraform.tfvars.example terraform.tfvars
   # Edite terraform.tfvars com compartment_ocid e ssh_allowed_cidr="<SEU_IP>/32"
   terraform init
   terraform apply
   ```
3. Anote os outputs exibidos ao final (`app_public_ip`, `nip_io_domain`, `backup_bucket_name`, `object_storage_namespace`).

### Alternativa: Provisionamento Manual da VM

Caso prefira criar a VM Ubuntu 24.04 LTS pelo console web da OCI:
1. Libere na Security List apenas `22/tcp` (seu IP `/32`), `80/tcp` e `443/tcp`.
2. Conecte via SSH, clone o repositório e execute o bootstrap:
   ```bash
   git clone https://github.com/keyvansilverio/ai-trader-bot.git
   cd ai-trader-bot
   ./infra/oci/bootstrap-vm.sh
   ```

---

## 3. Domínio DNS ou `<IP-OCI>.nip.io` para HTTPS Automático

O Caddy ([`infra/docker/Caddyfile`](../infra/docker/Caddyfile)) emite e renova certificados **Let's Encrypt** automaticamente usando a variável `DOMAIN_NAME` e faz proxy reverso para `api:8000` (incluindo WebSockets `/ws/live` sobre `wss://`).

- **Opção A (Domínio próprio):** crie um registro DNS `A` (ex.: `trader.seudominio.com`) apontando para `app_public_ip` e defina `DOMAIN_NAME=trader.seudominio.com`.
- **Opção B (Zero configuração de DNS com `nip.io`):** use diretamente o domínio wildcard gratuito retornado pelo Terraform:
  ```text
  DOMAIN_NAME=<IP-OCI>.nip.io
  ```
  Exemplo: se o IP público da VM for `150.230.10.25`, use `DOMAIN_NAME=150.230.10.25.nip.io`. O Caddy emitirá um certificado TLS válido para `https://150.230.10.25.nip.io`.

---

## 4. Configuração do `.env` de Produção e Token de 48+ Bytes

Conecte-se à VM via SSH e crie o `.env` na raiz do repositório:

```bash
cd ~/ai-trader-bot
cp .env.example .env
chmod 600 .env
```

Gere um token criptográfico forte (48 bytes aleatórios) para `APP_API_TOKEN` e uma chave para criptografia dos backups (`BACKUP_ENCRYPTION_KEY`):

```bash
python3 -c 'import secrets; print("APP_API_TOKEN=" + secrets.token_urlsafe(48))'
python3 -c 'import secrets; print("BACKUP_ENCRYPTION_KEY=" + secrets.token_urlsafe(32))'
```

Preencha o `.env` da VM (substituindo `<IP-OCI>.nip.io` pelo seu domínio real ou `nip.io`):

```env
APP_ENV=production
DOMAIN_NAME=<IP-OCI>.nip.io
APP_API_TOKEN=<TOKEN_GERADO_48_BYTES>

TRUSTED_HOSTS=<IP-OCI>.nip.io,localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=https://<IP-OCI>.nip.io
TRUST_PROXY_HEADERS=true
RATE_LIMIT_ENABLED=true

DATABASE_PATH=/app/data/trader.db
TRADER_DATA_DIR=/data/ai-trader

DEFAULT_BROKER=paper
LIVE_TRADING_ENABLED=false

BACKUP_ENCRYPTION_KEY=<CHAVE_BACKUP_32_BYTES>
OCI_BACKUP_BUCKET=ai-trader-backups
OCI_BACKUP_NAMESPACE=<NAMESPACE_DO_TERRAFORM>
BACKUP_RETENTION_DAYS=14
```

> [!IMPORTANT]
> Em `APP_ENV=production`, a API recusa iniciar se `APP_API_TOKEN` tiver menos de 32 caracteres ou usar placeholders (`changeme`, `secret`, `test`, `default`, `token`), e bloqueia `*` em `CORS_ALLOWED_ORIGINS` e `TRUSTED_HOSTS`. Documentação `/docs` e `/redoc` também são desativadas em produção.

---

## 5. Subindo e Validando a Stack

Na raiz do repositório na VM OCI:

```bash
docker compose --env-file .env -f infra/compose/docker-compose.oci.yml up -d --build
```

> [!NOTE]
> O container `api` executa obrigatoriamente com `--workers 1` para evitar duplicação do loop autônomo do `TradingEngine` e conflitos de escrita no SQLite WAL.

Execute o smoke test apontando para a URL HTTPS pública:

```bash
source .env
./infra/oci/smoke-test.sh "https://${DOMAIN_NAME}" "${APP_API_TOKEN}"
```

O script verifica `/health/live`, `/health/ready`, headers de segurança (`Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`), bloqueio `401` sem token em `/api/dashboard` e acesso autenticado `200` com `Bearer`.

---

## 6. Backup Diário Criptografado via Cron

O script [`infra/oci/backup-db.sh`](../infra/oci/backup-db.sh) cria um snapshot consistente do SQLite WAL usando `sqlite3.Connection.backup()`, compacta com `gzip`, criptografa no cliente com **AES-256-CBC + PBKDF2** (`openssl enc -aes-256-cbc -salt -pbkdf2`), envia ao bucket privado OCI Object Storage e remove backups locais com mais de 14 dias (além da política de ciclo de vida de 30 dias para versões anteriores no bucket).

1. Teste manualmente:
   ```bash
   ./infra/oci/backup-db.sh
   ```
2. Agende no `crontab -e` (todo dia às 03:00 UTC):
   ```cron
   0 3 * * * /home/ubuntu/ai-trader-bot/infra/oci/backup-db.sh >> /data/backups/cron-backup.log 2>&1
   ```
3. Para restaurar um backup criptografado:
   ```bash
   openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
     -in ai_trader_YYYYMMDDTHHMMSSZ.db.gz.enc | gunzip > /tmp/trader_restored.db
   ```

---

## 7. Conectando o Samsung Galaxy Tab S8+ com Segurança

O aplicativo Android em `android_app/` aplica validação estrita de URL em builds **Release** (exigindo `https://` para servidores remotos), envia `Authorization: Bearer <token>` e `X-Request-ID`, e armazena o token no **Android Keystore** via `FlutterSecureStorage`.

### Opção 1: Configurar pela interface do App no Tab S8+
1. Instale o APK Release (`app-release.apk`) no tablet.
2. Abra a aba **Configurações** do app **AI Trader Bot**.
3. Em **URL do Servidor**, informe:
   ```text
   https://<IP-OCI>.nip.io
   ```
   *(ou `https://trader.seudominio.com` — nunca inclua barra no final).*
4. Em **Token da API**, cole exatamente o valor de `APP_API_TOKEN` configurado no `.env` do servidor OCI.
5. Desative o **Modo Demo Offline** e toque em **Testar Conexão**. O app conectará via HTTPS e abrirá o stream WebSocket seguro `wss://<IP-OCI>.nip.io/ws/live?token=...`.

### Opção 2: Compilar APK Release já apontando para a OCI
```bash
cd android_app
flutter build apk --release --dart-define=API_BASE_URL=https://<IP-OCI>.nip.io
```

---

## 8. Cuidados Operacionais Always Free

- **Regra de ociosidade (7 dias):** instâncias Always Free completamente ociosas podem ser reclamadas pela OCI. Os healthchecks do Caddy (`/health/ready`) e do container `api` mantêm atividade regular na VM.
- **Tráfego de saída:** a cota gratuita é de **10 TB/mês**.
- **Trava dupla para dinheiro real:** mantenha `LIVE_TRADING_ENABLED=false` no `.env` até concluir testes completos em `paper` / `binance_testnet` / `alpaca_paper`.
