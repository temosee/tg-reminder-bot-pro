import re
import time
import dateparser
import zoneinfo
from datetime import datetime, timedelta
import config

_TZ = zoneinfo.ZoneInfo(config.TIMEZONE)

def _get_tz(tz_name: str | None) -> zoneinfo.ZoneInfo:
    if tz_name:
        try:
            return zoneinfo.ZoneInfo(tz_name)
        except Exception:
            pass
    return _TZ

WORD_NUMBERS = {
    "одну": 1, "одной": 1, "один": 1, "одного": 1,
    "два": 2, "две": 2, "двух": 2, "двум": 2, "пару": 2, "пара": 2,
    "три": 3, "трёх": 3, "трех": 3,
    "четыре": 4, "четырёх": 4, "четырех": 4,
    "пять": 5, "шесть": 6, "семь": 7, "восемь": 8,
    "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12,
    "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15,
    "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
    "двадцать": 20, "тридцать": 30, "сорок": 40,
    "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
    "сто": 100, "двести": 200, "триста": 300,
    "тысяча": 1000, "тысячу": 1000, "тысячи": 1000,
    "миллион": 1000000, "миллиона": 1000000,
    "полтора": 1.5, "полторы": 1.5,
    "1.5": 1.5, "1,5": 1.5,
}

UNITS_TO_SECONDS = {
    "секунду": 1, "секунды": 1, "секунд": 1, "сек": 1,
    "минуту": 60, "минуты": 60, "минут": 60, "минуток": 60, "мин": 60,
    "час": 3600, "часа": 3600, "часов": 3600, "часок": 3600, "часика": 3600, "часиков": 3600, "ч": 3600,
    "день": 86400, "дня": 86400, "дней": 86400, "дне": 86400, "дни": 86400,
    "сутки": 86400, "суток": 86400, "сутей": 86400,
    "неделю": 604800, "недели": 604800, "недель": 604800, "неделя": 604800, "неделе": 604800,
    "месяц": 2592000, "месяца": 2592000, "месяцев": 2592000, "месяце": 2592000,
    "год": 31536000, "года": 31536000, "лет": 31536000,
}

# Часы по умолчанию для частей дня
TIME_OF_DAY = {
    "утром": 8, "утра": 8, "с утра": 8,
    "на завтрак": 8, "завтрак": 8, "завтрака": 8,
    "днём": 13, "днем": 13, "в обед": 13, "обед": 13, "обеда": 13, "на обед": 13,
    "вечером": 17, "вечера": 17, "вечерком": 17, "ближе к вечеру": 18,
    "на ужин": 19, "ужин": 19, "ужина": 19,
    "перед сном": 22, "ночью": 22, "ночи": 22,
    "в полночь": 0, "полночь": 0, "полуночи": 0,
    "в полдень": 12, "полдень": 12, "полудня": 12,
}

# Дни недели (рус. → weekday 0=пн)
WEEKDAYS_RU = {
    "понедельник": 0, "понедельника": 0,
    "вторник": 1, "вторника": 1,
    "среду": 2, "среды": 2,
    "четверг": 3, "четверга": 3,
    "пятницу": 4, "пятницы": 4,
    "субботу": 5, "субботы": 5,
    "воскресенье": 6, "воскресенья": 6,
}

# Множественные формы для "по [день]ам"
WEEKDAYS_PLURAL_RU = {
    "понедельникам": 0, "вторникам": 1, "средам": 2, "четвергам": 3,
    "пятницам": 4, "субботам": 5, "воскресеньям": 6,
}

_ALL_UNITS = (
    r"секунд[у-ы]?|сек|минут[у-ыок]*|мин|часи?[кова]*|час[а-ов]*|ч(?=\s|$)"
    r"|дн[яейи]|день|дней|сутки?|суток|недел[юьие]|недель|месяц(?:ев|а|е)?|год|года|лет"
)

_WEEKDAY_PAT = "|".join(WEEKDAYS_RU.keys())
_WEEKDAY_PLURAL_PAT = "|".join(WEEKDAYS_PLURAL_RU.keys())

MONTHS_RU = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}

WEEKDAY_SETS_RU = {
    "mon-fri": r"по\s+будням|по\s+рабочим\s+дням|каждый\s+будний\s+день",
    "sat,sun": r"по\s+выходным|каждые\s+выходные",
}
_UNTIL_RU = (
    r"\bдо\s+(?:(\d{1,2})\s+(" + "|".join(MONTHS_RU) + r")(?:\s+(\d{4}))?"
    r"|(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?)"
)
_UNTIL_EN = (
    r"\b(?:until|till|through)\s+(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?"
)

# «15.09» — дата, но «в 15.09» — это время, поэтому предлог отсекаем
NUMERIC_DATE = re.compile(r"(?<!\w)(?<!в )(?<!в  )(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?!\d)")

MONTH_DAYS = {1: 31, 2: 29, 3: 31, 4: 30, 5: 31, 6: 30,
              7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}

def impossible_date(text: str) -> str | None:
    """Возвращает сообщение об ошибке, если названа несуществующая дата."""
    pairs = []
    m = re.search(r"\b(\d{1,2})\s+(" + "|".join(MONTHS_RU) + r")\b", text)
    if m:
        pairs.append((int(m.group(1)), MONTHS_RU[m.group(2)]))
    m = NUMERIC_DATE.search(text)
    if m:
        pairs.append((int(m.group(1)), int(m.group(2))))
    for day, month in pairs:
        if not 1 <= month <= 12:
            return f"Месяца с номером {month} не бывает."
        if day < 1 or day > MONTH_DAYS[month]:
            return f"Такой даты не существует — в этом месяце дней не больше {MONTH_DAYS[month]}."
        if (day, month) == (29, 2):
            year = datetime.now().year
            if not any(_is_leap(year + off) for off in (0, 1)):
                return f"29 февраля бывает только в високосный год, ближайший — {_next_leap(year)}."
    return None

def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)

def _next_leap(year: int) -> int:
    while not _is_leap(year):
        year += 1
    return year

def _match_weekday_set(text: str, sets: dict) -> str | None:
    for days, pattern in sets.items():
        if re.search(pattern, text, re.IGNORECASE):
            return days
    return None

def _end_of_day(year: int, month: int, day: int, tz) -> float | None:
    try:
        return datetime(year, month, day, 23, 59, 59, tzinfo=tz).timestamp()
    except ValueError:
        return None

