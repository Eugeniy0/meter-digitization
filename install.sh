#!/usr/bin/env bash
# Автономная установка на чистую Debian 13.7 (2 ядра / 4 ГБ ОЗУ / 15 ГБ SSD).
# Запуск: sudo REPO_URL=... bash install.sh
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/your-team/meter-digitization.git}"
APP_DIR="${APP_DIR:-/opt/meter-digitization}"
RUN_USER="${SUDO_USER:-$USER}"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
PY="$APP_DIR/.venv/bin/python"

say() { printf '\n[install] %s\n' "$1"; }

say "Обновление списков пакетов"
sudo apt-get update -y

say "Установка системных зависимостей"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  git curl ca-certificates python3 python3-venv python3-pip \
  tesseract-ocr libgl1 libglib2.0-0 build-essential

say "Загрузка исходного кода из репозитория"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" pull --ff-only
else
  sudo mkdir -p "$APP_DIR"
  sudo chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR"
  git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"

say "Создание виртуального окружения и установка Python-зависимостей"
python3 -m venv .venv
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r requirements.txt

say "Создание администратора и демо-данных"
"$PY" scripts/seed_admin.py
"$PY" scripts/seed_demo.py

# Скрипт может быть запущен через sudo: возвращаем владельцу проекта его файлы,
# чтобы сервис мог писать в data/, а opencode мог редактировать код.
sudo chown -R "$RUN_USER":"$RUN_USER" "$APP_DIR"

say "Установка ИИ-агента opencode"
sudo -u "$RUN_USER" -H bash -c 'curl -fsSL https://opencode.ai/install | bash'
OPENCODE_BIN="$RUN_HOME/.opencode/bin/opencode"
if [ ! -x "$OPENCODE_BIN" ]; then
  echo "Ошибка: opencode не установлен в $OPENCODE_BIN" >&2
  exit 1
fi
"$OPENCODE_BIN" --version

say "Запуск opencode в CLI с заданным промтом (ИИ-агент ТЗ)"
# Агент проверяет и при необходимости исправляет три функциональных модуля:
# 1) модуль выявления аномалий; 2) экспорт CSV/Excel; 3) справочник приборов в UI.
set +e
sudo -u "$RUN_USER" -H env PATH="$RUN_HOME/.opencode/bin:$PATH" \
  "$OPENCODE_BIN" run --auto --model opencode/glm-5.3-flash-free \
  "Проанализируй репозиторий $APP_DIR. Проверь модули app/anomalies.py, app/exports.py и app/devices.py + templates/devices.html. Если найдёшь ошибки, исправь их. Запусти '$PY -m pytest -q tests' и добейся, чтобы все тесты проходили. Ничего не удаляй без необходимости."
AGENT_STATUS=$?
set -e
if [ "$AGENT_STATUS" -ne 0 ]; then
  echo "Внимание: ИИ-агент завершился с кодом $AGENT_STATUS (частая причина — opencode не авторизован)."
  echo "Установка продолжается. Авторизуйтесь ('opencode auth login') и запустите агента повторно при необходимости."
fi

say "Установка systemd-сервиса"
SECRET_KEY="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
sudo tee /etc/systemd/system/meter-digitization.service > /dev/null <<EOF
[Unit]
Description=Meter digitization web app
After=network.target

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$APP_DIR
Environment=SECRET_KEY=$SECRET_KEY
ExecStart=$APP_DIR/.venv/bin/python run.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now meter-digitization

say "Готово. Приложение доступно на http://<IP>:8080"
say "Администратор: admin / admin123"
