#!/usr/bin/env bash
# Обновляет рабочую копию бота в /opt/pricetracker из текущего каталога проекта.
# Настройки (.env), база (data/) и окружение (.venv) сохраняются.
set -Eeuo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Запустите от root: sudo bash deploy/update_linux.sh" >&2
    exit 1
fi

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${APP_DIR:-/opt/pricetracker}"
SERVICE_NAME="${SERVICE_NAME:-pricetracker}"
SERVICE_USER="pricetracker"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/pricetracker}"
KEEP_BACKUPS=10

log() {
    printf '%s\n' "$*"
}

die() {
    printf 'Ошибка: %s\n' "$*" >&2
    exit 1
}

if ! command -v systemctl >/dev/null 2>&1; then
    die "Нужен systemd. Для Docker используйте docker-compose.yml."
fi
if [ "$PROJECT_DIR" = "$APP_DIR" ]; then
    die "Скрипт запущен из $APP_DIR — запускайте его из каталога с исходниками проекта."
fi
if [ ! -f "$PROJECT_DIR/run.py" ] || [ ! -f "$PROJECT_DIR/requirements.txt" ]; then
    die "В $PROJECT_DIR не найден проект PriceTracker."
fi
if [ ! -d "$APP_DIR" ] || [ ! -f "$APP_DIR/.env" ]; then
    die "$APP_DIR не установлен. Сначала выполните: sudo bash deploy/install_linux.sh"
fi
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    die "Нет системного пользователя $SERVICE_USER. Сначала выполните: sudo bash deploy/install_linux.sh"
fi

STAGE_DIR=""
BACKUP_TMP=""
WAS_ACTIVE=0
WAS_ENABLED=0
SERVICE_STOPPED=0

cleanup() {
    local rc=$?
    if [ -n "$STAGE_DIR" ] && [ -d "$STAGE_DIR" ]; then
        rm -rf -- "$STAGE_DIR"
    fi
    if [ -n "$BACKUP_TMP" ] && [ -e "$BACKUP_TMP" ]; then
        rm -f -- "$BACKUP_TMP"
    fi
    if [ "$rc" -ne 0 ] && [ "$SERVICE_STOPPED" -eq 1 ] && [ "$WAS_ACTIVE" -eq 1 ]; then
        echo "Обновление прервано — пробую запустить сервис обратно..." >&2
        systemctl start "$SERVICE_NAME" || true
    fi
    exit "$rc"
}
trap cleanup EXIT

if systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
    WAS_ACTIVE=1
fi
if systemctl is-enabled --quiet "$SERVICE_NAME" 2>/dev/null; then
    WAS_ENABLED=1
fi

# 1. Собираем новую версию во временный каталог рядом с рабочей копией.
log "Готовлю новую версию из $PROJECT_DIR..."
STAGE_DIR="$(mktemp -d "$APP_DIR/.update.XXXXXX")"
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
    -cf - . | tar -C "$STAGE_DIR" -xf -

if [ ! -f "$STAGE_DIR/run.py" ]; then
    die "В $PROJECT_DIR нет run.py — похоже, это не корень проекта."
fi

NEED_DEPS=0
if [ ! -f "$APP_DIR/requirements.txt" ] \
    || ! cmp -s "$APP_DIR/requirements.txt" "$STAGE_DIR/requirements.txt"; then
    NEED_DEPS=1
fi

# 2. Останавливаем сервис, чтобы база и код были в согласованном состоянии.
if [ "$WAS_ACTIVE" -eq 1 ]; then
    log "Останавливаю сервис $SERVICE_NAME..."
    systemctl stop "$SERVICE_NAME"
    SERVICE_STOPPED=1
fi

# 3. Резервная копия базы (запускаем от пользователя сервиса, чтобы не
#    оставить в data/ файлы, принадлежащие root).
DB_FILE="$APP_DIR/data/pricetracker.db"
if [ -f "$DB_FILE" ]; then
    log "Делаю резервную копию базы..."
    install -d -o root -g root -m 700 "$BACKUP_DIR"
    PYTHON_FOR_BACKUP="$APP_DIR/.venv/bin/python"
    if [ ! -x "$PYTHON_FOR_BACKUP" ] \
        || ! "$PYTHON_FOR_BACKUP" -c 'import sqlite3' >/dev/null 2>&1; then
        PYTHON_FOR_BACKUP="/usr/bin/python3"
    fi
    BACKUP_TMP="$APP_DIR/data/.backup-$$.db"
    rm -f -- "$BACKUP_TMP"
    if ! runuser -u "$SERVICE_USER" -- "$PYTHON_FOR_BACKUP" -c \
        'import sqlite3, sys; src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()' \
        "$DB_FILE" "$BACKUP_TMP"; then
        die "Не удалось сделать резервную копию базы — обновление остановлено."
    fi
    BACKUP_FILE="$BACKUP_DIR/pricetracker-$(date +%Y%m%d-%H%M%S).db"
    mv -- "$BACKUP_TMP" "$BACKUP_FILE"
    BACKUP_TMP=""
    chown root:root "$BACKUP_FILE"
    chmod 600 "$BACKUP_FILE"
    log "Копия базы: $BACKUP_FILE"
    # Оставляем только последние KEEP_BACKUPS копий.
    find "$BACKUP_DIR" -maxdepth 1 -type f -name 'pricetracker-*.db' \
        -printf '%T@ %p\n' | sort -rn | tail -n +"$((KEEP_BACKUPS + 1))" \
        | cut -d' ' -f2- | while IFS= read -r old; do
            rm -f -- "$old"
        done