def _parse_until(text: str, tz: zoneinfo.ZoneInfo = None) -> float | None:
    tz = tz or _get_tz(None)
    now = datetime.now(tz=tz)

    m = re.search(_UNTIL_RU, text, re.IGNORECASE)
    if m:
        if m.group(1):
            day, month = int(m.group(1)), MONTHS_RU[m.group(2).lower()]
            year = int(m.group(3)) if m.group(3) else now.year
        else:
            day, month = int(m.group(4)), int(m.group(5))
            year = m.group(6)
            year = int(year) if year else now.year
            if year < 100:
                year += 2000
        ts = _end_of_day(year, month, day, tz)
        if ts is not None and ts < time.time() and not (m.group(3) or m.group(6)):
            ts = _end_of_day(year + 1, month, day, tz)
        return ts

    return None

def mentions_clock_time(text: str, tz: zoneinfo.ZoneInfo = None) -> bool:
    """Названо ли в тексте время на часах («в 9:00», «утром»), а не длительность."""
    tz = tz or _get_tz(None)
    lower = _normalize(text.lower())
    if _resolve_tod(lower) is not None:
        return True
    base = datetime.now(tz=tz).replace(second=0, microsecond=0)
    return _resolve_time(base, lower) is not None

def _time_for_weekday_set(text: str, tz: zoneinfo.ZoneInfo) -> tuple[int, int]:
    base = datetime.now(tz=tz).replace(second=0, microsecond=0)
    ts = _resolve_time(base, text)
    if ts is None:
        hour = _resolve_tod(text)
        return (hour, 0) if hour is not None else (9, 0)
    d = datetime.fromtimestamp(ts, tz=tz)
    return d.hour, d.minute

def _next_weekday_set(days: str, hour: int, minute: int, tz: zoneinfo.ZoneInfo) -> float:
    allowed = {0, 1, 2, 3, 4} if days == "mon-fri" else {5, 6}
    now = datetime.now(tz=tz)
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    while candidate.weekday() not in allowed:
        candidate += timedelta(days=1)
    return candidate.timestamp()

def _parse_number(s: str) -> float | None:
    s = s.strip().lower()
    if s in WORD_NUMBERS:
        return WORD_NUMBERS[s]
    parts = s.split()
    if len(parts) == 2:
        a, b = WORD_NUMBERS.get(parts[0]), WORD_NUMBERS.get(parts[1])
        if a is not None and b is not None and a >= 10 and 0 < b < 10:
            return a + b
    try:
        return float(s)
    except ValueError:
        return None

def _normalize(text: str) -> str:
    """Нормализует разговорные синонимы перед разбором."""
    # «Завтра 15:00» — время указано и без предлога.
    text = re.sub(r"\b(завтра|послезавтра|сегодня|напомни|напомни мне|"
                  + _WEEKDAY_PAT + r"),?\s+(?=\d{1,2}:\d{2}\b)", r"\1 в ", text, flags=re.I)
    # Приводим часы к 24-часовому виду до выбора ветки (дата, будни, повтор).
    def clock(match):
        hour, minute, period = int(match[2]), int(match[3]), (match[4] or "").lower()
        if hour <= 12 and period:
            hour = hour % 12 + (12 if period.startswith(("веч", "дн")) else 0)
        return f"{match[1]} {hour:02d}:{minute:02d}"

    text = re.sub(
        r"\b(в|на(?=\s+\d{1,2}:))\s+(\d{1,2})[:.](\d{2})\b"
        r"(?:\s*(утра|утром|вечера|вечером|дня|днем|днём|ночи|ночью)\b)?",
        clock, text, flags=re.I,
    )
    subs = [
        (r"\bминуток\b", "минут"),
        (r"\bминутк[уи]\b", "минуту"),
        (r"\bчасок\b", "час"),
        (r"\bчасика?\b", "час"),
        (r"\bденёк\b", "день"),
        (r"\bдень?ка\b", "дня"),
        (r"\bнедельк[уи]\b", "неделю"),
        (r"\bсекундочк[уи]\b", "секунду"),
        (r"\bвечерком\b", "вечером"),
        (r"\bутречком\b", "утром"),
        (r"\bночкой\b",   "ночью"),
        (r"\bполчас[аик]*\b", "30 минут"),
        (r"\bпол\s+час[аик]*\b", "30 минут"),
        (r"\bполминут[ыи]?\b", "30 секунд"),
        (r"\bпол\s+минут[ыи]?\b", "30 секунд"),
        (r"\bполовин[уы]\s+час[аик]*\b", "30 минут"),
        (r"\bчетверт[ьи]\s+час[аик]*\b", "15 минут"),
        (r"\bчетверт[ьи]\s+минут[ыи]?\b", "15 секунд"),
        (r"\b(\d+),(\d+)\b", r"\1.\2"),
        (r"\bдва\s+с\s+половиной\b", "2.5"),
        (r"\bтри\s+с\s+половиной\b", "3.5"),
        (r"\bчетыре\s+с\s+половиной\b", "4.5"),
        (r"\bпять\s+с\s+половиной\b", "5.5"),
        # Дробная длительность не должна попасть в разбор дат как «2 мая».
        (r"\b(через|каждые|раз в)\s+час\s+с\s+четвертью\b", r"\1 75 минут"),
        (r"\b(через|каждые|раз в)\s+час\s+с\s+половиной\b", r"\1 90 минут"),
        (r"\bбудильник\b", "напоминание"),      # будильник → напоминание (trigger + normalize)
        (r"\bна\s+(\d{1,2}:\d{2})\b", r"в \1"),                              # на 23:00 → в 23:00
        (r"\bна\s+(\d{1,2})\s+(час)", r"в \1 \2"),                          # на 7 часов → в 7 часов
        (r"\bна\s+(\d{1,2})\s+(утра|дня|вечера|ночи)\b", r"в \1 \2"),       # на 7 утра → в 7 утра
        (r"\b(?:около|примерно|где-?то)\s+(в\s+)?(\d{1,2}[:.]\d{2})\b", r"в \2"),  # около 15:00 → в 15:00
        (r"\b(?:около|примерно|где-?то)\s+(в\s+)?(\d{1,2})\s+(час|утра|дня|вечера|ночи)\b", r"в \2 \3"),
        (r"\bна\s+(?=завтра\b|сегодня\b|послезавтра\b)", ""),               # на завтра → завтра
        (r"\bчасо\b", "часов"),
        (r"\bминутк?\b", "минут"),
    ]
    for pat, repl in subs:
        text = re.sub(pat, repl, text, flags=re.IGNORECASE)
    text = re.sub(
        r"\b(через|каждые|раз в)\s+(\d{1,3}\.\d{1,2})\s+(?:час(?:а|ов)?|ч)\b",
        lambda m: f"{m[1]} {round(float(m[2]) * 3600)} секунд", text, flags=re.I,
    )
    return text

def _next_weekday(target_wd: int, tz: zoneinfo.ZoneInfo = None) -> datetime:
    """Возвращает дату следующего вхождения дня недели (не сегодня)."""
    if tz is None:
        tz = _TZ
    now = datetime.now(tz=tz)
    days_ahead = target_wd - now.weekday()
    if days_ahead <= 0:
        days_ahead += 7
    return now + timedelta(days=days_ahead)

