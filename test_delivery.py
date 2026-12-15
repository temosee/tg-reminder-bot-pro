"""Проверки доставки без реального подключения к Telegram и БД."""
import os
import time
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("BOT_TOKEN", "dummy")
os.environ.setdefault("DATABASE_URL", "postgresql://dummy")

from telegram.error import NetworkError, RetryAfter
import scheduler as jobs


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = AsyncMock()
        self.addCleanup(jobs.PENDING_SNOOZE.pop, 123, None)
        self.remove = self.enterContext(patch.object(jobs, "_delete_sent", new_callable=AsyncMock))
        self.schedule = self.enterContext(patch.object(jobs, "add_once_job"))
        self.enterContext(patch.object(jobs.scheduler, "get_job", return_value=None))
        self.row = self.enterContext(patch.object(jobs.db, "get_reminder",
                                                  return_value={"next_fire": time.time() - 5}))

    async def send(self, retry=0):
        await jobs._send_once(self.bot, 45, "проверка", 123, 45, retry)

    async def test_network_error(self):
        self.bot.send_message.side_effect = NetworkError("offline")
        await self.send()
        self.remove.assert_not_awaited()
        self.assertNotIn(123, jobs.PENDING_SNOOZE)
        self.assertEqual(self.schedule.call_args.args[1:4], (123, 45, "проверка"))
        self.assertEqual(self.schedule.call_args.args[-2:], (45, 1))

    async def test_rate_limit(self):
        self.bot.send_message.side_effect = RetryAfter(25)
        start = time.time()
        await self.send()
        self.assertGreaterEqual(self.schedule.call_args.args[4], start + 25)
        self.remove.assert_not_awaited()

    async def test_retry_after_cancellation(self):
        self.row.return_value = None
        await self.send(1)
        self.bot.send_message.assert_not_awaited()
        self.remove.assert_not_awaited()

    async def test_retry_after_move(self):
        self.row.return_value = {"next_fire": time.time() + 3600}
        await self.send(1)
        self.bot.send_message.assert_not_awaited()
        self.remove.assert_not_awaited()

    async def test_delivered_once(self):
        await self.send(1)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.await_args.kwargs["chat_id"], 45)
        self.remove.assert_awaited_once_with(123)
        self.schedule.assert_not_called()


if __name__ == "__main__":
    unittest.main()
