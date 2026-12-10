# Бигфура AI — Telegram-ассистент магазина грузовых запчастей

Telegram-бот для [bigfura.ru](https://bigfura.ru) с AI-консультантом на Claude Sonnet и инструментами по товарам.

## Возможности

| | Инструмент | Как работает |
|---|---|---|
| 🔍 | Поиск | Ищет по артикулу (`INF.11.10`, `inf1110` и `INF 11 10` дают одно и то же) или по названию. Понимает морфологию и бренды, набранные по-русски: «колодки даф». |
| 📦 | Каталог | Переход Марка → Модель → Узел → товары, с пагинацией. |
| 🤖 | AI-помощник | Подбирает запчасти по описанию проблемы («травит воздух», «стучит подвеска DAF XF106»). Ищет только в каталоге и не выдумывает цены. Под ответом показывает кнопки найденных товаров. |
| 🔧 | Подбор по VIN | Проверяет VIN, затем собирает имя, телефон и магазин и отправляет заявку менеджерам. |
| ⭐ ⚖️ | Избранное и сравнение | Сравнивает до 4 товаров. |
| 🛒 | Корзина-заявка | Позиции и количество, выбор магазина (Химки или Мытищи). Заявка уходит в чат менеджеров. |
| 🔔 | Сообщить о поступлении | Когда товар «Под заказ» появляется в наличии, бот присылает уведомление. |
| 📍 | Контакты | Магазины, режим работы, маршрут в Яндекс.Картах. |
| 🛠 | `/admin` | Статистика и ручной переобход каталога. |

Каталог бот берёт с сайта: обходит страницы из `sitemap.xml` раз в сутки с соблюдением `robots.txt` и складывает товары в SQLite с полнотекстовым поиском FTS5.

## Установка на сервер (VPS, Ubuntu/Debian)

```bash
ssh root@<IP-сервера>
apt-get update && apt-get install -y git
git clone -b claude/gracious-ramanujan-ksedq6 https://github.com/verites-notes/bigfura-ai.git
cd bigfura-ai
sudo bash deploy/install.sh     # поставит Docker, спросит токены, соберёт и запустит бота
```

Репозиторий приватный, поэтому `git clone` спросит логин GitHub и пароль. Вместо пароля нужен Personal Access Token: GitHub → Settings → Developer settings → Tokens, право `Contents: Read`.

Команды:
- логи: `docker compose logs -f`;
- перезапуск: `docker compose restart`;
- обновление: `git pull && sudo bash deploy/install.sh`.

При первом запуске каталог пуст, и бот сам запускает загрузку. Около 2400 страниц при 1.5 запроса в секунду занимают примерно 30 минут.

### Где взять настройки
- **BOT_TOKEN** выдаёт [@BotFather](https://t.me/BotFather) по команде `/newbot`. Название, описание и аватарку возьмите из `docs/design.md` (раздел 8–9).
- **OPENAI_API_KEY** — ключ anymodel.org. Модель по умолчанию `ag/gemini-3.5-flash-lite` (быстрая и дешёвая), менять в `OPENAI_MODEL`. Можно подключить Claude напрямую: `AI_PROVIDER=anthropic` и `ANTHROPIC_API_KEY`. Без ключа бот работает, но без AI-помощника.
- **MANAGER_CHAT_ID**: добавьте бота в группу менеджеров и узнайте ID группы, например через @getidsbot. Выглядит как `-100…`.
- **ADMIN_IDS** — ваш Telegram ID, его показывает @userinfobot.

## Разработка

```bash
pip install -r requirements-dev.txt
python -m pytest -q                         # все тесты
python -m catalog.crawler --limit 50        # пробный обход каталога
BOT_TOKEN=... python -m bot.main            # запуск без Docker
```

## Структура

```
bot/          Telegram-бот (aiogram 3)
  ui/         дизайн: тексты, клавиатуры, карточки, callback_data
  handlers/   start, search, catalog, ai_chat, cart, lead, favorites, admin
  sync.py     переобход каталога и уведомления о поступлении
ai/           AI-ассистент: Claude + tool use по каталогу
catalog/      краулер sitemap и парсер карточек bigfura.ru
db/           SQLite + FTS5: товары, корзина, избранное, подписки, заявки
docs/design.md  дизайн-гайд бота
```