def _resolve_tod(text: str) -> int | None:
    """Возвращает час по умолчанию для части дня из текста, или None."""
    for phrase, h in TIME_OF_DAY.items():
        if re.search(r"\b" + re.escape(phrase) + r"\b", text):
            return h
    return None

def _resolve_time(base_day: datetime, text: str) -> float | None:
    """Возвращает timestamp для base_day с учётом времени из текста."""
    m_hm = re.search(r"в\s+(\d{1,2})[:.](\d{2})", text)
    m_h_tod = re.search(r"в\s+(\d{1,2})\s+час(?:ов|а)?\s*(утра|дня|вечера|ночи)\b", text)
    m_h  = re.search(r"в\s+(\d{1,2})\s+час(?:ов|а)?\b", text)
    m_h1 = re.search(r"\bв\s+час\s+(дня|ночи|вечера)?\b", text)
    m_tod_d = re.search(r"в\s+(\d{1,2})(?::(\d{2}))?\s*(утра|дня|вечера|ночи)\b", text)
    m_s_h = re.search(r"\bс\s+(\d{1,2})(?::(\d{2}))?\s*час(?:ов|а)?\b", text)
    m_s_tod = re.search(r"\bс\s+(\d{1,2})\s*(утра|вечера|ночи|дня)\b", text)

    if m_hm:
        h, mn = int(m_hm.group(1)), int(m_hm.group(2))
        if 0 <= h <= 23:
            return base_day.replace(hour=h, minute=mn, second=0, microsecond=0).timestamp()
    if m_h_tod:
        h_raw, tod = int(m_h_tod.group(1)), m_h_tod.group(2)
        h = h_raw % 12 if tod == "утра" else h_raw % 12 + 12
        return base_day.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
    if m_tod_d:
        h_raw = int(m_tod_d.group(1))
        mn = int(m_tod_d.group(2) or 0)
        tod = m_tod_d.group(3)
        h = h_raw % 12 if tod in ("утра", "ночи") else h_raw % 12 + 12
        return base_day.replace(hour=h, minute=mn, second=0, microsecond=0).timestamp()
    if m_h:
        h = int(m_h.group(1))
        if 0 <= h <= 23:
            return base_day.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
    if m_h1:
        tod = m_h1.group(1)
        h = 1 if tod == "ночи" else 13
        return base_day.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
    if m_s_h:
        h = int(m_s_h.group(1))
        mn = int(m_s_h.group(2) or 0)
        if 0 <= h <= 23:
            return base_day.replace(hour=h, minute=mn, second=0, microsecond=0).timestamp()
    if m_s_tod:
        h_raw, tod = int(m_s_tod.group(1)), m_s_tod.group(2)
        h = h_raw % 12 if tod in ("утра", "ночи") else h_raw % 12 + 12
        if 0 <= h <= 23:
            return base_day.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
    m_bare = re.search(r"\bв\s+(\d{1,2})(?:[:.](\d{2}))?\b", text)
    if m_bare:
        h = int(m_bare.group(1))
        mn = int(m_bare.group(2) or 0)
        if 0 <= h <= 23:
            return base_day.replace(hour=h, minute=mn, second=0, microsecond=0).timestamp()
    h = _resolve_tod(text)
    if h is not None:
        return base_day.replace(hour=h, minute=0, second=0, microsecond=0).timestamp()
    return None

def _parse_interval(text: str, tz: zoneinfo.ZoneInfo = None) -> int | None:
    if tz is None:
        tz = _TZ
    text = text.lower().strip()
    text = _normalize(text)

    if re.search(r"каждый\s+час|ежечасно", text):
        return 3600
    if re.search(r"каждую\s+минуту", text):
        return 60
    if re.search(r"каждую\s+секунду", text):
        return 1
    if re.search(r"каждый\s+день|каждые?\s+сутки|ежедневно", text):
        return 86400
    if re.search(r"каждую\s+неделю", text):
        return 604800
    if re.search(r"каждый\s+месяц|ежемесячно", text):
        return 2592000
    if re.search(r"каждый\s+год|ежегодно", text):
        return 31536000

    m_wd_rec = re.search(r"\b(?:каждый|каждую|каждое)\s+(" + _WEEKDAY_PAT + r")\b", text)
    if m_wd_rec:
        return 604800

    # "по [день недели]ам" — каждую неделю в этот день
    m_po = re.search(r"\bпо\s+(" + _WEEKDAY_PLURAL_PAT + r")\b", text)
    if m_po:
        return 604800

    # раз в час/минуту/день/неделю (без числа)
    m_raz_solo = re.search(
        r"раз\s+в\s+(час|минуту|день|сутки|неделю|месяц|год)\b",
        text
    )
    if m_raz_solo:
        return UNITS_TO_SECONDS.get(m_raz_solo.group(1), 3600)

    # раз в N дней/недель/месяцев/часов/минут
    m_raz = re.search(
        r"раз\s+в\s+([\wа-яё]+)\s+(секунд[у-ы]?|сек|минут[у-ы]?|мин|час[а-ов]*|ч|дн[яейи]|день|дней|сутки?|недел[юьи]|недель|месяц(?:ев|а|е)?|год|года|лет)\b",
        text
    )
    if m_raz:
        num = _parse_number(m_raz.group(1))
        unit = m_raz.group(2)
        if num is not None:
            mult = UNITS_TO_SECONDS.get(unit, 86400)
            return int(num * mult)

    # каждые N дней/недель
    m_days = re.search(
        r"каждые?\s+([\wа-яё]+)\s+(дн[яейи]|день|дней|сутки?|недел[юьи]|недель)\b",
        text
    )
    if m_days:
        num = _parse_number(m_days.group(1))
        unit = m_days.group(2)
        if num is not None:
            mult = UNITS_TO_SECONDS.get(unit, 86400)
            return int(num * mult)

    # каждые N минут/часов
    m = re.search(
        r"каждые?\s+([\wа-яё.,]+(?:\s+[\wа-яё]+)?)\s+(секунд[у-ы]?|сек|минут[у-ы]?|мин|час[а-ов]*|ч)\b",
        text
    )
    if m:
        num = _parse_number(m.group(1))
        unit = m.group(2)
        if num is not None:
            mult = UNITS_TO_SECONDS.get(unit, 60)
            return int(num * mult)

    return None

