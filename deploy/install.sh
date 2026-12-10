#!/usr/bin/env bash
# Установка/обновление бота «Бигфура» на VPS (Ubuntu/Debian). Запускать из корня репозитория:
#   sudo bash deploy/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker >/dev/null 2>&1 || true

echo "==> Настройки (.env)"
if [ ! -f .env ]; then
  cp .env.example .env
  ask() {  # ask VAR "Вопрос" [скрыть ввод]
    local val
    if [ "${3:-}" = "secret" ]; then read -rsp "$2: " val; echo; else read -rp "$2: " val; fi
    [ -n "$val" ] && sed -i "s|^$1=.*|$1=${val//|/\\|}|" .env
  }
  ask BOT_TOKEN "Токен бота от @BotFather" secret
  ask OPENAI_API_KEY "Ключ anymodel.org (sk-...)" secret
  ask MANAGER_CHAT_ID "ID чата менеджеров (например -100123..., можно пусто)"
  ask ADMIN_IDS "Ваш Telegram ID для /admin (можно пусто)"
  chmod 600 .env
else
  echo ".env уже есть — оставляю как есть"
fi
grep -q '^BOT_TOKEN=.\+' .env || { echo "!! BOT_TOKEN не задан в .env"; exit 1; }

echo "==> Сборка и запуск"
mkdir -p data && chown 1000:1000 data
docker compose up -d --build
sleep 3
docker compose ps
echo
echo "Готово. Логи: docker compose logs -f   Обновление: git pull && sudo bash deploy/install.sh"
echo "При первом запуске бот загружает каталог с bigfura.ru (~30 минут), поиск работает сразу по мере загрузки."
