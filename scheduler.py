import asyncio
import logging
import time
import zoneinfo
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from telegram import InlineKeyboardMarkup, InlineKeyboardButton
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter

import db
from translations import t


def _user_tz(user_id: int) -> str | None:
    u = db.get_user(user_id)
    return u.get('timezone') if u else None

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(job_defaults={"misfire_grace_time": 600, "coalesce": True})

PENDING_SNOOZE = {}

def _job_id_once(reminder_id: int) -> str:
    return f"once_{reminder_id}"

def _job_id_recurring(reminder_id: int) -> str:
    return f"recurring_{reminder_id}"

async def _send_once(bot, chat_id: int, message: str, reminder_id: int, user_id: int = None,
                     retry: int = 0):
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(t('snooze_15m'), callback_data=f"snooze_{reminder_id}_15"),
            InlineKeyboardButton(t('snooze_30m'), callback_data=f"snooze_{reminder_id}_30"),
        ],
        [
            InlineKeyboardButton(t('snooze_1h'), callback_data=f"snooze_{reminder_id}_60"),
            InlineKeyboardButton(t('snooze_3h'), callback_data=f"snooze_{reminder_id}_180"),
        ],
        [
            InlineKeyboardButton(t('snooze_6h'), callback_data=f"snooze_{reminder_id}_360"),
            InlineKeyboardButton(t('snooze_tomorrow'), callback_data=f"snooze_{reminder_id}_1440"),
        ],
        [InlineKeyboardButton(t('btn_done'), callback_data=f"dismiss_{reminder_id}")],
    ])
    try:
        if retry and user_id is not None:
            # Пользователь мог отменить или перенести задачу между попытками.
            row = await asyncio.to_thread(db.get_reminder, reminder_id, user_id)
            if not row or (row["next_fire"] or 0) > time.time():
                return
        await bot.send_message(chat_id=chat_id, text=f"⏰ {message}", reply_markup=keyboard)
    except Forbidden:
        logger.info(f"Чат {chat_id} недоступен, напоминание {reminder_id} снято")
    except BadRequest:
        logger.error("Telegram отклонил напоминание %s, запись сохранена", reminder_id)
        return
    except (NetworkError, RetryAfter) as error:
        # Заново планируем отправку, не задерживая остальные напоминания.
        delay = error.retry_after + 1 if isinstance(error, RetryAfter) else (5, 20, 60, 300)[min(retry, 3)]
        if not scheduler.get_job(_job_id_once(reminder_id)):
            add_once_job(bot, reminder_id, chat_id, message, time.time() + delay, user_id, retry + 1)
        logger.warning("Сбой доставки %s, повтор через %s с", reminder_id, delay)
        return
    except Exception as e:
        logger.error("Ошибка отправки %s, запись сохранена: %s", reminder_id, type(e).__name__)
        return
    else:
        PENDING_SNOOZE[reminder_id] = {"message": message, "chat_id": chat_id}
        if len(PENDING_SNOOZE) > 512:
            PENDING_SNOOZE.pop(next(iter(PENDING_SNOOZE)))
    await _delete_sent(reminder_id)

async def _delete_sent(reminder_id: int):
    # если запись не удалить, при следующем старте она уйдёт повторно
    for attempt in range(3):
        try:
            await asyncio.to_thread(db.delete_reminder_by_id, reminder_id)
            return
        except Exception as e:
            logger.error(f"Не удалось удалить напоминание {reminder_id}: {e}")
            await asyncio.sleep(2 * (attempt + 1))

