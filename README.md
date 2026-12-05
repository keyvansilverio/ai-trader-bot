# AI Trader Bot

Bot autônomo de trading multi-mercado (**Criptomoedas + Ações B3 Brasil + Ações Americanas**) com backend em **FastAPI** e aplicativo Android em **Flutter** otimizado para **Samsung Galaxy Tab S8+**.

Inspirado no [HKUDS/AI-Trader](https://github.com/HKUDS/AI-Trader), combinando inteligência coletiva multi-agente, indicadores quantitativos determinísticos em NumPy, analista LLM opcional e uma camada rígida de proteção de capital (**RiskGuardian**).

> **Aviso de Risco Financeiro (Leia Antes de Usar Capital Real)**
>
> Este software é fornecido para fins **educacionais, de pesquisa e simulação (Paper Trading)**. Operações algorítmicas e automatizadas em mercados de criptomoedas e renda variável envolvem **risco substancial de perda financeira**, incluindo perda total do capital. Resultados passados em backtests ou paper trading **não garantem** retornos futuros.
>
> - **Modo Simulado por Padrão**: O sistema inicia com `DEFAULT_BROKER=paper` e `LIVE_TRADING_ENABLED=false`. Ordens reais (`toro_live`, `b3_mt5_live`, `mercadobitcoin_live`, `foxbit_live`, `binance_live`, `bybit_live`, `okx_live`, `kraken_live`) ficam **bloqueadas** por padrão.
> - **Sem Recomendação Financeira**: Sinais gerados pelos agentes técnicos ou por modelos LLM não constituem recomendação de investimento. Você é integralmente responsável por quaisquer ordens enviadas com fundos reais.

---

## Visão Geral da Arquitetura

### 1. Inteligência Multi-Agente (Inspirada no HKUDS/AI-Trader)
A cada ciclo (`tick`), o motor busca cotações e candles OHLCV atualizados e executa um comitê de agentes analíticos independentes (`backend/app/agents/`):
- **`TrendAgent`**: avalia alinhamento de médias exponenciais (EMA 9/21/50), histograma MACD e filtro de força de tendência ADX.
- **`MeanReversionAgent`**: identifica extremos de RSI (< 32 / > 68) e toques nas Bandas de Bollinger com proteção contra exaustão de tendência.
- **`BreakoutAgent`**: detecta rompimentos de máxima/mínima de 20 períodos confirmados por volume anormal (Volume Z-Score > 1,2).
- **`LLMAgent` (Opcional)**: analista compatível com APIs OpenAI/Gemini quando `use_llm_agent=true` e `LLM_API_KEY` configurada; caso contrário, retorna `HOLD` neutro com peso `0.0` e zero chamadas de rede.
- **`SignalAggregator` (Consenso)**: pondera os votos e gera um `ConsensusSignal` (`buy`, `sell` ou `hold`) com confiança de `0.0` a `1.0` e resumo explicativo.

### 2. RiskGuardian (Veto Obrigatório e Gestão de Risco)
Antes de qualquer ordem chegar à corretora, o `RiskGuardian` (`backend/app/risk/guardian.py`) tem **poder absoluto de veto** e aplica regras determinísticas:
- **Kill Switch**: bloqueia imediatamente todas as ordens novas quando ativo.
- **Disjuntores (Circuit Breakers)**: interrompe novas compras ao atingir `max_daily_loss_pct` ou `max_drawdown_pct`.
- **Limites de Exposição e Posições**: respeita `max_position_pct`, `max_total_exposure_pct` e `max_open_positions`.
- **Cooldown e Confiança Mínima**: exige `confidence >= min_signal_confidence` e respeita `cooldown_seconds` por ativo.
- **Margem Mínima vs. Custos**: veta operações cujo potencial não supere `2,5x` os custos de ida e volta (taxa + slippage).
- **Dimensionamento com ATR e Risco/Retorno**: calcula tamanho de posição adaptado à volatilidade (ATR), Stop-Loss, Take-Profit (mínimo `1.8:1` R:R) e Trailing Stop com High-Water Mark.

### 3. Mercados, Dados e Backtesting
- **Cripto (`crypto`)**: pares como `BTC/USDT`, `ETH/USDT`, `SOL/USDT` via REST público da Binance (`api.binance.com` com fallback automático para `data-api.binance.vision` e Hyperliquid em caso de geo-restrição HTTP 451 ou indisponibilidade), cache TTL e cooldown em HTTP 429/5xx.
- **Ações B3 Brasil (`b3_stock`)**: tickers como `PETR4`, `VALE3`, `ITUB4`, `BOVA11` via `yfinance` com sufixo automático `.SA` (`PETR4.SA`, etc.).
- **Ações EUA (`us_stock`)**: tickers como `AAPL`, `NVDA`, `MSFT`, `SPY` via `yfinance` com fallback opcional para Alpha Vantage (`ALPHA_VANTAGE_API_KEY`).
- **Backtest Lab (`POST /api/backtest`)**: simula exatamente a mesma cadeia `Indicadores -> SignalAggregator -> RiskGuardian -> Taxas/Slippage -> SL/TP` sobre dados históricos, retornando retorno total, Sharpe, win rate, profit factor, max drawdown e curva de patrimônio.

### 4. Diagrama de Infraestrutura (OCI Always Free + TLS + Backups + CI)

```mermaid
flowchart LR
    Tablet["Samsung Tab S8+ / Emulador ARM64"] -->|"HTTPS / WSS (443)"| SecurityList["OCI us-ashburn-1: VCN 10.0.0.0/16 (Security List 80/443 + SSH /32)"]
    SecurityList --> Caddy

    subgraph OCI_VM["VM.Standard.E2.1.Micro (Always Free)"]
        Caddy["Caddy (TLS Let's Encrypt + Security Headers)"] -->|"Proxy interno (porta 8000 não exposta)"| FastAPI["FastAPI api:8000"]
        FastAPI --> SQLite["SQLite WAL (/data/ai-trader)"]
        BackupScript["backup-db.sh (AES-256)"] -.->|"Snapshot criptografado"| SQLite
    end

    FastAPI -->|"Cotações e ordens"| ExternalAPIs["APIs Externas (Binance/Hyperliquid, yfinance/Alpha Vantage, Toro/Clear/Rico/XP MT5 Bridge, Mercado Bitcoin, Foxbit, OKX/Bybit/Kraken, LLM opcional)"]
    BackupScript -->|"Upload privado"| ObjectStorage["OCI Object Storage (ai-trader-backups, AES-256)"]

    subgraph CI["GitHub Actions CI (Pipeline Separado)"]
        Checks["Checkov + Trivy + pytest + ruff/bandit/pip-audit + flutter analyze/test"]
    end
```

### 5. Diagrama da Aplicação (Flutter Tablet + Backend FastAPI)

```mermaid
flowchart TD
    subgraph Mobile["Flutter App (Tab S8+ Dark Terminal)"]
        Screens["Telas (Dashboard / Mercado / Análises / Config)"] --> Controller["TraderController"]
        Controller --> ApiClient["ApiClient (REST)"]
        Controller --> WsService["WsService (/ws/live)"]
        Controller --> DemoSim["DemoSimulator (Modo Offline)"]
        Controller --> SecureStore["SecureStore (Android Keystore)"]
        ApiClient --> UrlValidator["url_validator (HTTPS em release)"]
        WsService --> UrlValidator
    end

    ApiClient -->|"REST HTTPS"| Middlewares["Middlewares de Segurança (CorrelationId, SecurityHeaders, TrustedHost, CORS, RateLimit, BodySizeLimit)"]
    WsService -->|"WSS /ws/live"| Middlewares

    subgraph Backend["Backend FastAPI (Python 3.12)"]
        Middlewares --> Routes["Routes (REST + WS + Bearer Auth)"]
        Routes --> Engine["TradingEngine"]
        Routes --> Backtester["BacktestRunner"]
        Engine --> PriceFetcher["PriceFetcher (Cotações e Candles)"]
        Engine --> Agents["Agentes (Trend, MeanReversion, Breakout, LLM opcional)"]
        Agents --> Aggregator["SignalAggregator (Consenso)"]
        Aggregator --> Guardian["RiskGuardian (Veto e ATR)"]
        Guardian --> Broker["BrokerAdapter (Paper / Toro MT5 / B3 MT5 / Mercado Bitcoin / Foxbit / Binance / OKX / Bybit / Kraken)"]
        Broker --> DB["Database (SQLite WAL)"]
        Engine --> DB
        Backtester --> PriceFetcher
        Backtester --> Aggregator
        Backtester --> Guardian
    end
```

### 6. Fluxo de um Ciclo de Decisão (`TradingEngine`)

```mermaid
sequenceDiagram
    participant Engine as TradingEngine
    participant Market as PriceFetcher
    participant Agents as Agentes (Trend/MeanRev/Breakout/LLM)
    participant Consensus as SignalAggregator
    participant Risk as RiskGuardian
    participant Broker as BrokerAdapter
    participant WS as Clientes WS (/ws/live)

    Engine->>Market: Buscar cotações e candles OHLCV (Quotes)
    Market-->>Engine: Quotes e histórico OHLCV atualizados
    Engine->>Agents: Avaliar features técnicos por ativo
    Agents-->>Consensus: Votos individuais (BUY / SELL / HOLD + confiança)
    Consensus-->>Engine: ConsensusSignal agregado
    Engine->>Risk: Validar limites, exposição, cooldown e ATR
    alt Sinal vetado pelo RiskGuardian
        Risk-->>Engine: Veto obrigatório (motivo registrado)
        Engine-->>WS: Evento BotEvent (sinal vetado / hold)
    else Ordem aprovada pelo RiskGuardian
        Risk-->>Engine: Ordem dimensionada (qtd, SL, TP)
        Engine->>Broker: Executar ordem (Paper / Testnet / Live opt-in)
        Broker-->>Engine: TradeRecord / posição atualizada
        Engine-->>WS: Evento BotEvent em tempo real
    end
```

---

## Estrutura do Repositório

```text
ai-trader-bot/
├── backend/
│   ├── app/
│   │   ├── agents/          # Trend, MeanReversion, Breakout, LLM, Consensus
│   │   ├── api/             # FastAPI deps (Bearer auth) e rotas REST + WS /ws/live
│   │   ├── brokers/         # Paper, Toro/B3 MT5 Bridge, Mercado Bitcoin, Foxbit, Binance, OKX, Bybit, Kraken e factory
│   │   ├── core/            # Settings (.env), cofre AES-256-GCM, watchlist, taxas e slippage
│   │   ├── db/              # SQLite WAL thread-safe + normalização de símbolos
│   │   ├── engine/          # TradingEngine (loop + SL/TP) e BacktestRunner
│   │   ├── market/          # PriceFetcher (Binance/Hyperliquid + yfinance/AlphaVantage)
│   │   ├── risk/            # RiskGuardian (vetos e dimensionamento ATR)
│   │   ├── strategy/        # Indicadores em NumPy puro (EMA, RSI, MACD, BB, ATR, ADX)
│   │   ├── main.py          # Entrypoint FastAPI + lifespan + CORS
│   │   └── models.py        # Schemas Pydantic v2 congelados
│   ├── tests/               # Suíte pytest (core, strategy/risk, backtester, API e OWASP security)
│   ├── pyproject.toml       # Configuração Ruff e metadados
│   └── requirements.txt
├── mt5_bridge/              # Servidor FastAPI Windows p/ MetaTrader 5 gratuito (Toro, Clear, Rico, XP, Genial)
├── android_app/             # App Flutter (Dark Financial Terminal PT-BR para Tab S8+)
├── infra/
│   ├── compose/             # docker-compose.yml (local) e docker-compose.oci.yml (Caddy + API)
│   ├── docker/              # api.Dockerfile (multi-arch non-root) e Caddyfile (TLS + headers)
│   └── oci/                 # Terraform Always Free + scripts (bootstrap, backup-db, smoke-test)
├── scripts/
│   ├── infra                # CLI local `infra add` / `infra del` / `infra status` (OCI Always Free)
│   ├── security-audit.sh    # Auditoria consolidada (ruff, bandit, pip-audit, pytest, flutter, checkov, trivy)
│   └── tab-s8-emulator.sh   # Criação/execução do emulador ARM64 do Galaxy Tab S8+ (2800x1752)
├── docs/
│   ├── images/              # Capturas de tela verificadas do emulador Tab S8+
│   ├── api_contract.md      # Contrato REST + WebSocket congelado
│   ├── oci-always-free-deploy.md  # Guia de deploy Oracle Cloud Always Free + Caddy HTTPS
│   └── security-report.md   # Modelo STRIDE, matrizes OWASP API/MASVS e resultados de auditoria
├── .env.example
└── README.md
```

---

## Como Rodar o Backend

### Opção A: Python Local (`venv`)

Pré-requisitos: Python 3.12+.

```bash
cd ai-trader-bot
cp .env.example .env

# Criar e ativar virtualenv (caso ainda não exista)
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt

# Iniciar servidor FastAPI acessível na rede local (porta 8000)
backend/.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
```

Verifique se o backend responde:
```bash
curl http://127.0.0.1:8000/api/health
```

Para rodar os testes automatizados do backend:
```bash
backend/.venv/bin/pytest backend/tests -v
```

### Opção B: Docker Compose (Local e Oracle Cloud OCI)

**Ambiente local (`127.0.0.1:8000`):**
```bash
cd ai-trader-bot
cp .env.example .env   # Opcional: personalize tokens e chaves no .env da raiz

docker compose --env-file .env -f infra/compose/docker-compose.yml up -d --build
```

- A API ficará disponível em `http://127.0.0.1:8000` (healthchecks em `/health/live` e `/health/ready`).
- Para acompanhar logs ou parar:
```bash
docker compose -f infra/compose/docker-compose.yml logs -f
docker compose -f infra/compose/docker-compose.yml down
```

**Produção na Oracle Cloud (OCI Always Free + Caddy HTTPS automático):**
- Consulte o guia completo em [docs/oci-always-free-deploy.md](docs/oci-always-free-deploy.md) e a stack Terraform/Compose em [`infra/oci/terraform/`](infra/oci/terraform/main.tf) e [`infra/compose/docker-compose.oci.yml`](infra/compose/docker-compose.oci.yml).
- **Gerenciamento rápido via CLI (`infra add` / `infra del`):**
  ```bash
  # Instalar o comando `infra` globalmente no PATH do usuário (~/.local/bin)
  ln -sf "$(pwd)/scripts/infra" ~/.local/bin/infra

  infra add          # Cria a VM/VCN/bucket na OCI Always Free + deploy Caddy TLS & API
  infra status       # Exibe outputs do Terraform, sessão OCI e healthcheck HTTPS
  infra del          # Destrói toda a infraestrutura OCI (use --purge-backups se o bucket tiver objetos)
  ```

---

## Como Instalar e Conectar no Samsung Galaxy Tab S8+

O aplicativo Flutter (`com.keyvansilverio.ai_trader_app`) foi desenhado em português (PT-BR) como um **Terminal Financeiro Dark** responsivo para a tela de 12,4" do **Galaxy Tab S8+** (com `NavigationRail` estendido em paisagem `>= 900dp`, `NavigationBar` em retrato, gráficos interativos `fl_chart`, feed de consenso multi-agente, ordem manual, Backtest Lab e **Modo Demo Offline**).

### 1. Gerar (se necessário) e Instalar o APK (`app-release.apk`)

Para gerar o APK padrão (com fallback seguro ou URL via `adb reverse` em `http://127.0.0.1:8000`):
```bash
cd android_app
flutter analyze
flutter test
flutter build apk --release
```

Para gerar o **APK Release apontando diretamente para sua VM na Oracle Cloud (HTTPS obrigatório)**:
```bash
cd android_app
flutter build apk --release --dart-define=API_BASE_URL=https://seu-dominio-ou-ip.nip.io
```
> **Segurança Mobile (OWASP MASVS):** Builds `release` bloqueiam URLs `http://` para servidores remotos (permitindo HTTP apenas em `127.0.0.1`/`localhost` para `adb reverse`). O `APP_API_TOKEN` é armazenado criptografado no **Android Keystore** via `FlutterSecureStorage`, com `android:allowBackup="false"`.

O arquivo gerado fica em:
`android_app/build/app/outputs/flutter-apk/app-release.apk`

**Instalação via cabo USB (`adb install`):**
1. No Galaxy Tab S8+, ative **Opções do desenvolvedor** e **Depuração USB**.
2. Conecte o tablet ao Mac via USB-C e autorize a depuração na tela do tablet.
3. Execute:
   ```bash
   adb devices
   adb install -r android_app/build/app/outputs/flutter-apk/app-release.apk
   ```

**Instalação por cópia direta (sem `adb`):**
1. Copie `android_app/build/app/outputs/flutter-apk/app-release.apk` para o tablet (via cabo USB, Google Drive, LocalSend ou AirDroid).
2. Abra o gerenciador de arquivos (**Meus Arquivos**) no Tab S8+, toque no APK e permita **Instalar apps desconhecidos** quando solicitado.

### 2. Conectar o Tablet ao Backend

#### Via Wi-Fi na mesma rede local (LAN)
1. Suba o backend no Mac escutando em `0.0.0.0:8000` (conforme mostrado acima).
2. Descubra o IP local do Mac:
   ```bash
   ipconfig getifaddr en0
   ```
   (ex.: `192.168.1.50`).
3. No app **AI Trader Bot** no Tab S8+, abra a aba **Configurações**:
   - Em **URL do Servidor**, informe `http://192.168.1.50:8000` (substitua pelo IP do seu Mac).
   - Se você definiu `APP_API_TOKEN` no `.env`, preencha o mesmo token em **Token da API**.
   - Toque em **Testar Conexão** para confirmar status `OK` e sincronizar o WebSocket `/ws/live`.

#### Via cabo USB (`adb reverse`) — ideal sem Wi-Fi ou com firewall restrito
1. Com o tablet conectado via USB e depuração USB ativa, redirecione a porta `8000` do tablet para o Mac:
   ```bash
   adb reverse tcp:8000 tcp:8000
   ```
2. Em **Configurações** no app do tablet, defina **URL do Servidor** como:
   ```text
   http://127.0.0.1:8000
   ```
3. Toque em **Testar Conexão**.

#### Modo Demo Offline (sem servidor)
- Para testar toda a interface, gráficos, execução de ciclos simulados, ordens manuais, backtest e Kill Switch diretamente no tablet sem precisar ligar o backend, ative a chave **Modo Demo Offline** em **Configurações** (ou pelo banner no topo).

---

## Teste Local: Emular o Samsung Tab S8+ (macOS / Apple Silicon)

Para testar o layout tablet (`2800x1752`, `340 dpi`, paisagem com `NavigationRail` estendido) sem o aparelho físico, utilize o script [`scripts/tab-s8-emulator.sh`](scripts/tab-s8-emulator.sh) com imagem **ARM64** nativa no Apple Silicon:

```bash
# Android Emulator ARM64 (perfil Tab S8+ 2800x1752) conectado à API OCI
./scripts/tab-s8-emulator.sh create
flutter emulators --launch AITrader_Tab_S8_Plus
cd android_app
flutter run -d emulator-5554 --dart-define=API_BASE_URL=https://ai-trader-129-80-126-10.sslip.io
```

- **Atalho em um único comando** (cria o AVD se necessário, aguarda o boot e inicia o app apontando para a OCI):
  ```bash
  ./scripts/tab-s8-emulator.sh all
  ```
- **Variante com backend local (`http://127.0.0.1:8000` via `adb reverse`)**:
  ```bash
  ./scripts/tab-s8-emulator.sh local
  ```
  *(Executa `adb -s <serial> reverse tcp:8000 tcp:8000` e inicia o Flutter apontando para `http://127.0.0.1:8000`.)*
- **Autenticação na OCI:** o valor de `APP_API_TOKEN` fica salvo localmente no arquivo gitignored `.oci-connection.local` — copie-o e cole no campo **Token da API** dentro da aba **Configurações** do app (armazenado no Android Keystore).
- **Serial do emulador:** o identificador `emulator-5554` pode variar caso haja outros emuladores/dispositivos conectados; confirme o serial ativo com `flutter devices` (ou `adb devices`).

![Emulador Tab S8+ conectado à API OCI](docs/images/tab-s8-emulator.png)

---

## Segurança e Como Ativar Corretoras (Testnet / Paper / Live Opt-In)

### Auditoria Contínua de Segurança, Relatório e Deploy OCI

- **Script consolidado de auditoria:** [`scripts/security-audit.sh`](scripts/security-audit.sh) — executa Ruff, Bandit (`-ll`), `pip-audit`, Pytest (segurança + completo), `flutter analyze`, `flutter test`, checks estáticos OWASP MASVS, higiene Git, Checkov (Terraform + Dockerfile + GitHub Actions) e Trivy (`config` + `fs`):
  ```bash
  ./scripts/security-audit.sh --strict
  ```
- **Relatório Executivo de Segurança:** [docs/security-report.md](docs/security-report.md) (modelo de ameaças STRIDE, matrizes OWASP API Top 10 e OWASP MASVS, scorecard consolidado e checklist pré-produção).
- **Guia de Deploy OCI Always Free:** [docs/oci-always-free-deploy.md](docs/oci-always-free-deploy.md) (Terraform `ampere_single`/`micro_single`, Caddy Let's Encrypt HTTPS, backups AES-256-CBC e conexão com o Tab S8+).

### Proteção da API (`APP_API_TOKEN` e `APP_ENV=production`)
Por padrão no `.env.example`, `APP_API_TOKEN=` fica vazio em `APP_ENV=development` para facilitar testes locais. Antes de publicar na OCI ou em redes compartilhadas:
1. Defina `APP_ENV=production`, `TRUSTED_HOSTS`, `CORS_ALLOWED_ORIGINS` explícitos (sem `*`) e um token forte (`>= 32` caracteres; recomendado `>= 48` caracteres via `openssl rand -hex 32`) no `.env`:
   ```env
   APP_ENV=production
   APP_API_TOKEN=seu-token-secreto-forte-aqui
   TRUSTED_HOSTS=seu-dominio-ou-ip.nip.io
   CORS_ALLOWED_ORIGINS=https://seu-dominio-ou-ip.nip.io
   ```
2. Em modo `production`, `/docs`, `/redoc` e `/openapi.json` são desativados automaticamente, todas as rotas `/api/*` (exceto `/api/health`, `/health/live` e `/health/ready`) exigem `Authorization: Bearer <APP_API_TOKEN>`, e o WebSocket `/ws/live` exige `?token=<APP_API_TOKEN>` (ou header Bearer).
3. Informe o mesmo token na tela **Configurações** do app Android (o app salva no Android Keystore).

### Corretoras Suportadas (Brasil + Cripto Global) e Cofre Criptografado AES-256-GCM

O backend suporta **14 modos de corretora** cobrindo simulação, contas Demo/Testnet gratuitas no Brasil e no exterior, e operação real em **Ações B3 (`b3_stock`)**, **Cripto (`crypto`)** e **Ações EUA (`us_stock`)**:

| Corretora | Provedor (`/api/brokers`) | Modos (`BrokerMode`) | Mercados | Observações |
|---|---|---|---|---|
| **Paper Trading** | — | `paper` | `crypto`, `b3_stock`, `us_stock` | Simulação local padrão sem risco financeiro. |
| **Toro Investimentos (MT5)** | `toro` | `toro_demo`, `toro_live` | `b3_stock` | Gratuito via terminal MetaTrader 5 + `mt5_bridge/` (`PETR4`, `VALE3`, `ITUB4`, `BOVA11`). |
| **B3 MT5 — Clear / Rico / XP / Genial** | `b3_mt5` | `b3_mt5_demo`, `b3_mt5_live` | `b3_stock` | Gratuito via MetaTrader 5 oficial da corretora + `mt5_bridge/` (sem taxa de plataforma). |
| **Mercado Bitcoin (API v4)** | `mercadobitcoin` | `mercadobitcoin_live` | `crypto` | Corretora brasileira (`api.mercadobitcoin.net/api/v4`); autenticação `login`/`password` + pares `*-BRL`. |
| **Foxbit (API v3)** | `foxbit` | `foxbit_live` | `crypto` | Corretora brasileira (`api.foxbit.com.br/rest/v3`); HMAC-SHA256 + pares `btcbrl`, `ethbrl`, `solbrl`, `usdtbrl`. |
| **Binance Spot / Testnet / US** | `binance` | `binance_testnet`, `binance_live` | `crypto` | HMAC-SHA256, sync de relógio, `LOT_SIZE`/`minNotional`, URL base opcional (ex.: `https://api.binance.us`). |
| **OKX V5 Demo / Live** | `okx` | `okx_demo`, `okx_live` | `crypto` | API V5 (`www.okx.com`) com header `x-simulated-trading: 1` no modo Demo; requer `Passphrase`. |
| **Bybit V5** | `bybit` | `bybit_testnet`, `bybit_live` | `crypto` | API Spot V5 (`api-testnet.bybit.com` / `api.bybit.com`) com detecção automática de geo-restrição (HTTP 403/451). |
| **Kraken Spot** | `kraken` | `kraken_live` | `crypto` | API Spot (`api.kraken.com`, HMAC-SHA512); possui apenas ambiente Live (sujeito à trava dupla). |

#### Como Usar Corretoras Brasileiras Gratuitas na B3 (`mt5_bridge/`)
As corretoras **Toro Investimentos**, **Clear**, **Rico**, **XP** e **Genial** disponibilizam gratuitamente o terminal **MetaTrader 5** para B3 (com conta Demo gratuita e corretagem zero para ações com RLP ativo conforme política vigente):
1. Ative o **MetaTrader 5** no portal da sua corretora e faça login no terminal Windows (habilitando **Algo Trading**).
2. No mesmo PC/VPS Windows, suba o servidor ponte em [`mt5_bridge/README.md`](mt5_bridge/README.md) (`MT5_BRIDGE_TOKEN` + `MT5_BRIDGE_SECRET` via Tailscale, túnel SSH reverso ou proxy HTTPS).
3. No **Samsung Tab S8+**, selecione `toro` ou `b3_mt5` no card **Integração com Corretoras (Cofre AES-256)** e preencha **Bridge Token**, **Bridge Secret** e **URL do Bridge MT5**.

#### Configurar e Testar Chaves pelo Samsung Tab S8+ (Cofre AES-256)
Não é necessário editar arquivos `.env` manualmente para trocar ou testar credenciais de corretoras:
1. No servidor (`.env`), defina uma chave mestra forte em `CREDENTIALS_ENCRYPTION_KEY` (ex.: `openssl rand -hex 32`; caso omitida em dev, o backend usa derivação a partir de `APP_API_TOKEN` ou segredo efêmero em memória — em produção na OCI defina `CREDENTIALS_ENCRYPTION_KEY` no `.env` para persistir o cofre entre reinícios).
2. No aplicativo do **Samsung Tab S8+**, abra a aba **Configurações** e acesse o card **Integração com Corretoras (Cofre AES-256)**:
   - Selecione uma das **8 corretoras** (**Toro**, **B3 MT5 (Clear/Rico/XP/Genial)**, **Mercado Bitcoin**, **Foxbit**, **Binance**, **OKX**, **Bybit** ou **Kraken**). O badge indica se há chave salva (`Testnet OK` / `Live OK`) e exibe apenas a versão mascarada da chave (segredos e passphrases nunca são retornados pela API).
   - Os campos adaptam-se automaticamente à corretora selecionada: **Bridge Token / Bridge Secret / URL do Bridge MT5** (`toro`, `b3_mt5`), **Login API v4 / Password API v4** (`mercadobitcoin`), ou **API Key / API Secret** (+ **Passphrase** para `okx`, + **URL Base Opcional**).
   - Toque em **Salvar Chaves** para criptografar os segredos via **AES-256-GCM** (PBKDF2-HMAC-SHA256 com 200.000 iterações) no SQLite e recarregar o motor automaticamente, **Testar Corretora** para verificar conectividade, latência em ms, autenticação e saldos, ou **Remover Chaves** para apagar as credenciais do cofre.
3. Para selecionar o modo ativo do bot, utilize o seletor de corretora em **Configurações** (`Paper`, `Toro Demo`, `B3 MT5 Demo`, `Binance Testnet`, `OKX Demo`, `Bybit Testnet` ou os modos `*_live`).

> **Comportamento de Geo-Restrição na OCI (`us-ashburn-1` / EUA):**
> A VM Always Free da Oracle Cloud fica nos EUA (`us-ashburn-1`), onde a API global da Binance (`api.binance.com` e `testnet.binance.vision`) e alguns endpoints globais podem retornar **HTTP 451** (ou HTTP 403) por restrição geográfica de IP americano:
> - **Na OCI (EUA):** cotações públicas cripto continuam funcionando normalmente via fallback automático para **`data-api.binance.vision`** (e Hyperliquid) e ações B3 via **`yfinance` (`.SA`)**, enquanto **Toro / B3 MT5 Bridge**, **Mercado Bitcoin**, **Foxbit**, **OKX (`okx_demo` / `okx_live`)**, **Kraken (`kraken_live`)** e **Binance.US** (`https://api.binance.us` na URL base opcional) operam a partir da OCI. O teste de conexão detecta HTTP 451/403 e sinaliza `geo_restricted: true` com banner explicativo no tablet.
> - **No Brasil / Backend Local:** a **Binance global e Binance Spot Testnet** (`api.binance.com` / `testnet.binance.vision`), **Toro/Clear/Rico/XP MT5**, **Mercado Bitcoin** e **Foxbit** funcionam diretamente sem restrição geográfica.

### Como Ativar Live Trading (`*_live` — Opt-In Duplo)
Por segurança, o sistema implementa uma **trava dupla obrigatória** para impedir acionamento acidental com dinheiro real em qualquer dos 8 modos reais (`toro_live`, `b3_mt5_live`, `mercadobitcoin_live`, `foxbit_live`, `binance_live`, `bybit_live`, `okx_live`, `kraken_live`):
1. **Lado do Servidor (`.env`)**: você deve definir explicitamente:
   ```env
   LIVE_TRADING_ENABLED=true
   ```
   Além de possuir credenciais reais salvas no cofre AES-256-GCM (via Tab S8+) ou definidas no `.env` (`TORO_BRIDGE_*`, `B3_MT5_BRIDGE_*`, `MERCADOBITCOIN_API_*`, `FOXBIT_API_*`, `BINANCE_API_*`, `OKX_API_*`, `BYBIT_API_*` ou `KRAKEN_API_*`).
2. **Lado do Cliente (`PUT /api/config` ou app Tablet)**: o app exige **confirmação dupla** antes de enviar `live_trading_enabled: true` junto com `broker` em modo `*_live`.
   - Se apenas um dos lados estiver `false`, o backend recusa com **HTTP `403 Forbidden`** e o adaptador da corretora bloqueia a execução de ordens com `PermissionError`.
3. Mantenha sempre limites conservadores de `max_position_pct`, `max_daily_loss_pct`, `stop_loss_pct` e utilize o botão vermelho **KILL SWITCH** na barra superior do tablet para parar o bot e liquidar posições imediatamente em emergências.