def _parse_once_delta(text: str, tz: zoneinfo.ZoneInfo = None) -> float | None:
    """Разбирает относительное/именованное время → unix timestamp."""
    if tz is None:
        tz = _TZ
    text = _normalize(text.lower())

    if re.search(r"\bзавтра\b", text):
        tomorrow = datetime.now(tz=tz) + timedelta(days=1)
        ts = _resolve_time(tomorrow, text)
        return ts if ts is not None else time.time() + 86400

    if re.search(r"\bпослезавтра\b", text):
        day2 = datetime.now(tz=tz) + timedelta(days=2)
        ts = _resolve_time(day2, text)
        return ts if ts is not None else time.time() + 172800

    if re.search(r"\bсегодня\b", text):
        today = datetime.now(tz=tz)
        ts = _resolve_time(today, text)
        if ts is not None:
            if ts < time.time():
                ts += 86400
            return ts
        return None  # "сегодня" без времени → не распознаём как дельту

    _MONTHS_RU = {
        "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
        "мая": 5, "июня": 6, "июля": 7, "августа": 8,
        "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
    }
    _ORDINAL_DAY = {
        "первого": 1, "второго": 2, "третьего": 3,
        "четвёртого": 4, "четвертого": 4, "пятого": 5, "шестого": 6,
        "седьмого": 7, "восьмого": 8, "девятого": 9, "десятого": 10,
        "одиннадцатого": 11, "двенадцатого": 12, "тринадцатого": 13,
        "четырнадцатого": 14, "пятнадцатого": 15, "шестнадцатого": 16,
        "семнадцатого": 17, "восемнадцатого": 18, "девятнадцатого": 19,
        "двадцатого": 20, "двадцать первого": 21, "двадцать второго": 22,
        "двадцать третьего": 23, "двадцать четвёртого": 24, "двадцать четвертого": 24,
        "двадцать пятого": 25, "двадцать шестого": 26, "двадцать седьмого": 27,
        "двадцать восьмого": 28, "двадцать девятого": 29,
        "тридцатого": 30, "тридцать первого": 31,
    }
    m_dm = re.search(r"\b(\d{1,2})\s+(" + "|".join(_MONTHS_RU) + r")\b", text)
    m_dm_word = re.search(r"\b(" + "|".join(sorted(_ORDINAL_DAY, key=len, reverse=True)) + r")\s+(" + "|".join(_MONTHS_RU) + r")\b", text)
    m_dm_num = NUMERIC_DATE.search(text)
    if m_dm or m_dm_word or m_dm_num:
        year_hint = None
        if m_dm:
            day = int(m_dm.group(1))
            month = _MONTHS_RU[m_dm.group(2)]
        elif m_dm_word:
            day = _ORDINAL_DAY[m_dm_word.group(1)]
            month = _MONTHS_RU[m_dm_word.group(2)]
        else:
            day, month = int(m_dm_num.group(1)), int(m_dm_num.group(2))
            if m_dm_num.group(3):
                year_hint = int(m_dm_num.group(3))
                year_hint += 2000 if year_hint < 100 else 0
        now = datetime.now(tz=tz)
        if year_hint:
            try:
                target = now.replace(year=year_hint, month=month, day=day,
                                     hour=9, minute=0, second=0, microsecond=0)
            except ValueError:
                return None
            ts = _resolve_time(target, text)
            return ts if ts is not None else target.timestamp()
        for year_off in (0, 1):
            try:
                target = now.replace(year=now.year + year_off, month=month, day=day,
                                     hour=9, minute=0, second=0, microsecond=0)
            except ValueError:
                continue
            if target.timestamp() > time.time():
                ts = _resolve_time(target, text)
                return ts if ts is not None else target.timestamp()
        return None

    _ORDINAL_TO_DAY = {
        "первого": 1, "второго": 2, "третьего": 3,
        "четвёртого": 4, "четвертого": 4, "пятого": 5, "шестого": 6,
        "седьмого": 7, "восьмого": 8, "девятого": 9, "десятого": 10,
        "одиннадцатого": 11, "двенадцатого": 12, "тринадцатого": 13,
        "четырнадцатого": 14, "пятнадцатого": 15, "шестнадцатого": 16,
        "семнадцатого": 17, "восемнадцатого": 18, "девятнадцатого": 19,
        "двадцатого": 20, "двадцать первого": 21, "двадцать второго": 22,
        "двадцать третьего": 23, "двадцать четвёртого": 24, "двадцать четвертого": 24,
        "двадцать пятого": 25, "двадцать шестого": 26, "двадцать седьмого": 27,
        "двадцать восьмого": 28, "двадцать девятого": 29,
        "тридцатого": 30, "тридцать первого": 31,
    }
    _day_num = None
    m_day_digit = re.search(r'\b(\d{1,2})(?:-?го|-?е|-?ое|-?ого)?\s+числ[а-яё]*\b', text)
    m_day_word = re.search(r'\b(' + '|'.join(sorted(_ORDINAL_TO_DAY, key=len, reverse=True)) + r')\s+числ[а-яё]*\b', text)
    m_day_short = re.search(r'\b(\d{1,2})-го\b(?!\s+числ)', text)
    if m_day_digit:
        _day_num = int(m_day_digit.group(1))
    elif m_day_word:
        _day_num = _ORDINAL_TO_DAY[m_day_word.group(1)]
    elif m_day_short:
        _day_num = int(m_day_short.group(1))
    if _day_num and 1 <= _day_num <= 31:
        now = datetime.now(tz=tz)
        try:
            target = now.replace(day=_day_num, hour=9, minute=0, second=0, microsecond=0)
        except ValueError:
            target = None
        if target is None or target.timestamp() <= time.time():
            try:
                m, y = (now.month % 12 + 1, now.year + (1 if now.month == 12 else 0))
                target = now.replace(year=y, month=m, day=_day_num, hour=9, minute=0, second=0, microsecond=0)
            except ValueError:
                target = None
        if target:
            ts = _resolve_time(target, text)
            return ts if ts is not None else target.timestamp()

    m_next_wd = re.search(r"\bследующ(?:ую|ий|ее|его|ей)\s+(" + _WEEKDAY_PAT + r")\b", text)
    if m_next_wd:
        wd = WEEKDAYS_RU[m_next_wd.group(1)]
        now = datetime.now(tz=tz)
        days_ahead = (wd - now.weekday()) % 7
        if days_ahead < 7:
            days_ahead += 7  # "следующую" = всегда следующая неделя
        if days_ahead == 0:
            days_ahead = 7
        target_day = now + timedelta(days=days_ahead)
        ts = _resolve_time(target_day, text)
        if ts is not None:
            return ts
        return target_day.replace(hour=9, minute=0, second=0, microsecond=0).timestamp()

    m_wd = re.search(r"\bв\s+(" + _WEEKDAY_PAT + r")\b", text)
    if m_wd:
        wd = WEEKDAYS_RU[m_wd.group(1)]
        target_day = _next_weekday(wd, tz)
        ts = _resolve_time(target_day, text)
        if ts is not None:
            return ts
        # нет времени — ставим 09:00
        return target_day.replace(hour=9, minute=0, second=0, microsecond=0).timestamp()

    return _parse_duration(text, tz)


