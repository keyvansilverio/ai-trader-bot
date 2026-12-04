#!/usr/bin/env bash
# Bootstrap idempotente para VM Ubuntu 24.04 LTS (OCI VM.Standard.A1.Flex ARM64 ou E2.1.Micro AMD64)
set -euo pipefail

echo "==> Verificando arquitetura e recursos..."
ARCH="$(uname -m)"
if [[ "$ARCH" != "aarch64" && "$ARCH" != "x86_64" ]]; then
  echo "Arquitetura não suportada: $ARCH" >&2
  exit 1
fi
echo "Arquitetura detectada: $ARCH"
free -h || true
df -h / || true

echo "==> Instalando Docker Engine e Docker Compose plugin..."
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y ca-certificates curl gnupg lsb-release sqlite3 openssl ufw
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo usermod -aG docker "${USER}" || true
else
  echo "Docker já instalado: $(docker --version)"
fi

echo "==> Preparando diretórios de dados (/data/ai-trader uid 10001) e backups (/data/backups)..."
sudo mkdir -p /data/ai-trader /data/backups
sudo chown -R 10001:10001 /data/ai-trader
sudo chmod 700 /data/ai-trader /data/backups

echo "==> Configurando UFW e firewall da VM (portas 22, 80, 443)..."
if command -v ufw >/dev/null 2>&1; then
  sudo ufw default deny incoming
  sudo ufw default allow outgoing
  sudo ufw allow 22/tcp
  sudo ufw allow 80/tcp
  sudo ufw allow 443/tcp
  sudo ufw --force enable || true
fi

if command -v iptables >/dev/null 2>&1; then
  for port in 80 443; do
    if ! sudo iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null; then
      sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport "$port" -j ACCEPT || true
    fi
  done
  if command -v netfilter-persistent >/dev/null 2>&1; then
    sudo netfilter-persistent save || true
  fi
fi

echo "==> Bootstrap OCI concluído. Se acabou de adicionar o usuário ao grupo docker, faça logout/login."
