"""
Бот-обратный отсчёт до Нового года для Телеграм-группы.

Что делает:
  alarm     — дождаться ближайшей отправки, если до неё осталось до 50 минут.
  countdown — каждый день в 00:00 МСК: стикер «До Нового года N дней».
              1 января в 00:00 МСК вместо этого: «московские, с Новым годом 🎄» + стикер.
  eve       — 31 декабря в 20:00 МСК: стикер «С наступающим Новым годом!»
  togliatti — 1 января в 00:00 по Тольятти (GMT+4): текст + стикер «С Новым годом!»
  moscow    — то же поздравление для Москвы (обычно вызывается из countdown)
  say       — сразу отправить свой текст (SAY_TEXT) от имени бота

Ручной запуск может задать TO_CHATS — тогда отправка только туда, а не во все CHAT_IDS.

Служебное:
  python bot.py chats — показать chat_id чатов, где бот видел сообщения
  python bot.py list  — показать стикеры пака по порядку

Внешний будильник и резервный запуск GitHub используют alarm.
Опоздавший запуск не рассылает пропущенные поздравления ночью.

Переменные окружения:
  BOT_TOKEN   — токен от @BotFather
  CHAT_IDS    — chat_id через запятую
  STICKER_SET — имя пака (то, что после t.me/addstickers/)
  MANUAL=1    — отправить сразу (кроме alarm)
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

# ── Настройки, которые можно поменять ─────────────────────────────────
MSK = ZoneInfo("Europe/Moscow")        # GMT+3
TOLYATTI = ZoneInfo("Europe/Samara")   # GMT+4 (Тольятти живёт по самарскому времени)

TEXT_TOLYATTI = "ну че, тольяттинские, с нгшкой чтоли"
TEXT_MOSCOW = "московские, с Новым годом 🎄"

EVE_TIME = dt.time(20, 0)              # когда слать «С наступающим» 31 декабря (МСК)
MAX_LEAD = dt.timedelta(minutes=50)
MAX_DELAY = dt.timedelta(minutes=1)

# Порядок стикеров в паке: №0 = «100 дней» … №99 = «1 день»,
# №100 = «С наступающим Новым годом!», №101 = «С Новым годом!»
FIRST_DAYS = 100
IDX_EVE = 100
IDX_NEW_YEAR = 101
# ──────────────────────────────────────────────────────────────────────


def env(name, required=False):
    value = os.environ.get(name, "").strip()
    if required and not value:
        sys.exit(f"Не задана переменная {name}")
    return value


def call(method, **params):
    url = f"https://api.telegram.org/bot{env('BOT_TOKEN', required=True)}/{method}"
    req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        res = json.load(e)
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res.get('description', res)}")
    return res["result"]


# ── Когда и что отправлять ─────────────────────────────────────────────
def next_midnight(tz, now):
    """Следующая полночь в поясе tz."""
    local = now.astimezone(tz)
    return dt.datetime.combine(local.date() + dt.timedelta(days=1), dt.time(), tz)


def countdown_actions(msk_date):
    if (msk_date.month, msk_date.day) == (1, 1):
        return [("text", TEXT_MOSCOW), ("sticker", IDX_NEW_YEAR)]
    days = (dt.date(msk_date.year + 1, 1, 1) - msk_date).days
    if 1 <= days <= FIRST_DAYS:
        return [("sticker", FIRST_DAYS - days)]
    return []  # до НГ больше 100 дней — в паке такого стикера нет


def plan(mode, now, manual=False):
    """Возвращает (момент отправки, список действий)."""
    if mode == "countdown":
        target = now if manual else next_midnight(MSK, now)
        return target, countdown_actions(target.astimezone(MSK).date())
    if mode == "eve":
        year = now.astimezone(MSK).year
        target = now if manual else dt.datetime.combine(dt.date(year, 12, 31), EVE_TIME, MSK)
        return target, [("sticker", IDX_EVE)]
    if mode == "togliatti":
        target = now if manual else next_midnight(TOLYATTI, now)
        return target, [("text", TEXT_TOLYATTI), ("sticker", IDX_NEW_YEAR)]
    if mode == "moscow":
        target = now if manual else next_midnight(MSK, now)
        return target, [("text", TEXT_MOSCOW), ("sticker", IDX_NEW_YEAR)]
    sys.exit(f"Неизвестный режим: {mode}")


def alarm_plan(now):
    """Выбираем событие по московскому времени на старте, независимо от источника запуска."""
    local = now.astimezone(MSK)
    modes = ["countdown"]
    if (local.month, local.day) == (12, 31):
        modes = ["eve", "togliatti", "countdown"]
    for mode in modes:
        target, actions = plan(mode, now)
        # Следующий запуск в очереди начнётся уже после этого срока.
        if dt.timedelta(0) < target - now <= MAX_LEAD:
            return target, actions
    return now, []


# ── Команды ─────────────────────────────────────────────────────────────
def utc_now():
    return dt.datetime.now(dt.timezone.utc)


def run(mode):
    manual = mode != "alarm" and env("MANUAL") == "1"
    now = utc_now()
    target, actions = alarm_plan(now) if mode == "alarm" else plan(mode, now, manual)
    if not actions or (not manual and target <= now):
        print(f"[{mode}] в {now.astimezone(MSK):%d.%m %H:%M:%S} МСК нет ближайших отправок.")
        return

    chat_ids = get_chat_ids(allow_override=mode != "alarm")
    stickers = call("getStickerSet", name=env("STICKER_SET", required=True))["stickers"]
    if len(stickers) <= IDX_NEW_YEAR:
        sys.exit(f"В паке {len(stickers)} стикеров, а нужно минимум {IDX_NEW_YEAR + 1}. Пак изменился?")

    if not manual:
        print(f"[{mode}] жду до {target.astimezone(MSK):%d.%m %H:%M:%S} МСК", flush=True)
        while (wait := (target - utc_now()).total_seconds()) > 0:
            time.sleep(min(wait, 60))
        if utc_now() - target >= MAX_DELAY:
            sys.exit(f"[{mode}] пропускаю отправку, её минута уже прошла.")

    print(f"[{mode}] начинаю отправку в {utc_now().astimezone(MSK):%d.%m %H:%M:%S} МСК")
    send_all(mode, chat_ids, actions, stickers)


def get_chat_ids(allow_override=True):
    """Кому отправлять: TO_CHATS (если задано при ручном запуске), иначе CHAT_IDS."""
    raw = (allow_override and env("TO_CHATS")) or env("CHAT_IDS", required=True)
    ids = list(dict.fromkeys(c.strip() for c in raw.split(",") if c.strip()))
    if not ids:
        sys.exit("Пустой список чатов")
    return ids


def send_all(mode, chat_ids, actions, stickers=None):
    failed = []
    for cid in chat_ids:
        try:
            for kind, value in actions:
                if kind == "text":
                    call("sendMessage", chat_id=cid, text=value)
                else:
                    call("sendSticker", chat_id=cid, sticker=stickers[value]["file_id"])
            print(f"[{mode}] отправил в {cid}")
        except Exception as e:  # один сломанный чат не мешает остальным
            print(f"[{mode}] не смог отправить в {cid}: {e}")
            failed.append(cid)
    if failed:
        sys.exit(f"Ошибки в чатах: {', '.join(failed)}")


def cmd_say():
    """Сообщение от имени бота: текст из SAY_TEXT, отправка сразу."""
    text = env("SAY_TEXT").replace("\\n", "\n")
    if not text:
        sys.exit("Пустой текст — нечего отправлять.")
    send_all("say", get_chat_ids(), [("text", text)])


def cmd_chats():
    seen = {}
    for u in call("getUpdates"):
        for key in ("message", "my_chat_member", "channel_post", "edited_message"):
            chat = (u.get(key) or {}).get("chat")
            if chat:
                seen[chat["id"]] = chat.get("title") or chat.get("username") or chat.get("first_name")
    if not seen:
        print("Пусто. Напиши боту или в группу /start@имя_бота и запусти снова.")
    for cid, title in seen.items():
        print(f"{cid}\t{title}")


def cmd_list():
    for i, s in enumerate(call("getStickerSet", name=env("STICKER_SET", required=True))["stickers"]):
        print(f"{i}\t{s.get('emoji', '')}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "countdown"
    if mode == "chats":
        cmd_chats()
    elif mode == "list":
        cmd_list()
    elif mode == "say":
        cmd_say()
    else:
        run(mode)
