#!/usr/bin/env bash
# Автономная установка на чистую Debian 13.7 (2 ядра / 4 ГБ ОЗУ / 15 ГБ SSD).
# Запуск: sudo bash install.sh
# Требование ТЗ: установщик сам скачивает зависимости и исходный код из
# репозитория, ставит opencode и запускает его в CLI с заданным промтом.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/Eugeniy0/meter-digitization.git}"
APP_DIR="${APP_DIR:-/opt/meter-digitization}"

say() { printf '\n[install] %s\n' "$1"; }
warn() { printf '\n[install] ВНИМАНИЕ: %s\n' "$1" >&2; }
fail() { printf '\n[install] ОШИБКА: %s\n' "$1" >&2; exit 1; }

# --- 1. Предварительные проверки -------------------------------------------
if [ "$EUID" -eq 0 ] && [ -z "${SUDO_USER:-}" ]; then
  fail "Запустите установщик через sudo от обычного пользователя: sudo bash install.sh"
fi
RUN_USER="${SUDO_USER:-${USER:-}}"
[ -n "$RUN_USER" ] || fail "Не удалось определить пользователя установки."
id "$RUN_USER" >/dev/null 2>&1 || fail "Пользователь установки не найден: $RUN_USER"
RUN_GROUP="$(id -gn "$RUN_USER")"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"

[ -f /etc/debian_version ] || fail "Поддерживается только Debian."
command -v sudo >/dev/null 2>&1 || fail "Не найден sudo."
command -v apt-get >/dev/null 2>&1 || fail "Не найден apt."
command -v flock >/dev/null 2>&1 || fail "Не найден flock (пакет util-linux)."

ARCH="$(dpkg --print-architecture 2>/dev/null || uname -m)"
case "$ARCH" in
  amd64|arm64) : ;;
  *) fail "Неподдерживаемая архитектура: $ARCH" ;;
esac

FREE_KB="$(df -Pk / | awk 'NR==2 {print $4}')"
if [ "${FREE_KB:-0}" -lt 3000000 ]; then
  fail "Недостаточно свободного места: нужно не менее 3 ГБ."
fi

# --- 2. Защита от параллельного запуска -------------------------------------
exec 9>"/tmp/meter-digitization-install.lock"
flock -n 9 || fail "Установка уже выполняется другим процессом."

# --- 3. Системные зависимости ----------------------------------------------
say "Обновление списков пакетов"
sudo apt-get update -y

say "Установка системных зависимостей"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  git curl ca-certificates openssl python3 python3-venv python3-pip \
  tesseract-ocr libgl1 libglib2.0-0 build-essential

# --- 4. Исходный код из репозитория -----------------------------------------
say "Загрузка исходного кода из репозитория"
if [ -d "$APP_DIR/.git" ]; then
  CURRENT_URL="$(sudo -u "$RUN_USER" -H git -C "$APP_DIR" remote get-url origin)"
  if [ "$CURRENT_URL" != "$REPO_URL" ]; then
    fail "В $APP_DIR уже есть репозиторий с другим URL:
  текущий: $CURRENT_URL
  нужный:  $REPO_URL
Удалите каталог или укажите правильный REPO_URL."
  fi
  if [ -n "$(sudo -u "$RUN_USER" -H git -C "$APP_DIR" status --porcelain)" ]; then
    warn "В репозитории есть незакоммиченные изменения —'git pull' может не сработать."
  fi
  sudo -u "$RUN_USER" -H git -C "$APP_DIR" pull --ff-only
else
  sudo mkdir -p "$APP_DIR"
  sudo chown -R "$RUN_USER:$RUN_GROUP" "$APP_DIR"
  sudo -u "$RUN_USER" -H git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"
[ -f requirements.txt ] || fail "В репозитории нет requirements.txt."

# --- 5. Виртуальное окружение и зависимости ---------------------------------
say "Создание виртуального окружения и установка Python-зависимостей"
PY="$APP_DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  sudo -u "$RUN_USER" -H python3 -m venv "$APP_DIR/.venv"
fi
[ -x "$PY" ] || fail "Не удалось создать виртуальное окружение."
sudo -u "$RUN_USER" -H "$PY" -m pip install --upgrade pip
sudo -u "$RUN_USER" -H "$PY" -m pip install -r requirements.txt

# --- 6. Администратор и демо-данные -----------------------------------------
say "Создание администратора и демо-данных"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-admin123}"
DEMO_PASSWORD="${DEMO_PASSWORD:-demo123}"
sudo -u "$RUN_USER" -H env ADMIN_PASSWORD="$ADMIN_PASSWORD" "$PY" scripts/seed_admin.py
sudo -u "$RUN_USER" -H env DEMO_PASSWORD="$DEMO_PASSWORD" "$PY" scripts/seed_demo.py

# --- 7. ИИ-агент opencode -----------------------------------------------------
say "Установка ИИ-агента opencode"
sudo -u "$RUN_USER" -H bash -c '
  tmp="$(mktemp)"
  curl -fsSL https://opencode.ai/install -o "$tmp" && bash "$tmp"
  rm -f "$tmp"'
OPENCODE_BIN="$RUN_HOME/.opencode/bin/opencode"
[ -x "$OPENCODE_BIN" ] || fail "opencode не установлен в $OPENCODE_BIN"

