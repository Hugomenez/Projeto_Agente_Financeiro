#!/usr/bin/env bash
# Instala/atualiza o agente de gastos num servidor Ubuntu (Oracle Cloud, Google Cloud...).
# Roda sozinho pelo deploy/enviar.ps1. Pode rodar de novo quantas vezes quiser.
set -euo pipefail

APP_DIR="$HOME/agente-gastos"
SERVICE=agente-gastos
cd "$APP_DIR"

echo ">> Pacotes do sistema"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv sqlite3 >/dev/null

# Máquina pequena (menos de 2 GB)? Cria memória extra em disco para o Whisper não travar.
MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$MEM_MB" -lt 2000 ] && [ ! -f /swapfile ]; then
  echo ">> Pouca memória (${MEM_MB} MB): criando 2 GB de swap"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi
# Fora do bloco do swap: cada envio troca o .env do servidor pelo do PC.
if [ "$MEM_MB" -lt 2000 ] && ! grep -q '^WHISPER_MODEL=' .env; then
  printf '\nWHISPER_MODEL=base\n' >> .env
fi

echo ">> Ambiente Python"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo ">> Testes"
.venv/bin/python -m pytest -q

echo ">> Modelo de voz (baixa só na primeira vez)"
.venv/bin/python -c "import app.config; from app import speech; speech._get_model()"

echo ">> Serviço (liga sozinho e reinicia se cair)"
sudo tee /etc/systemd/system/$SERVICE.service >/dev/null <<EOF
[Unit]
Description=Agente de gastos (bot do Telegram)
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python -m app
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now $SERVICE >/dev/null 2>&1
sudo systemctl restart $SERVICE

echo ">> Backup diário do banco (meia-noite de Brasília, guarda 30 dias)"
mkdir -p "$APP_DIR/backups"
CRON="0 3 * * * sqlite3 $APP_DIR/data/gastos.db \".backup '$APP_DIR/backups/gastos-\$(date +\\%Y\\%m\\%d).db'\" && find $APP_DIR/backups -name 'gastos-*.db' -mtime +30 -delete"
{ crontab -l 2>/dev/null | grep -v 'agente-gastos/backups' || true; echo "$CRON"; } | crontab -

sleep 3
systemctl is-active --quiet $SERVICE && echo ">> PRONTO: bot rodando no servidor." \
  || { echo ">> ERRO: o serviço não subiu. Últimas linhas do log:"; sudo journalctl -u $SERVICE -n 30 --no-pager; exit 1; }