def _parse_duration(text: str, tz: zoneinfo.ZoneInfo) -> float | None:
    """Срок от текущего момента, без подстановки времени по одной дате."""
    if re.search(r"через\s+неделю\b", text):
        return time.time() + 604800
    if re.search(r"через\s+(?:день|сутки)\b", text):
        return time.time() + 86400
    if re.search(r"через\s+час\b", text):
        return time.time() + 3600
    if re.search(r"через\s+минуту\b", text):
        return time.time() + 60
    if re.search(r"через\s+секунду\b", text):
        return time.time() + 1
    if re.search(r"через\s+месяц\b", text):
        return time.time() + 2592000
    if re.search(r"через\s+год\b", text):
        return time.time() + 31536000

    def _resolve_unit(unit: str, num: float) -> float | None:
        mult = UNITS_TO_SECONDS.get(unit)
        if mult is None:
            for key, val in UNITS_TO_SECONDS.items():
                if unit.startswith(key[:3]):
                    mult = val
                    break
        if mult:
            target_ts = time.time() + num * mult
            if target_ts > 4102444800:  # > year 2100
                return target_ts  # будет отфильтровано лимитом в parse()
            if mult >= 86400:
                target_dt = datetime.fromtimestamp(target_ts, tz=tz)
                resolved = _resolve_time(target_dt, text)
                if resolved is not None:
                    return resolved
            return target_ts
        return None

    # "через N единиц" — обычный порядок
    m = re.search(rf"через\s+([\wа-яё.,]+(?:\s+[\wа-яё]+)?)\s+({_ALL_UNITS})\b", text)
    if m:
        num = _parse_number(m.group(1))
        if num is not None:
            ts = _resolve_unit(m.group(2), num)
            if ts:
                return ts

    # "через единиц N" — обратный порядок ("через минут 30")
    m_inv = re.search(rf"через\s+({_ALL_UNITS})\s+([\wа-яё\d]+)\b", text)
    if m_inv:
        num = _parse_number(m_inv.group(2))
        if num is not None:
            ts = _resolve_unit(m_inv.group(1), num)
            if ts:
                return ts

    # "единиц через N" — ещё один порядок ("минут через 20")
    m_inv2 = re.search(rf"({_ALL_UNITS})\s+через\s+([\wа-яё\d]+)\b", text)
    if m_inv2:
        num = _parse_number(m_inv2.group(2))
        if num is not None:
            ts = _resolve_unit(m_inv2.group(1), num)
            if ts:
                return ts

    m_before = re.search(rf"за\s+({_NUM_PAT})\s+({_ALL_UNITS})\s+до\b", text)
    if m_before:
        num = _parse_number(m_before.group(1))
        unit_str = m_before.group(2)
        if num is not None:
            mult = UNITS_TO_SECONDS.get(unit_str)
            if mult is None:
                for key, val in UNITS_TO_SECONDS.items():
                    if unit_str.startswith(key[:3]):
                        mult = val
                        break
            if mult:
                offset = int(num * mult)
                abs_ts = _parse_once_absolute(text, tz)
                if abs_ts:
                    return abs_ts - offset

    return None

def _parse_once_absolute(text: str, tz: zoneinfo.ZoneInfo = None) -> float | None:
    """Разбирает абсолютное время → unix timestamp."""
    if tz is None:
        tz = _TZ
    lower = _normalize(text.lower())

    def _today_or_tomorrow(h: int, mn: int = 0) -> float:
        now = datetime.now(tz=tz)
        target = now.replace(hour=h, minute=mn, second=0, microsecond=0)
        if target.timestamp() < time.time():
            target += timedelta(days=1)
        return target.timestamp()

    # "каждый/каждую/каждое [день недели]" или "по [день]ам" — следующее вхождение
    m_rec_wd = re.search(r"\b(?:каждый|каждую|каждое)\s+(" + _WEEKDAY_PAT + r")\b", lower)
    m_po_wd = re.search(r"\bпо\s+(" + _WEEKDAY_PLURAL_PAT + r")\b", lower)
    if m_rec_wd or m_po_wd:
        wd = WEEKDAYS_RU[m_rec_wd.group(1)] if m_rec_wd else WEEKDAYS_PLURAL_RU[m_po_wd.group(1)]
        now_dt = datetime.now(tz=tz)
        days_ahead = wd - now_dt.weekday()
        if days_ahead < 0:
            days_ahead += 7
        target_day = now_dt + timedelta(days=days_ahead)
        ts = _resolve_time(target_day, lower)
        if ts is None:
            ts = target_day.replace(hour=9, minute=0, second=0, microsecond=0).timestamp()
        if ts <= time.time():
            ts += 604800
        return ts

    # "в обед"
    if re.search(r"\bв\s+обед\b|\bобед\b", lower):
        return _today_or_tomorrow(13)

    # "в час дня/ночи" — 13:00 или 01:00
    m_h1 = re.search(r"\bв\s+час\s+(дня|ночи|вечера)?\b", lower)
    if m_h1:
        tod = m_h1.group(1)
        h = 1 if tod == "ночи" else 13
        return _today_or_tomorrow(h)

    # "с N часов/часа" — время начала
    m_s_h = re.search(r"\bс\s+(\d{1,2})(?::(\d{2}))?\s*час(?:ов|а)?\b", lower)
    if m_s_h:
        h = int(m_s_h.group(1))
        mn = int(m_s_h.group(2) or 0)
        if 0 <= h <= 23:
            return _today_or_tomorrow(h, mn)

    # "с N утра/вечера/дня/ночи"
    m_s_tod = re.search(r"\bс\s+(\d{1,2})\s*(утра|вечера|ночи|дня)\b", lower)
    if m_s_tod:
        h_raw, tod = int(m_s_tod.group(1)), m_s_tod.group(2)
        h = h_raw % 12 if tod in ("утра", "ночи") else h_raw % 12 + 12
        if 0 <= h <= 23:
            return _today_or_tomorrow(h)

    # "с утра" / "утром" / "вечером" etc. без числа
    h_tod = _resolve_tod(lower)
    if h_tod is not None and not re.search(r"[вс]\s+\d", lower):
        return _today_or_tomorrow(h_tod)

    # "в N часов вечера/утра/дня/ночи" — с уточнением части дня
    m_h_tod = re.search(r"в\s+(\d{1,2})\s+час(?:ов|а)?\s*(утра|дня|вечера|ночи)\b", lower)
    if m_h_tod:
        h_raw, tod = int(m_h_tod.group(1)), m_h_tod.group(2)
        h = h_raw % 12 if tod == "утра" else h_raw % 12 + 12
        if 0 <= h <= 23:
            return _today_or_tomorrow(h)

    # "в N часов/часа/час"
    m_h = re.search(r"в\s+(\d{1,2})\s+час(?:ов|а)?\b", lower)
    if m_h:
        h = int(m_h.group(1))
        if 0 <= h <= 23:
            return _today_or_tomorrow(h)

    # "в N утра/дня/вечера/ночи"
    m_tod = re.search(r"в\s+(\d{1,2})(?:[:.](\d{2}))?\s*(утра|дня|вечера|ночи)\b", lower)
    if m_tod:
        h_raw, mn_raw, tod = int(m_tod.group(1)), int(m_tod.group(2) or 0), m_tod.group(3)
        h = h_raw % 12 if tod in ("утра", "ночи") else h_raw % 12 + 12
        return _today_or_tomorrow(h, mn_raw)

    # "в N" или "в N:MM"/"в N.MM" — всегда трактуем как время, НЕ передаём в dateparser
    m = re.search(r"\bв\s+(\d{1,2})(?:[:.](\d{2}))?\b", lower)
    if m:
        h = int(m.group(1))
        mn = int(m.group(2)) if m.group(2) else 0
        if 0 <= h <= 23:
            return _today_or_tomorrow(h, mn)

    # Fallback: dateparser на весь текст
    parsed = dateparser.parse(
        text,
        languages=["ru"],
        settings={"PREFER_DATES_FROM": "future", "TIMEZONE": config.TIMEZONE, "RETURN_AS_TIMEZONE_AWARE": True}
    )
    if parsed and parsed.timestamp() > time.time() - 60:
        return parsed.timestamp()

    return None

