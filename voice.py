"""Голосовые команды. Аудио обрабатывается в памяти и не пишется в журнал."""
import re

from groq import AsyncGroq

import config
from parser import WORD_NUMBERS, _parse_number

_PROMPT = (
    "Русская речь. Напоминания и заметки. Напомни мне, напоминай по будням, "
    "через полтора часа, в полвосьмого вечера, в 08:30, послезавтра, запомни."
)


async def transcribe(audio: bytes) -> str:
    async with AsyncGroq(api_key=config.GROQ_API_KEY, timeout=20, max_retries=1) as client:
        result = await client.audio.transcriptions.create(
            file=("voice.ogg", audio, "audio/ogg"),
            model="whisper-large-v3", language="ru", prompt=_PROMPT,
            temperature=0, response_format="verbose_json",
        )
    # В паузах Whisper иногда повторяет подсказку или придумывает целую фразу.
    segments = getattr(result, "segments", None) or []
    if segments and all(s.get("no_speech_prob", 0) > 0.6 and
                        s.get("avg_logprob", 0) < -1.0 for s in segments):
        return ""
    text = (result.text or "").strip()
    if text == _PROMPT or not re.search(r"\w", text):
        return ""
    return text


_ONES = r"один|одна|одну|два|две|три|четыре|пять|шесть|семь|восемь|девять"
_TEENS = "|".join(k for k, v in WORD_NUMBERS.items() if 10 <= v <= 19)
_TENS = r"двадцать|тридцать|сорок|пятьдесят"
_NUMBER = rf"(?:(?:{_TENS})(?: (?:{_ONES}))?|{_TEENS}|{_ONES}|\d{{1,2}})"
_HOUR = rf"(?:двадцать(?: (?:один|два|три))?|{_TEENS}|{_ONES}|час|\d{{1,2}})"
_PERIOD = r"утра|утром|вечера|вечером|дня|днём|днем|ночи|ночью"
_PRE_PERIOD = r"(?:(?P<before>утром|вечером|днём|днем|ночью)[, ]+)?"
_ORDINALS = (
    "первого", "второго", "третьего", "четвёртого", "пятого", "шестого",
    "седьмого", "восьмого", "девятого", "десятого", "одиннадцатого", "двенадцатого",
)
_HALF = re.compile(
    rf"\b{_PRE_PERIOD}(?:в |на )?(?:пол-? ?|половин[аеу] )({'|'.join(_ORDINALS)}|четвертого)"
    rf"(?: ({_PERIOD}))?\b", re.I,
)
_CLOCK = re.compile(
    rf"\b{_PRE_PERIOD}(?:в|на) (?P<h>{_HOUR})\b(?: час(?:а|ов)?\b)?"
    rf"(?:(?:[:.] ?| )(?P<m>н[оу]ль (?:н[оу]ль|{_ONES})|{_NUMBER})\b(?: минут[ыу]?)?)?"
    rf"(?: (?P<period>{_PERIOD}))?", re.I,
)
_DURATION = re.compile(
    rf"\bчерез (?:(?P<h>{_HOUR}) )?час(?:а|ов)?(?: и)? "
    rf"(?P<m>{_NUMBER}) минут[уы]?\b", re.I,
)
_TO_HOUR = re.compile(
    rf"\b{_PRE_PERIOD}(?:в )?без (пяти|десяти|пятнадцати|двадцати|четверти|\d{{1,2}})"
    rf"(?: минут)? ({_HOUR})\b(?: ({_PERIOD}))?", re.I,
)


def _number(word):
    word = word.lower().replace("одна", "одну")
    if word.startswith(("ноль ", "нуль ")):
        word = word.split()[1]
        if word in ("ноль", "нуль"):
            return 0
    return 1 if word == "час" else int(_parse_number(word))


def _time(hour, minute, period):
    if hour <= 12 and period:
        hour %= 12
        if period.lower().startswith(("веч", "дн")):
            hour += 12
    return f"в {hour:02d}:{minute:02d}"


def _clock(match):
    h, m, period = match.group("h", "m", "period")
    # «на два дня», «на три билета» не являются временем на часах.
    if match[0].lower().startswith("на ") and not (m or period or "час" in match[0].lower()):
        return match[0]
    if period and period.lower() == "дня" and match[0].lower().startswith("на "):
        return match[0]
    if h.lower() == "час" and not (period or m or match["before"]):
        return match[0]
    return _time(_number(h), _number(m) if m else 0, period or match["before"])


def _half(match):
    # Полвосьмого — половина восьмого часа.
    ordinal = match[2].lower().replace("четвертого", "четвёртого")
    hour = _ORDINALS.index(ordinal) or 12
    return _time(hour, 30, match[3] or match["before"])


def _to_hour(match):
    minutes = {"пяти": 5, "десяти": 10, "четверти": 15, "пятнадцати": 15, "двадцати": 20}
    delta = int(match[2]) if match[2].isdigit() else minutes[match[2].lower()]
    hour = _number(match[3])
    if not 0 < delta < 60 or not 1 <= hour <= 24:
        return match[0]
    return _time(hour - 1 or 12, 60 - delta, match[4] or match["before"])


def _duration(match):
    hours = _number(match["h"] or "час")
    return f"через {hours * 60 + _number(match['m'])} минут"


def prepare_command(transcript: str) -> str:
    text = " ".join(transcript.split()).strip(" .!?…")
    text = re.sub(r"^(?:ну|слушай|так|привет|давай)[,!. ]+(?=напом|поставь|запомни)", "", text, flags=re.I)
    text = re.sub(r"^запомни[, :] +(?:что )?", "Запомни: ", text, flags=re.I)
    if re.match(r"^(?:запомни|забудь|удали|отмени|покажи|убери|сотри)\b", text, re.I):
        return text
    text = re.sub(r"^(?:можешь |пожалуйста,? )?(?:поставь|добавь|создай|установи) "
                  r"(?:мне )?напомина(?:ние|лку)\b", "Напомни", text, flags=re.I)
    text = re.sub(r"\bнапомни(?:ть)?[, ]+(?:мне[, ]+)?(?:пожалуйста[, ]+)?(?:что )?",
                  "Напомни ", text, flags=re.I)
    text = re.sub(r"\bчерез час с половиной\b", "через 90 минут", text, flags=re.I)
    text = re.sub(r"\b(завтра|послезавтра|сегодня|напомни)[, ]+(?=\d{1,2}:\d{2}\b)",
                  r"\1 в ", text, flags=re.I)
    text = _DURATION.sub(_duration, text)
    text = _TO_HOUR.sub(_to_hour, text)
    text = _HALF.sub(_half, text)
    text = _CLOCK.sub(_clock, text)
    # Диктовка без слова «напомни», например «завтра в девять забрать заказ».
    if (re.match(r"^(?:завтра|сегодня|послезавтра|через|в(?= \d)|утром|вечером)\b", text, re.I)
            and not re.search(r"\b(?:напомни|напоминай|напомнить|дай знать)\b", text, re.I)):
        text = "Напомни " + text
    return text