fi

# 4. Заменяем код, сохраняя .venv, .env и data.
log "Обновляю файлы в $APP_DIR..."
find "$APP_DIR" -mindepth 1 -maxdepth 1 \
    ! -name .venv ! -name .env ! -name data ! -name "$(basename -- "$STAGE_DIR")" \
    -exec rm -rf -- {} +
find "$STAGE_DIR" -mindepth 1 -maxdepth 1 -exec mv -t "$APP_DIR" -- {} +
rmdir -- "$STAGE_DIR"
STAGE_DIR=""

# 5. Виртуальное окружение и зависимости.
if [ -z "${PYTHON_BIN:-}" ]; then
    if [ -x /usr/bin/python3 ]; then
        PYTHON_BIN="/usr/bin/python3"
    else
        PYTHON_BIN="python3"
    fi
fi

if [ ! -x "$APP_DIR/.venv/bin/python" ] \
    || ! "$APP_DIR/.venv/bin/python" -c 'import sqlite3' >/dev/null 2>&1; then
    if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
        die "Не найден $PYTHON_BIN. Установите Python 3.11+."
    fi
    if ! "$PYTHON_BIN" -c \
        'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
        die "Нужен Python 3.11+. Сейчас: $("$PYTHON_BIN" --version)"
    fi
    log "Пересоздаю виртуальное окружение..."
    rm -rf "$APP_DIR/.venv"
    "$PYTHON_BIN" -m venv "$APP_DIR/.venv"
    if ! "$APP_DIR/.venv/bin/python" -c 'import sqlite3' >/dev/null 2>&1; then
        die "Python $("$PYTHON_BIN" --version) не содержит модуль sqlite3."
    fi
    NEED_DEPS=1
fi

if [ "$NEED_DEPS" -eq 1 ]; then
    log "Обновляю зависимости..."
    "$APP_DIR/.venv/bin/python" -m pip install --upgrade pip wheel >/dev/null
    "$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"
else
    log "requirements.txt не изменился — зависимости не трогаю."
fi

# 6. Права доступа — как после install_linux.sh.
chown root:"$SERVICE_USER" "$APP_DIR/.env"
chmod 640 "$APP_DIR/.env"

install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 700 "$APP_DIR/data"
chown "$SERVICE_USER":"$SERVICE_USER" "$APP_DIR/data"
chmod 700 "$APP_DIR/data"

find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name data \
    -exec chown -hR root:"$SERVICE_USER" {} +
find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name data \
    -exec chmod -R u=rwX,g=rX,o= {} +
chown root:"$SERVICE_USER" "$APP_DIR"
chmod 750 "$APP_DIR"

install -m 644 -o root -g root \
    "$PROJECT_DIR/deploy/pricetracker.service" "$SERVICE_FILE"
systemctl daemon-reload

# 7. Запуск сервиса.
if grep -Eq '^BOT_TOKEN=[^[:space:]]+' "$APP_DIR/.env"; then
    if [ "$WAS_ACTIVE" -eq 1 ] || [ "$WAS_ENABLED" -eq 1 ]; then
        log "Запускаю сервис $SERVICE_NAME..."
        systemctl enable "$SERVICE_NAME" >/dev/null
        systemctl restart "$SERVICE_NAME"
        SERVICE_STOPPED=0
        log "Готово. Версия в $APP_DIR обновлена."
        log "Статус: systemctl status $SERVICE_NAME"
        log "Логи: journalctl -u $SERVICE_NAME -f"
    else
        SERVICE_STOPPED=0
        log "Готово. Версия в $APP_DIR обновлена."
        log "Сервис $SERVICE_NAME выключен — запустите вручную: systemctl enable --now $SERVICE_NAME"
    fi
else
    SERVICE_STOPPED=0
    log "Готово. Версия в $APP_DIR обновлена."
    log "BOT_TOKEN в $APP_DIR/.env не заполнен — сервис не запускаю."
fi