# Паттерн для удаления временны́х выражений из текста напоминания
_TOD_PAT = r"утром|утра|с\s+утра|днём|днем|в\s+обед|обед[а]?|вечером|вечера|вечерком|ближе\s+к\s+вечеру|ночью|ночи|в\s+полночь|полночь|полуночи|в\s+полдень|полдень|полудня|на\s+завтрак|на\s+обед|на\s+ужин|перед\s+сном|завтрак[а]?|ужин[а]?"
_WEEKDAY_STRIP = (
    r"(?:в\s+)?следующ(?:ую|ий|ее|его|ей)\s+(?:" + _WEEKDAY_PAT + r")"
    r"|в\s+(?:" + _WEEKDAY_PAT + r")"
)

# Числа (цифровые или словесные) для паттернов "обратного порядка"
_WORD_NUMS = "|".join(re.escape(k) for k in WORD_NUMBERS.keys())
_NUM_PAT = rf"(?:\d+(?:\.\d+)?|{_WORD_NUMS})"

_MONTH_NAMES_RU = r"января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
_ORDINAL_DAY_NAMES = (
    r"двадцать\s+(?:первого|второго|третьего|четвёртого|четвертого|пятого|шестого|седьмого|восьмого|девятого)"
    r"|тридцать\s+первого"
    r"|первого|второго|третьего|четвёртого|четвертого|пятого|шестого|седьмого|восьмого|девятого|десятого"
    r"|одиннадцатого|двенадцатого|тринадцатого|четырнадцатого|пятнадцатого|шестнадцатого"
    r"|семнадцатого|восемнадцатого|девятнадцатого|двадцатого|тридцатого"
)

_DELTA_STRIP = (
    rf"через\s+[\wа-яё.,]+(?:\s+[\wа-яё]+)?\s+(?:{_ALL_UNITS})\b"  # через N единиц
    rf"|через\s+(?:{_ALL_UNITS})\s+{_NUM_PAT}\b"                   # через единиц N (только числа)
    rf"|(?:{_ALL_UNITS})\s+через\s+{_NUM_PAT}\b"                   # единиц через N (только числа)
    r"|через\s+час\b|через\s+минуту\b|через\s+неделю\b|через\s+(?:день|сутки|месяц|год)\b"
    rf"|\b\d{{1,2}}\s+(?:{_MONTH_NAMES_RU})\b"                      # 28 мая
    rf"|\b(?:{_ORDINAL_DAY_NAMES})\s+(?:{_MONTH_NAMES_RU})\b"      # первого мая
    r"|\b\d{1,2}-го\b"                                              # 15-го
    r"|\bзавтра\b|\bпослезавтра\b|\bсегодня\b"
    rf"|{_WEEKDAY_STRIP}"
    r"|\bв\s+\d{1,2}(?:[:.]\d{2})?\s*(?:утра|дня|вечера|ночи|час(?:ов|а)?(?:\s+(?:утра|дня|вечера|ночи))?)?"
    rf"|\b(?:{_TOD_PAT})\b"
    rf"|за\s+{_NUM_PAT}\s+(?:{_ALL_UNITS})\s+до(?:\s+(?!в\s+\d)[а-яёА-ЯЁ]+){{0,6}}"  # за N до [чего-то]
)

_WORD_HOUR_PAT = r"один|два|три|четыре|пять|шесть|семь|восемь|девять|десять|одиннадцать|двенадцать"

_NUMERIC_DATE_STRIP = r"(?<!\w)(?<!в )\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?(?!\d)"

_TIME_STRIP = (
    r"(?:(?:завтра|сегодня)\s+)?в\s+\d{1,2}(?:[:.]\d{2})?\s*(?:утра|дня|вечера|ночи|час(?:ов|а)?(?:\s+(?:утра|дня|вечера|ночи))?|ч\b)?"
    rf"|\bв\s+(?:{_WORD_HOUR_PAT})\s*(?:час[а-ов]*\s+)?(?:утра|дня|вечера|ночи)?\b"
    r"|\bв\s+час\s+(?:дня|ночи|вечера)?\b"
    r"|\bс\s+\d{1,2}(?::\d{2})?\s*час(?:ов|а)?\b"
    r"|\bс\s+\d{1,2}\s*(?:утра|вечера|ночи|дня)\b"
    rf"|\b(?:{_TOD_PAT})\b"
    r"|\bв\s+обед\b"
    r"|\bсегодня\b|\bзавтра\b|\bпослезавтра\b"
    rf"|{_WEEKDAY_STRIP}"
    r"|\b\d{1,2}(?:-?го|-?е|-?ое|-?ого)?\s+числ[а-яё]*\b"
    r"|\b\d{1,2}-го\b"
    r"|(?:двадцать\s+(?:первого|второго|третьего|четвёртого|четвертого|пятого|шестого|седьмого|восьмого|девятого)"
    r"|тридцать\s+первого"
    r"|первого|второго|третьего|четвёртого|четвертого|пятого|шестого|седьмого|восьмого|девятого|десятого"
    r"|одиннадцатого|двенадцатого|тринадцатого|четырнадцатого|пятнадцатого|шестнадцатого"
    r"|семнадцатого|восемнадцатого|девятнадцатого|двадцатого|тридцатого)"
    r"\s+числ[а-яё]*\b"
)