async def _send_recurring(bot, chat_id: int, message: str, reminder_id: int,
                          interval_seconds: int | None, retry=0, expected_trigger=None, deadline=None):
    job_id = _job_id_recurring(reminder_id)
    job = scheduler.get_job(job_id)
    if retry and (not job or job.trigger is not expected_trigger or time.time() >= deadline):
        return  # Расписание удалено или изменилось после первой попытки.
    next_run = getattr(job, "next_run_time", None)
    trigger = job.trigger if job else None
    try:
        await bot.send_message(chat_id=chat_id, text=f"🔔 {message}")
    except Forbidden:
        # пользователь заблокировал бота — иначе задача будет биться в стену вечно
        await _drop_unreachable(reminder_id, chat_id)
        return
    except BadRequest:
        logger.error("Telegram отклонил повторяющееся напоминание %s", reminder_id)
        return
    except (NetworkError, RetryAfter) as error:
        delay = error.retry_after + 1 if isinstance(error, RetryAfter) else (5, 20, 60, 300)[min(retry, 3)]
        when = time.time() + delay
        # Повтор не смещает основной интервал и не дублирует следующее уведомление.
        current = scheduler.get_job(job_id)
        end = getattr(trigger, "end_date", None)
        if (current and current.trigger is trigger and next_run and current.next_run_time == next_run
                and when < next_run.timestamp() and (end is None or when <= end.timestamp())):
            scheduler.add_job(
                _send_recurring, trigger=DateTrigger(run_date=datetime.fromtimestamp(when, timezone.utc)),
                args=[bot, chat_id, message, reminder_id, interval_seconds, retry + 1, trigger,
                      min(next_run.timestamp(), end.timestamp()) if end else next_run.timestamp()],
                id=f"retry_{reminder_id}", replace_existing=True,
            )
            logger.warning("Сбой доставки %s, повтор через %s с", reminder_id, delay)
        else:
            logger.warning("Сбой доставки %s, время повтора вне расписания", reminder_id)
        return
    except Exception as e:
        logger.error("Ошибка отправки %s: %s", reminder_id, type(e).__name__)
        return
    if not interval_seconds or not next_run or scheduler.get_job(job_id) is not job:
        return
    try:
        await asyncio.to_thread(db.update_next_fire, reminder_id, next_run.timestamp())
    except Exception as e:
        logger.error(f"Не удалось обновить next_fire у {reminder_id}: {e}")

def add_once_job(bot, reminder_id: int, chat_id: int, message: str, next_fire: float,
                 user_id: int = None, retry: int = 0):
    run_date = datetime.fromtimestamp(next_fire, tz=timezone.utc)
    scheduler.add_job(
        _send_once,
        trigger=DateTrigger(run_date=run_date),
        args=[bot, chat_id, message, reminder_id, user_id, retry],
        id=_job_id_once(reminder_id),
        replace_existing=True,
    )

def add_recurring_job(bot, reminder_id: int, chat_id: int, message: str,
                      interval_seconds: int, start_date: datetime = None,
                      until: float = None):
    if start_date is None:
        start_date = datetime.now(tz=timezone.utc)
        db.update_next_fire(reminder_id, time.time() + interval_seconds)

    scheduler.add_job(
        _send_recurring,
        trigger=IntervalTrigger(seconds=interval_seconds, start_date=start_date,
                                end_date=_end_date(until)),
        args=[bot, chat_id, message, reminder_id, interval_seconds],
        id=_job_id_recurring(reminder_id),
        replace_existing=True,
    )

def _end_date(until: float):
    return datetime.fromtimestamp(until, tz=timezone.utc) if until else None

CRON_DAYS = {"mon-fri": "mon-fri", "sat,sun": "sat,sun"}

async def _send_cron(bot, chat_id: int, message: str, reminder_id: int):
    await _send_recurring(bot, chat_id, message, reminder_id, None)

async def _drop_unreachable(reminder_id: int, chat_id: int):
    logger.info(f"Чат {chat_id} недоступен, снимаю напоминание {reminder_id}")
    remove_job(reminder_id, "recurring")
    try:
        await asyncio.to_thread(db.delete_reminder_by_id, reminder_id)
    except Exception as e:
        logger.error(f"Не удалось снять напоминание {reminder_id}: {e}")

def add_cron_job(bot, reminder_id: int, chat_id: int, message: str,
                 days: str, at_time: str, tz_name: str = None, until: float = None):
    hour, minute = (at_time or "09:00").split(":")
    try:
        tz = zoneinfo.ZoneInfo(tz_name) if tz_name else timezone.utc
    except Exception:
        tz = timezone.utc
    scheduler.add_job(
        _send_cron,
        trigger=CronTrigger(day_of_week=CRON_DAYS.get(days, "mon-fri"),
                            hour=int(hour), minute=int(minute),
                            timezone=tz, end_date=_end_date(until)),
        args=[bot, chat_id, message, reminder_id],
        id=_job_id_recurring(reminder_id),
        replace_existing=True,
    )

async def _maintenance():
    try:
        await asyncio.to_thread(db.purge_old_usage)
        await asyncio.to_thread(db.delete_expired_reminders)
    except Exception as e:
        logger.error(f"Ошибка ночной уборки: {e}")

def add_maintenance_job():
    scheduler.add_job(
        _maintenance,
        trigger=IntervalTrigger(hours=24, start_date=datetime.now(tz=timezone.utc)),
        id="maintenance",
        replace_existing=True,
    )