say "Запуск opencode в CLI с заданным промтом (ИИ-агент ТЗ)"
# Агент проверяет и при необходимости исправляет три функциональных модуля:
# 1) модуль выявления аномалий; 2) экспорт CSV/Excel; 3) справочник приборов в UI.
# Разрешённые ТЗ free-модели: при ошибке или лимите пробуем следующую.
OPENCODE_MODELS="${OPENCODE_MODELS:-opencode/glm-5.3-flash-free opencode/deepseek-v4.1-flash-free opencode/inkling-2-small-free}"
AGENT_PROMPT="Проанализируй репозиторий $APP_DIR. Проверь модули app/anomalies.py, app/exports.py и app/devices.py + templates/devices.html. Если найдёшь ошибки, исправь их. Запусти '$PY -m pytest -q tests' и добейся, чтобы все тесты проходили. Ничего не удаляй без необходимости."
AGENT_BEFORE="$(sudo -u "$RUN_USER" -H git -C "$APP_DIR" rev-parse HEAD)"
AGENT_OK=0
AGENT_ENV=(PATH="$RUN_HOME/.opencode/bin:$PATH")
if [ -n "${OPENCODE_API_KEY:-}" ]; then
  AGENT_ENV+=(OPENCODE_API_KEY="$OPENCODE_API_KEY")
fi
for MODEL in $OPENCODE_MODELS; do
  say "Пробую модель $MODEL"
  set +e
  # Не даём установке зависнуть, если модель/аккаунт недоступны.
  timeout "${AGENT_TIMEOUT:-300}" sudo -u "$RUN_USER" -H env "${AGENT_ENV[@]}" \
    "$OPENCODE_BIN" run --auto --model "$MODEL" "$AGENT_PROMPT"
  AGENT_STATUS=$?
  set -e
  if [ "$AGENT_STATUS" -eq 0 ]; then
    AGENT_OK=1
    say "ИИ-агент выполнен моделью $MODEL"
    break
  fi
  warn "Модель $MODEL завершилась с кодом $AGENT_STATUS, пробую следующую."
done
if [ "$AGENT_OK" -ne 1 ]; then
  warn "Ни одна модель из списка не отработала (частая причина — opencode не авторизован).
Установка продолжается. Авторизуйтесь ('opencode auth login') и запустите агента повторно при необходимости."
fi
say "Изменения, сделанные агентом"
sudo -u "$RUN_USER" -H git -C "$APP_DIR" --no-pager diff --stat "$AGENT_BEFORE" || true
say "Независимая проверка тестами (независимо от результата агента)"
set +e
sudo -u "$RUN_USER" -H "$PY" -m pytest -q "$APP_DIR/tests"
TEST_STATUS=$?
set -e
[ "$TEST_STATUS" -eq 0 ] || warn "Тесты не прошли. Проверьте код до запуска сервиса."

# --- 8. Секретный ключ, HTTPS-сертификат и systemd --------------------------
say "Установка systemd-сервиса"
SECRET_FILE="/etc/meter-digitization.env"
if [ ! -s "$SECRET_FILE" ]; then
  SECRET_KEY="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  printf 'SECRET_KEY=%s\n' "$SECRET_KEY" | sudo install -m 600 /dev/stdin "$SECRET_FILE"
fi

TLS_DIR="/etc/meter-digitization-tls"
if [ ! -s "$TLS_DIR/cert.pem" ] || [ ! -s "$TLS_DIR/key.pem" ]; then
  say "Генерация самоподписанного сертификата для HTTPS (камера на телефоне)"
  IP_TLS="$(hostname -I 2>/dev/null | awk '{print $1}')"
  HOST_TLS="$(hostname)"
  sudo mkdir -p "$TLS_DIR"
  SAN="DNS:localhost,DNS:${HOST_TLS},IP:127.0.0.1"
  if [ -n "$IP_TLS" ]; then
    SAN="${SAN},IP:${IP_TLS}"
  fi
  sudo openssl req -x509 -nodes -newkey rsa:2048 -days 3650 \
    -keyout "$TLS_DIR/key.pem" -out "$TLS_DIR/cert.pem" \
    -subj "/CN=meter-digitization" -addext "subjectAltName=${SAN}" >/dev/null 2>&1
fi
sudo chown -R "$RUN_USER:$RUN_GROUP" "$TLS_DIR"
sudo chmod 700 "$TLS_DIR"
sudo chmod 600 "$TLS_DIR/key.pem"

sudo tee /etc/systemd/system/meter-digitization.service > /dev/null <<EOF
[Unit]
Description=Meter digitization web app
After=network.target
StartLimitIntervalSec=120
StartLimitBurst=5

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$SECRET_FILE
Environment=SSL_CERT=$TLS_DIR/cert.pem
Environment=SSL_KEY=$TLS_DIR/key.pem
Environment=HTTPS_PORT=8443
ExecStart=$APP_DIR/.venv/bin/python run.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now meter-digitization
sleep 3
if ! sudo systemctl is-active --quiet meter-digitization; then
  sudo journalctl -u meter-digitization -n 50 --no-pager || true
  fail "Сервис meter-digitization не запустился."
fi

# --- 9. Итог ----------------------------------------------------------------
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "Готово. Приложение доступно на http://${IP:-<IP>}:8080"
say "HTTPS для камеры на телефоне (самоподписанный сертификат): https://${IP:-<IP>}:8443"
say "Администратор: admin / $ADMIN_PASSWORD (смените пароль после первого входа)"
say "Демо-пользователь: demo / $DEMO_PASSWORD"
say "Свой пароль администратора можно задать так: ADMIN_PASSWORD=900901 sudo -E bash install.sh"
