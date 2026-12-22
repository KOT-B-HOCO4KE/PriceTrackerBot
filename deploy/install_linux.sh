#!/usr/bin/env bash
set -Eeuo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Запустите от root: sudo bash deploy/install_linux.sh" >&2
    exit 1
fi

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="/opt/pricetracker"
DATA_DIR="$APP_DIR/data"
SERVICE_USER="pricetracker"
SERVICE_FILE="/etc/systemd/system/pricetracker.service"

have_cmd() {
    command -v "$1" >/dev/null 2>&1
}

if ! have_cmd systemctl; then
    echo "Нужен systemd. Для Docker используйте docker-compose.yml." >&2
    exit 1
fi

if have_cmd apt-get; then
    echo "Устанавливаю системные пакеты..."
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -y
    apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip sqlite3 ca-certificates
fi

if [ -z "${PYTHON_BIN:-}" ]; then
    if [ -x /usr/bin/python3 ]; then
        PYTHON_BIN="/usr/bin/python3"
    else
        PYTHON_BIN="python3"
    fi
fi

if ! have_cmd "$PYTHON_BIN"; then
    echo "Не найден $PYTHON_BIN. Установите Python 3.11+." >&2
    exit 1
fi

if ! "$PYTHON_BIN" -c \
    'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    echo "Нужен Python 3.11+. Сейчас: $("$PYTHON_BIN" --version)" >&2
    exit 1
fi

if ! getent group "$SERVICE_USER" >/dev/null 2>&1; then
    groupadd --system "$SERVICE_USER"
fi
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd --system --gid "$SERVICE_USER" --home "$APP_DIR" \
        --shell /usr/sbin/nologin "$SERVICE_USER"
fi

install -d -o root -g root -m 755 "$APP_DIR"

echo "Копирую проект в $APP_DIR..."
tar -C "$PROJECT_DIR" \
    --exclude=.git \
    --exclude=.venv \
    --exclude=.env \
    --exclude=data \
    --exclude='*.db' \
    --exclude='*.db-wal' \
    --exclude='*.db-shm' \
    --exclude=__pycache__ \
    --exclude=.pytest_cache \
    -cf - . | tar -C "$APP_DIR" -xf -

if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
    echo "Создаю виртуальное окружение..."
    "$PYTHON_BIN" -m venv "$APP_DIR/.venv"
elif ! "$APP_DIR/.venv/bin/python" -c 'import sqlite3' >/dev/null 2>&1; then
    echo "В существующем venv отсутствует модуль sqlite3 — пересоздаю..."
    rm -rf "$APP_DIR/.venv"
    "$PYTHON_BIN" -m venv "$APP_DIR/.venv"
fi

if ! "$APP_DIR/.venv/bin/python" -c 'import sqlite3' >/dev/null 2>&1; then
    echo "Python $("$PYTHON_BIN" --version) не содержит модуль sqlite3." >&2
    echo "Установите libsqlite3-dev и пересоберите Python либо укажите" >&2
    echo "PYTHON_BIN=/usr/bin/python3 (3.11+) или используйте Docker." >&2
    exit 1
fi

"$APP_DIR/.venv/bin/python" -m pip install --upgrade pip wheel >/dev/null
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

# Единственный файл конфигурации — /opt/pricetracker/.env.
if [ ! -f "$APP_DIR/.env" ]; then
    install -m 640 -o root -g "$SERVICE_USER" \
        "$PROJECT_DIR/.env.example" "$APP_DIR/.env"
    ENV_CREATED=1
else
    ENV_CREATED=0
fi
chown root:"$SERVICE_USER" "$APP_DIR/.env"
chmod 640 "$APP_DIR/.env"

# Код и venv принадлежат root; data исключаем, она должна принадлежать сервису.
# -h не даёт chown пойти по symlink'ам venv в системный Python.
find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name data \
    -exec chown -hR root:"$SERVICE_USER" {} +
find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name data \
    -exec chmod -R u=rwX,g=rX,o= {} +
chown root:"$SERVICE_USER" "$APP_DIR"
chmod 750 "$APP_DIR"

install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 700 "$DATA_DIR"
chown -R "$SERVICE_USER":"$SERVICE_USER" "$DATA_DIR"
chmod 700 "$DATA_DIR"

install -m 644 -o root -g root \
    "$PROJECT_DIR/deploy/pricetracker.service" "$SERVICE_FILE"
systemctl daemon-reload

if grep -Eq '^BOT_TOKEN=[^[:space:]]+' "$APP_DIR/.env"; then
    systemctl enable pricetracker >/dev/null
    systemctl restart pricetracker
    echo "Бот запущен. Логи: journalctl -u pricetracker -f"
else
    echo
    echo "BOT_TOKEN пока не заполнен."
    echo "1) Откройте: $APP_DIR/.env"
    echo "2) Укажите: BOT_TOKEN=..."
    echo "3) Выполните: systemctl enable --now pricetracker"
fi

if [ "$ENV_CREATED" -eq 1 ]; then
    echo
    echo "Создан конфиг: $APP_DIR/.env"
fi

echo
echo "База данных: $DATA_DIR/pricetracker.db"
echo "Статус: systemctl status pricetracker"
echo "Обновление: снова запустите этот скрипт."
