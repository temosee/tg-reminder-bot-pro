"""Проверки без реальных ключей, записей голоса и доступа к Telegram."""
import asyncio
import os
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import httpx

os.environ.setdefault("BOT_TOKEN", "dummy")
os.environ.setdefault("DATABASE_URL", "postgresql://dummy")

import bot
import parser
import voice

TZ = "Asia/Vladivostok"


class RussianSpeech(unittest.TestCase):
    def parse(self, transcript):
        result = parser.parse(voice.prepare_command(transcript), TZ)
        self.assertIsNone(result["error"], transcript)
        return result

    def test_tomorrow(self):
        for when, clock in [
            ("в полвосьмого вечера", "19:30"),
            ("в пол восьмого утра", "07:30"),
            ("в восемь тридцать утра", "08:30"),
            ("вечером в семь", "19:00"),
            ("вечером в половине девятого", "20:30"),
            ("без четверти восемь вечера", "19:45"),
            ("в половине первого ночи", "00:30"),
            ("в 7:30 вечера", "19:30"),
            ("в 8.05", "08:05"),
            ("в пятнадцать сорок пять", "15:45"),
            ("в двадцать один ноль ноль", "21:00"),
            ("в девять ноль пять", "09:05"),
            ("18:15", "18:15"),
            ("вечером, часов в 7,", "19:00"),
            ("в 7, нет, в 8 вечера", "20:00"),
            ("без 15 и 08 вечера", "19:45"),
            ("без 15.08 вечера", "19:45"),
        ]:
            with self.subTest(when=when):
                tomorrow = (datetime.now(ZoneInfo(TZ)) + timedelta(days=1)).date()
                r = self.parse(f"Напомни мне, пожалуйста, завтра {when} купить два билета.")
                fire = datetime.fromtimestamp(r["next_fire"], ZoneInfo(TZ))
                self.assertEqual(fire.date(), tomorrow)
                self.assertEqual(fire.strftime("%H:%M"), clock)
                self.assertEqual(r["message"], "купить два билета")
                self.assertTrue(r["wall_clock"])

    def test_relative(self):
        for when, delay in [
            ("час двадцать минут", 80), ("два часа и пятнадцать минут", 135),
            ("полтора часа", 90), ("одиннадцать минут", 11), ("час с половиной", 90),
            ("двадцать пять минут", 25), ("полчаса", 30),
            ("час с четвертью", 75), ("два с половиной часа", 150),
            ("2,5 часа", 150), ("1.5 часа", 90),
        ]:
            with self.subTest(when=when):
                r = self.parse(f"Через {when} выключить плиту.")
                self.assertAlmostEqual(r["next_fire"] - time.time(), delay * 60, delta=3)
                self.assertEqual(r["message"], "выключить плиту")
                self.assertFalse(r["wall_clock"])

    def test_weekdays(self):
        r = self.parse("Напоминай по будням в половине девятого утра проверить почту.")
        self.assertEqual((r["days_of_week"], r["at_time"], r["message"]),
                         ("mon-fri", "08:30", "проверить почту"))

    def test_weekday_dictation(self):
        r = self.parse("В пятницу в 06 вечера отправить курсовую.")
        dt = datetime.fromtimestamp(r["next_fire"], ZoneInfo(TZ))
        self.assertEqual((dt.weekday(), dt.hour, r["message"]), (4, 18, "отправить курсовую"))

    def test_pause(self):
        r = self.parse("Поставь мне, пожалуйста, напоминание на завтра, на полдевятого утра, взять документы.")
        dt = datetime.fromtimestamp(r["next_fire"], ZoneInfo(TZ))
        self.assertEqual((dt.hour, dt.minute, r["message"]), (8, 30, "взять документы"))

    def test_note(self):
        self.assertEqual(voice.prepare_command("Запомни, что встреча в восемь утра."),
                         "Запомни: встреча в восемь утра")

    def test_invalid_time(self):
        for time_text in ("Завтра в 18:75", "По будням в 08:99", "По выходным в 27:15"):
            r = parser.parse(voice.prepare_command(f"{time_text} забрать заказ"), TZ)
            self.assertTrue(r["error"])

    def test_city_without_network(self):
        with patch.object(bot.city_tz._geolocator, "geocode") as request:
            for city in ("Владивосток", "Владик.", "ВДК"):
                self.assertEqual(bot.city_tz.city_to_timezone(city), (TZ, "Владивосток"))
            request.assert_not_called()


class VoiceFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.update = SimpleNamespace(
            effective_user=SimpleNamespace(id=1), effective_chat=SimpleNamespace(id=3),
            message=SimpleNamespace(voice=SimpleNamespace(file_id="voice", duration=6),
                                    reply_text=AsyncMock()))
        self.ctx = SimpleNamespace(bot=AsyncMock(), user_data={}, bot_data={})
        self.ctx.bot.get_file.return_value.download_as_bytearray.return_value = bytearray(b"test")
        self.start(patch.object(bot.config, "GROQ_API_KEY", "dummy"))
        self.start(patch.object(bot.db, "get_user", return_value={"timezone": TZ, "is_banned": False}))
        self.start(patch.object(bot.middleware, "check_message", return_value=(True, None)))
        self.add = self.start(patch.object(bot.db, "add_reminder", return_value=42))
        self.job = self.start(patch.object(bot.sched, "add_once_job"))
        sdk = self.start(patch.object(voice, "AsyncGroq"))
        self.api = AsyncMock()
        sdk.return_value.audio.transcriptions.create = self.api
        self.recognizer = voice.Recognizer()
        self.ctx.bot_data["voice_recognizer"] = self.recognizer
        sdk.assert_called_once_with(api_key="dummy", timeout=15, max_retries=0)

    def start(self, p):
        self.addCleanup(p.stop)
        return p.start()

    async def test_full_command(self):
        self.api.return_value = SimpleNamespace(
            text="Поставь напоминание на завтра на полвосьмого вечера отправить список.")
        await bot.handle_voice(self.update, self.ctx)
        request = self.api.await_args.kwargs
        self.assertEqual(request["language"], "ru")
        self.assertEqual(request["model"], "whisper-large-v3")
        self.assertEqual(request["file"][1], b"test")
        self.assertTrue(request["prompt"])
        self.assertEqual(self.add.call_args.args[2], "отправить список")
        self.job.assert_called_once()
        reply = self.update.message.reply_text.await_args.args[0]
        self.assertIn("19:30", reply)
        self.assertIn("отправить список", reply)

    async def test_partial_text_and_evening(self):
        self.update.message.text = "Напомни завтра в 7:30 вечера позвонить\nНапомни забрать заказ"
        await bot.handle_message(self.update, self.ctx)
        self.add.assert_called_once()
        self.assertEqual(self.add.call_args.args[2], "позвонить")
        reply = self.update.message.reply_text.await_args.args[0]
        for expected in ("19:30", "Не создал", "забрать заказ", "Укажите время напоминания"):
            self.assertIn(expected, reply)

    async def test_limit_during_batch(self):
        self.update.message.text = "Напомни через час позвонить\nНапомни через два часа забрать заказ"
        self.add.side_effect = [42, bot.db.ReminderLimit("active")]
        await bot.handle_message(self.update, self.ctx)
        self.job.assert_called_once()
        reply = self.update.message.reply_text.await_args.args[0]
        self.assertIn("позвонить", reply)
        self.assertIn("Не создал", reply)
        self.assertIn("забрать заказ", reply)

    async def test_text_during_voice(self):
        started, resume = asyncio.Event(), asyncio.Event()
        async def transcribe(**kwargs):
            started.set()
            await resume.wait()
            return SimpleNamespace(text="Напомни через час купить молоко.")
        self.api.side_effect = transcribe
        task = asyncio.create_task(bot.handle_voice(self.update, self.ctx))
        await asyncio.wait_for(started.wait(), 2)
        self.update.message.text = "Напомни через пять минут проверить почту"
        await asyncio.wait_for(bot.handle_message(self.update, self.ctx), 2)
        self.assertEqual(self.add.call_args.args[2], "проверить почту")
        resume.set()
        await task
        self.assertEqual(self.add.call_args.args[2], "купить молоко")

    async def test_silence(self):
        self.api.return_value = SimpleNamespace(
            text="Напомни через час проверить почту",
            segments=[{"no_speech_prob": 0.9, "avg_logprob": -1.5}])
        await bot.handle_voice(self.update, self.ctx)
        self.add.assert_not_called()
        self.assertIn("Не расслышал", self.update.message.reply_text.await_args.args[0])

    async def test_silence_caption(self):
        self.api.return_value = SimpleNamespace(text="Продолжение следует...")
        await bot.handle_voice(self.update, self.ctx)
        self.add.assert_not_called()
        self.assertIn("Не расслышал", self.update.message.reply_text.await_args.args[0])
        real = SimpleNamespace(text="Запомни, что продолжение следует.")
        self.assertEqual(voice._speech_text(real), real.text)

    async def test_download_error(self):
        self.ctx.bot.get_file.side_effect = TimeoutError()
        await bot.handle_voice(self.update, self.ctx)
        self.api.assert_not_awaited()
        self.add.assert_not_called()
        self.update.message.reply_text.assert_awaited_once()

    async def test_no_key(self):
        self.ctx.bot_data.clear()
        await bot.handle_voice(self.update, self.ctx)
        self.ctx.bot.get_file.assert_not_awaited()
        self.update.message.reply_text.assert_awaited_once()

    async def test_provider_limit(self):
        response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"),
                                  headers={"retry-after": "45"})
        self.api.side_effect = voice.RateLimitError("quota", response=response, body=None)
        for _ in range(2):
            await bot.handle_voice(self.update, self.ctx)
        self.api.assert_awaited_once()
        self.add.assert_not_called()
        self.assertIn("лимит", self.update.message.reply_text.await_args.args[0])

    async def test_local_limits(self):
        for count, duration, spacing, reset in [
            (10, 5, 1, 60), (100, 5, 65, 86400),
            (15, 119, 70, 3600), (60, 119, 500, 86400),
        ]:
            with self.subTest(count=count):
                with patch.object(voice, "time") as clock:
                    self.recognizer._calls.clear()
                    for i in range(count):
                        clock.monotonic.return_value = i * spacing
                        self.recognizer._reserve(duration)
                    clock.monotonic.return_value = count * spacing
                    with self.assertRaises(voice.VoiceLimit):
                        self.recognizer._reserve(duration)
                    clock.monotonic.return_value = reset
                    self.recognizer._reserve(duration)

    async def test_too_long(self):
        self.update.message.voice.duration = 121
        await bot.handle_voice(self.update, self.ctx)
        self.ctx.bot.get_file.assert_not_awaited()

    async def test_missing_voice_time(self):
        for text in ("Напомни забрать заказ.",
                     "Напомни завтра написать в договорной отдел, в, в часо, наверное.",
                     "Завтра вынести мусор."):
            with self.subTest(text=text):
                self.update.message.reply_text.reset_mock()
                self.api.return_value = SimpleNamespace(text=text)
                await bot.handle_voice(self.update, self.ctx)
                self.update.message.reply_text.assert_awaited_once_with("Укажите время напоминания")
        self.add.assert_not_called()
        self.job.assert_not_called()

    async def test_missing_text_time(self):
        for text in ("Напомни мне завтра вынести мусор", "Напомни забрать заказ",
                     "Напомни в пятницу позвонить", "Напомни 15.09 сдать отчёт",
                     "Напоминай по будням делать зарядку", "Напоминай каждый день гулять",
                     "Напомни завтра о том, что в 10:00 встреча"):
            with self.subTest(text=text):
                self.update.message.reply_text.reset_mock()
                self.update.message.text = text
                await bot.handle_message(self.update, self.ctx)
                self.update.message.reply_text.assert_awaited_once_with("Укажите время напоминания")
        self.add.assert_not_called()
        self.job.assert_not_called()

    async def test_explicit_time_or_duration(self):
        for text in ("Напомни завтра утром вынести мусор", "Напомни завтра 15:00 позвонить",
                     "Напомни через полчаса забрать заказ", "Напомни через день проверить почту"):
            with self.subTest(text=text):
                self.add.reset_mock()
                self.job.reset_mock()
                self.update.message.text = text
                await bot.handle_message(self.update, self.ctx)
                self.add.assert_called_once()
                self.job.assert_called_once()
        for text in ("Напоминай каждые 2 часа пить воду", "Напоминай по будням утром гулять"):
            parsed = parser.parse(text, TZ, require_time=True)
            self.assertIsNone(parsed["error"])

    async def test_invalid_time_is_not_missing(self):
        self.api.return_value = SimpleNamespace(text="Напомни завтра в 25:00 позвонить.")
        await bot.handle_voice(self.update, self.ctx)
        self.add.assert_not_called()
        self.assertIn("23", self.update.message.reply_text.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
