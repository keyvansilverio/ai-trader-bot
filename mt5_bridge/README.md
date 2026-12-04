# MT5 Bridge — Automação B3 Gratuita (Toro, Clear, Rico, XP, Genial)

Este serviço FastAPI roda no **Windows** (PC local ou VPS Windows) ao lado do terminal **MetaTrader 5** oficial e gratuito fornecido pelas corretoras brasileiras **Toro Investimentos**, **Clear**, **Rico**, **XP** e **Genial**, permitindo que o backend Linux (OCI) ou o tablet **Samsung Tab S8+** enviem ordens reais ou Demo na B3 (`PETR4`, `VALE3`, `ITUB4`, `BOVA11`, etc.).

## 1. Pré-requisitos (Corretora Brasileira Gratuita)

1. Abra conta gratuita (sem taxa de corretagem para ações/B3 com RLP ativo, conforme política vigente da corretora) na **Toro Investimentos**, **Clear**, **Rico**, **XP** ou **Genial**.
2. No portal da corretora, solicite a ativação do **MetaTrader 5** (Conta Demo e/ou Produção).
3. Instale e faça login no **MetaTrader 5** no Windows e habilite **Algo Trading** (Negociação Automatizada) na barra superior.

## 2. Instalação e Execução no Windows

```powershell
cd mt5_bridge
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

set MT5_BRIDGE_TOKEN=gere-um-token-aleatorio-forte-aqui
set MT5_BRIDGE_SECRET=gere-um-segredo-aleatorio-forte-aqui
set MT5_BRIDGE_HOST=127.0.0.1
set MT5_BRIDGE_PORT=8090

uvicorn mt5_bridge:app --host %MT5_BRIDGE_HOST% --port %MT5_BRIDGE_PORT%
```

> **Segurança:** Nunca exponha a porta `8090` sem TLS na internet pública. Use **Tailscale**, túnel **SSH reverso** para a VM OCI ou proxy **HTTPS (Caddy/Nginx)** com TLS.

## 3. Configuração no App Android (Samsung Tab S8+)

1. Abra **Ajustes → Integração com Corretoras (Cofre AES-256)**.
2. Selecione **Toro Investimentos (MT5)** (`toro`) ou **B3 MT5 — Clear/Rico/XP/Genial** (`b3_mt5`).
3. Preencha:
   - **Bridge Token**: valor de `MT5_BRIDGE_TOKEN`
   - **Bridge Secret**: valor de `MT5_BRIDGE_SECRET`
   - **URL do Bridge MT5**: ex. `https://seu-mt5-bridge.exemplo.com` ou `http://100.x.x.x:8090` (via Tailscale)
4. Clique em **Salvar Chaves** e depois em **Testar Corretora**.

## 4. Endpoints do Bridge

- `GET /health` — status básico do processo Bridge
- `GET /account` — saldo, patrimônio (`BRL`) e margem livre do terminal MT5
- `GET /positions` — posições abertas na B3
- `POST /order` — envia ordem a mercado (`symbol`, `side`, `quantity`, `stop_loss`, `take_profit`)
- `DELETE /positions/{symbol}` — encerra posição aberta na B3