def _extract_message(text: str) -> str:
    """Убирает служебные слова и возвращает суть напоминания."""
    result = text
    # "ставь/хочу/поставь/добавь напоминание/напоминалку"
    result = re.sub(
        r"(можешь\s+)?(ставь|хочу|поставь|добавь|нужно|поставить|добавить|мне\s+нужно)\s+напомина\w+\s*",
        "", result, flags=re.IGNORECASE
    )
    # "будильник [на]"
    result = re.sub(r"\bбудильник(?:\s+на)?\b", "", result, flags=re.IGNORECASE)
    # "не забудь напомнить" / "хочу чтобы ты напомнил[а]"
    result = re.sub(
        r"не\s+забудь\s+напомнить\b|хочу\s+чтобы\s+ты\s+напомни\w+",
        "", result, flags=re.IGNORECASE
    )
    # Всё до и включая основной триггер
    # Убираем мусорные слова-паразиты
    result = re.sub(r"\b(пожалуйста|плз|плиз|плс|блин|бля|ну|вот|типа|короч|короче|кстати|просто|давай|ровно|примерно|около|где-то|че\s+там|чё\s+там|ой|начиная)\b", "", result, flags=re.IGNORECASE)

    trigger_pat = re.compile(
        r"^(.*?)\b(напомни|напоминай|напомнить|напомнил[аи]?|дай\s+знать|нужно\s+напомнить|скажи|смотри|слушай)\b[-\s]*(ка\b\s*)?\s*(мне\s*)?(пожалуйста\s*)?"
        r"(?:\s*(?:напомни|напоминай|напомнить)\s*(?:мне\s*)?)?",
        re.IGNORECASE
    )
    m = trigger_pat.match(result)
    if m:
        before = m.group(1).strip(" ,.")
        after = result[m.end():].strip(" ,.")
        # Убираем лишние пробелы
        after = re.sub(r"\s{2,}", " ", after).strip(" ,.")
        before = re.sub(r"\s{2,}", " ", before).strip(" ,.")
        result = after if after else before
    else:
        result = re.sub(r"\s{2,}", " ", result)
    result = re.sub(r'^что\s+', '', result, flags=re.IGNORECASE)
    result = re.sub(r'^[иа]\s+', '', result, flags=re.IGNORECASE)
    result = re.sub(r'\s*#\w+', '', result)
    return result.strip(" ,.!?…:")

# EN parsing

_RE_LATIN    = re.compile(r'[a-zA-Z]')
_RE_CYRILLIC = re.compile(r'[а-яёА-ЯЁ]')