def remove_job(reminder_id: int, type_: str):
    job_id = _job_id_once(reminder_id) if type_ == "once" else _job_id_recurring(reminder_id)
    for target in ([job_id] if type_ == "once" else [job_id, f"retry_{reminder_id}"]):
        try:
            scheduler.remove_job(target)
        except Exception:
            pass

def shift_wall_clock(next_fire: float, old_tz: str, new_tz: str) -> float:
    """Оставляет то же время на часах, но уже в новом поясе."""
    try:
        old, new = zoneinfo.ZoneInfo(old_tz or "UTC"), zoneinfo.ZoneInfo(new_tz or "UTC")
    except Exception:
        return next_fire
    local = datetime.fromtimestamp(next_fire, tz=old)
    return local.replace(tzinfo=new).timestamp()

def reschedule_user(bot, user_id: int, old_tz: str, new_tz: str) -> int:
    """После смены города переносит напоминания, заданные временем на часах."""
    if old_tz == new_tz:
        return 0
    moved = 0
    for row in db.get_reminders(user_id):
        try:
            if row.get("days_of_week"):
                # у расписания времени в базе нет, достаточно пересобрать задачу
                add_cron_job(bot, row["id"], row["chat_id"], row["message"],
                             row["days_of_week"], row.get("at_time"), new_tz, row.get("until"))
                moved += 1
                continue

            if not row.get("wall_clock") or not row.get("next_fire"):
                continue

            new_fire = shift_wall_clock(row["next_fire"], old_tz, new_tz)
            if row["type"] == "recurring" and row.get("interval_seconds"):
                while new_fire <= time.time():
                    new_fire += row["interval_seconds"]
            elif new_fire <= time.time():
                continue  # сдвиг увёл бы напоминание в прошлое — оставляем как есть

            db.update_next_fire(row["id"], new_fire)
            remove_job(row["id"], row["type"])
            if row["type"] == "recurring":
                add_recurring_job(bot, row["id"], row["chat_id"], row["message"],
                                  row["interval_seconds"],
                                  start_date=datetime.fromtimestamp(new_fire, tz=timezone.utc),
                                  until=row.get("until"))
            else:
                add_once_job(bot, row["id"], row["chat_id"], row["message"], new_fire, row["user_id"])
            moved += 1
        except Exception as e:
            logger.error(f"Не удалось перенести напоминание {row.get('id')}: {e}")
    return moved

def restore_jobs(bot):
    try:
        rows = db.get_all_reminders()
    except Exception as e:
        logger.error(f"Не удалось прочитать напоминания при старте: {e}")
        raise
    overdue_offset = 0
    # без кэша это запрос к базе на каждое напоминание, а не на человека
    tz_cache = {}

    def tz_of(user_id):
        if user_id not in tz_cache:
            tz_cache[user_id] = _user_tz(user_id)
        return tz_cache[user_id]

    for row in rows:
        try:
            if row.get("until") and row["until"] < time.time():
                db.delete_reminder_by_id(row["id"])
                continue

            if row.get("days_of_week"):
                add_cron_job(bot, row["id"], row["chat_id"], row["message"],
                             row["days_of_week"], row.get("at_time"),
                             tz_of(row["user_id"]), row.get("until"))
                continue

            if row["type"] == "once":
                if row["next_fire"] and row["next_fire"] > time.time():
                    add_once_job(bot, row["id"], row["chat_id"], row["message"], row["next_fire"], row["user_id"])
                else:
                    overdue_message = t('overdue', msg=row['message'])
                    overdue_offset = min(overdue_offset + 2, 600)
                    add_once_job(bot, row["id"], row["chat_id"], overdue_message,
                                 time.time() + 5 + overdue_offset, row["user_id"])

            elif row["type"] == "recurring":
                if not row.get("interval_seconds"):
                    logger.warning(f"Skip recurring {row['id']}: no interval_seconds")
                    continue
                next_fire = row["next_fire"]
                if next_fire:
                    now = time.time()
                    if next_fire < now:
                        elapsed = now - next_fire
                        periods_missed = int(elapsed / row["interval_seconds"]) + 1
                        next_fire = next_fire + periods_missed * row["interval_seconds"]
                        db.update_next_fire(row["id"], next_fire)
                    start_date = datetime.fromtimestamp(next_fire, tz=timezone.utc)
                else:
                    start_date = None

                add_recurring_job(bot, row["id"], row["chat_id"], row["message"],
                                   row["interval_seconds"], start_date=start_date,
                                   until=row.get("until"))
        except Exception as e:
            logger.error(f"Failed to restore reminder {row.get('id')}: {e}")
