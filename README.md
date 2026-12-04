# AI Trader Bot

Bot autônomo de trading multi-mercado (**Criptomoedas + Ações Americanas**) com backend em **FastAPI** e aplicativo Android em **Flutter** otimizado para **Samsung Galaxy Tab S8+**.

Inspirado no [HKUDS/AI-Trader](https://github.com/HKUDS/AI-Trader), combinando inteligência coletiva multi-agente, indicadores quantitativos determinísticos em NumPy, analista LLM opcional e uma camada rígida de proteção de capital (**RiskGuardian**).

> **Aviso de Risco Financeiro (Leia Antes de Usar Capital Real)**
>
> Este software é fornecido para fins **educacionais, de pesquisa e simulação (Paper Trading)**. Operações algorítmicas e automatizadas em mercados de criptomoedas e renda variável envolvem **risco substancial de perda financeira**, incluindo perda total do capital. Resultados passados em backtests ou paper trading **não garantem** retornos futuros.
>
> - **Modo Simulado por Padrão**: O sistema inicia com `DEFAULT_BROKER=paper` e `LIVE_TRADING_ENABLED=false`. Ordens reais (`binance_live`, `alpaca_live`) ficam **bloqueadas** por padrão.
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
- **Cripto (`crypto`)**: pares como `BTC/USDT`, `ETH/USDT`, `SOL/USDT` via REST público da Binance com fallback automático para Hyperliquid, cache TTL e cooldown em HTTP 429/5xx.
- **Ações EUA (`us_stock`)**: tickers como `AAPL`, `NVDA`, `MSFT`, `SPY` via `yfinance` com fallback opcional para Alpha Vantage (`ALPHA_VANTAGE_API_KEY`).
- **Backtest Lab (`POST /api/backtest`)**: simula exatamente a mesma cadeia `Indicadores -> SignalAggregator -> RiskGuardian -> Taxas/Slippage -> SL/TP` sobre dados históricos, retornando retorno total, Sharpe, win rate, profit factor, max drawdown e curva de patrimônio.

---

## Estrutura do Repositório

```text
ai-trader-bot/
├── backend/
│   ├── app/
│   │   ├── agents/          # Trend, MeanReversion, Breakout, LLM, Consensus
│   │   ├── api/             # FastAPI deps (Bearer auth) e rotas REST + WS /ws/live
│   │   ├── brokers/         # PaperBroker, BinanceBroker, AlpacaBroker, factory
│   │   ├── core/            # Settings (.env), watchlist padrão, taxas e slippage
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
├── android_app/             # App Flutter (Dark Financial Terminal PT-BR para Tab S8+)
├── infra/
│   ├── compose/             # docker-compose.yml (local) e docker-compose.oci.yml (Caddy + API)
│   ├── docker/              # api.Dockerfile (multi-arch non-root) e Caddyfile (TLS + headers)
│   └── oci/                 # Terraform Always Free + scripts (bootstrap, backup-db, smoke-test)
├── scripts/
│   └── security-audit.sh    # Auditoria consolidada (ruff, bandit, pip-audit, pytest, flutter, checkov, trivy)
├── docs/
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

### Como Ativar Binance Testnet (`binance_testnet`)
1. Crie chaves de API na [Binance Spot Testnet](https://testnet.binance.vision/).
2. Configure no `.env`:
   ```env
   DEFAULT_BROKER=binance_testnet
   BINANCE_API_KEY=sua_chave_testnet
   BINANCE_API_SECRET=seu_segredo_testnet
   BINANCE_TESTNET=true
   ```
3. Reinicie o backend ou selecione **Binance Testnet** em **Configurações** no app.

### Como Ativar Alpaca Paper (`alpaca_paper`)
1. Crie uma conta Paper Trading na [Alpaca](https://app.alpaca.markets/) e gere suas chaves Paper.
2. Configure no `.env`:
   ```env
   DEFAULT_BROKER=alpaca_paper
   ALPACA_API_KEY=sua_chave_paper
   ALPACA_API_SECRET=seu_segredo_paper
   ALPACA_PAPER=true
   ```
3. Reinicie o backend ou selecione **Alpaca Paper** em **Configurações** no app.

### Como Ativar Live Trading (`binance_live` / `alpaca_live` — Opt-In Duplo)
Por segurança, o sistema implementa uma **trava dupla obrigatória** para impedir acionamento acidental com dinheiro real:
1. **Lado do Servidor (`.env`)**: você deve definir explicitamente:
   ```env
   LIVE_TRADING_ENABLED=true
   ```
   Além das chaves reais correspondentes (`BINANCE_API_KEY`/`BINANCE_API_SECRET` com `BINANCE_TESTNET=false` ou `ALPACA_API_KEY`/`ALPACA_API_SECRET` com `ALPACA_PAPER=false`).
2. **Lado do Cliente (`PUT /api/config` ou app Tablet)**: o payload de configuração também precisa enviar `live_trading_enabled: true` junto com `broker: "binance_live"` ou `"alpaca_live"`.
   - Se apenas um dos lados estiver `false`, o backend recusa com **HTTP `403 Forbidden`** e o adaptador da corretora bloqueia a execução com `PermissionError`.
3. Mantenha sempre limites conservadores de `max_position_pct`, `max_daily_loss_pct`, `stop_loss_pct` e utilize o botão vermelho **KILL SWITCH** na barra superior do tablet para parar o bot e liquidar posições imediatamente em emergências.