def parse(text: str, user_tz: str | None = None, *, require_time: bool = False) -> dict:
    text_clean = text.strip()
    tz = _get_tz(user_tz)

    lower = _normalize(text_clean.lower())

    result = {
        "type": None,
        "message": None,
        "interval_seconds": None,
        "next_fire": None,
        "days_of_week": None,
        "at_time": None,
        "until": None,
        "wall_clock": False,
        "error": None,
    }

    def missing_time():
        return {**result, "missing_time": True, "error": "Укажите время напоминания"}

    bad_date = impossible_date(lower)
    if bad_date:
        result["error"] = bad_date
        return result

    until_ts = _parse_until(lower, tz)
    if until_ts is not None and until_ts < time.time():
        result["error"] = "Дата окончания уже прошла."
        return result

    days = _match_weekday_set(lower, WEEKDAY_SETS_RU)
    if days:
        clock = re.search(r"\bв\s+(\d{1,3})[:.](\d{2,3})\b", lower)
        if clock and (int(clock[1]) > 23 or int(clock[2]) > 59):
            result["error"] = "Проверь время. Укажи часы от 0 до 23 и минуты от 0 до 59."
            return result
        if require_time and not mentions_clock_time(lower, tz):
            return missing_time()
        hh, mm = _time_for_weekday_set(lower, tz)
        msg = re.sub(WEEKDAY_SETS_RU[days], "", _normalize(text_clean), flags=re.IGNORECASE)
        msg = re.sub(_UNTIL_RU, "", msg, flags=re.IGNORECASE)
        msg = re.sub(_TIME_STRIP, "", msg, flags=re.IGNORECASE)
        result["type"] = "recurring"
        result["days_of_week"] = days
        result["at_time"] = f"{hh:02d}:{mm:02d}"
        result["next_fire"] = _next_weekday_set(days, hh, mm, tz)
        result["until"] = until_ts
        result["wall_clock"] = True
        result["message"] = _extract_message(msg) or "напоминание"
        return result

    is_recurring = bool(re.search(
        r"напоминай|\bставь напоминание|добавь напоминание|хочу чтобы ты напоминал|"
        r"напоминалку каждый|напоминалку каждые|ежедневно|ежечасно|ежемесячно|ежегодно",
        lower
    )) or bool(re.search(r"каждый|каждые|каждую|каждое|раз\s+в\s+|\bпо\s+(?:" + _WEEKDAY_PLURAL_PAT + r")\b", lower))

    if is_recurring:
        m_bad_h = re.search(r"\bв\s+(\d{1,3})\s*(?:час|:)", lower)
        if m_bad_h and int(m_bad_h.group(1)) > 23:
            result["error"] = f"Некорректное время — часов от 0 до 23, у тебя {m_bad_h.group(1)}."
            return result
        m_bad_m = re.search(r":\s*(\d{2,3})\b", lower)
        if m_bad_m and int(m_bad_m.group(1)) > 59:
            result["error"] = f"Некорректное время — минут от 0 до 59, у тебя {m_bad_m.group(1)}."
            return result

        if require_time and re.search(
            r"\b(?:ежедневно|каждый\s+день|(?:каждый|каждую|каждое)\s+(?:"
            + _WEEKDAY_PAT + r")|по\s+(?:" + _WEEKDAY_PLURAL_PAT + r"))\b", lower
        ) and not mentions_clock_time(lower, tz):
            return missing_time()
        interval = _parse_interval(lower)
        if interval is None:
            result["error"] = "Укажи интервал: «каждый час», «каждые 30 минут», «каждые 2 дня»"
            return result
        if interval < 60:
            result["error"] = "Минимальный интервал — 1 минута."
            return result
        if interval > 366 * 86400:
            result["error"] = "Интервал слишком большой (максимум — 1 год)."
            return result

        text_norm_rec = _normalize(text_clean)
        msg = re.sub(
            r"каждый\s+час|каждую\s+минуту|каждую\s+секунду|каждый\s+день|каждые?\s+сутки|каждую\s+неделю|каждый\s+месяц|каждый\s+год|ежедневно|ежечасно|ежемесячно|ежегодно|"
            r"раз\s+в\s+(?:час|минуту|день|сутки|неделю|месяц|год)\b|"
            r"раз\s+в\s+[\wа-яё]+\s+(?:секунд[у-ы]?|сек|минут[у-ы]?|мин|час[а-ов]*|ч|дн[яейи]|день|дней|сутки?|недел[юьи]|недель|месяц(?:ев|а|е)?|год|года|лет)\b|"
            r"каждые?\s+[\wа-яё.,]+(?:\s+[\wа-яё]+)?\s+(?:секунд[у-ы]?|сек|минут[у-ы]?|мин|час[а-ов]*|ч|дн[яейи]|день|дней|недел[юьи]|недель)\b|"
            r"(?:каждый|каждую|каждое)\s+(?:" + _WEEKDAY_PAT + r")\b|"
            r"по\s+(?:" + _WEEKDAY_PLURAL_PAT + r")\b",
            "", text_norm_rec, flags=re.IGNORECASE
        )
        # first fire time if specified
        first_fire = _parse_once_absolute(text_clean, tz)

        msg = re.sub(_TIME_STRIP, "", msg, flags=re.IGNORECASE)
        msg = _extract_message(msg)
        _cm = re.search(r'\bо\s+том,?\s+что\b|\bпро\s+то,?\s+что\b', msg, re.IGNORECASE)
        if _cm:
            msg = msg[_cm.end():].strip()
        msg = re.sub(_UNTIL_RU, "", msg, flags=re.IGNORECASE).strip()
        result["type"] = "recurring"
        result["interval_seconds"] = interval
        result["next_fire"] = first_fire
        result["until"] = until_ts
        result["wall_clock"] = first_fire is not None and mentions_clock_time(text_clean, tz)
        result["message"] = msg or "напоминание"
        return result

    is_once = bool(re.search(
        r"напомни\b|хочу напомина\w+|поставь напомина\w+|поставить напомина\w+|"
        r"добавь напомина\w+|добавить напомина\w+|"
        r"не забудь напомнить|напомнить\b|напомнил[аи]?\b|нужно напомнить|"
        r"нужно напомина\w+|мне нужно напомина\w+|"
        r"хочу чтобы ты напомнил|можешь напомнить|можешь поставить напомина\w+|"
        r"дай знать|скажи\b|смотри\b|слушай\b",
        lower
    ))

    if is_once:
        if re.search(r"\b(?:прямо\s+)?сейчас\b", lower):
            result["error"] = "Слишком близкое время — укажи минимум через 1 минуту."
            return result

        # Detect obviously invalid time values
        m_bad_h = re.search(r"\bв\s+(\d{1,3})\s*(?:час|:)", lower)
        if m_bad_h and int(m_bad_h.group(1)) > 23:
            result["error"] = f"Некорректное время — часов от 0 до 23, у тебя {m_bad_h.group(1)}."
            return result
        m_bad_m = re.search(r":\s*(\d{2,3})\b", lower)
        if m_bad_m and int(m_bad_m.group(1)) > 59:
            result["error"] = f"Некорректное время — минут от 0 до 59, у тебя {m_bad_m.group(1)}."
            return result

        # normalize
        text_norm = _normalize(text_clean)

        _content_marker = re.search(r'\bо\s+том,?\s+что\b|\bпро\s+то,?\s+что\b', lower)
        # "что" as separator only if time follows
        _chto_marker = re.search(
            r'\bчто\s+(?:завтра|послезавтра|сегодня|через\s+\d|через\s+[а-яё]'
            r'|в\s+\d|в\s+(?:' + _WEEKDAY_PAT + r')|утром|вечером|днём|ночью)',
            lower
        ) if not _content_marker else None

        if _content_marker:
            lower_for_time = lower[:_content_marker.start()]
            text_for_abs   = text_clean[:_content_marker.start()]
        elif _chto_marker:
            lower_for_time = lower[:_chto_marker.start()]
            text_for_abs   = text_clean[:_chto_marker.start()]
        else:
            lower_for_time = lower
            text_for_abs   = text_clean

        has_clock = mentions_clock_time(lower_for_time, tz)
        if require_time and not has_clock:
            # «Завтра» само по себе не означает «через 24 часа».
            next_fire = _parse_duration(lower_for_time, tz)
            if next_fire is None:
                return missing_time()
        else:
            next_fire = _parse_once_delta(lower_for_time, tz)

        _named_day = bool(
            re.search(r'\bзавтра\b|\bпослезавтра\b|\bсегодня\b|\bследующ|\bчисл', lower_for_time) or
            re.search(r'\bв\s+(?:' + _WEEKDAY_PAT + r')\b', lower_for_time)
        )

        _chto_cut = (_chto_marker.start() + 4) if _chto_marker else None  # 4 = len("что ")

        if next_fire is None:
            next_fire = _parse_once_absolute(text_for_abs, tz)
            if _chto_marker and next_fire is not None:
                msg = text_clean[_chto_cut:].strip()
            else:
                msg = re.sub(_TIME_STRIP, "", text_norm, flags=re.IGNORECASE)
            msg = re.sub(_NUMERIC_DATE_STRIP, "", msg)
        elif _chto_marker:
            msg = text_clean[_chto_cut:].strip()
        elif _named_day:
            if _content_marker:
                content_m_norm = re.search(r'\bо\s+том,?\s+что\b|\bпро\s+то,?\s+что\b', text_norm, re.IGNORECASE)
                if content_m_norm:
                    prefix = re.sub(_TIME_STRIP, "", text_norm[:content_m_norm.start()], flags=re.IGNORECASE)
                    msg = prefix + text_norm[content_m_norm.start():]
                else:
                    msg = re.sub(_TIME_STRIP, "", text_norm, flags=re.IGNORECASE)
            else:
                msg = re.sub(_TIME_STRIP, "", text_norm, flags=re.IGNORECASE)
        else:
            msg = re.sub(_DELTA_STRIP, "", text_norm, flags=re.IGNORECASE)

        if next_fire is None:
            result["error"] = "Укажи время: «через 30 минут», «в 15:00», «завтра утром»"
            return result
        if next_fire < time.time() + 30:
            result["error"] = "Слишком близкое время — укажи минимум через 1 минуту."
            return result
        if next_fire > time.time() + 366 * 86400:
            result["error"] = "Слишком далёкая дата (максимум — 1 год)."
            return result

        msg = _extract_message(re.sub(_NUMERIC_DATE_STRIP, "", msg))
        result["type"] = "once"
        result["next_fire"] = next_fire
        result["wall_clock"] = has_clock
        result["message"] = msg or "напоминание"
        return result

    result["error"] = (
        "Не понял команду. Попробуй так:\n"
        "• напомни через час позвонить\n"
        "• напоминай каждые 2 часа пить воду"
    )
    return result
