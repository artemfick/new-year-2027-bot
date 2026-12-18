import datetime as dt
import os
import unittest
from unittest.mock import patch

import bot


def msk(value):
    return dt.datetime.fromisoformat(value).replace(tzinfo=bot.MSK)


class AlarmTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.enterContext(patch.dict(os.environ, {
            "CHAT_IDS": "group, group", "TO_CHATS": "test", "STICKER_SET": "pack",
            "MANUAL": "1",
        }, clear=True))
        self.enterContext(patch("bot.utc_now", side_effect=lambda: self.now))
        self.sleep = self.enterContext(patch("bot.time.sleep", side_effect=self.advance))
        self.api = self.enterContext(patch("bot.call", side_effect=self.telegram))

    def advance(self, seconds):
        self.now += dt.timedelta(seconds=seconds)

    def telegram(self, method, **params):
        if method == "getStickerSet":
            return {"stickers": [{"file_id": str(i)} for i in range(102)]}
        self.sent.append((self.now, method, params))

    def wake(self, when):
        self.now = msk(when).astimezone(dt.timezone.utc)
        bot.run("alarm")

    def test_december_countdown(self):
        self.wake("2026-12-18 23:30:08")
        self.assertEqual(self.sent, [
            (msk("2026-12-19 00:00"), "sendSticker", {"chat_id": "group", "sticker": "87"}),
        ])

    def test_new_year_and_queued_repeats(self):
        for when in ("2026-12-30 23:13", "2026-12-31 19:30",
                     "2026-12-31 22:30", "2026-12-31 23:30"):
            self.wake(when)
            # Второй запуск получает очередь сразу после первого.
            bot.run("alarm")
        tolyatti = dt.datetime.fromisoformat("2026-12-31T20:00:00+00:00")
        moscow = dt.datetime.fromisoformat("2026-12-31T21:00:00+00:00")
        self.assertEqual(self.sent, [
            (msk("2026-12-31 00:00"), "sendSticker", {"chat_id": "group", "sticker": "99"}),
            (msk("2026-12-31 20:00"), "sendSticker", {"chat_id": "group", "sticker": "100"}),
            (tolyatti, "sendMessage", {"chat_id": "group", "text": bot.TEXT_TOLYATTI}),
            (tolyatti, "sendSticker", {"chat_id": "group", "sticker": "101"}),
            (moscow, "sendMessage", {"chat_id": "group", "text": bot.TEXT_MOSCOW}),
            (moscow, "sendSticker", {"chat_id": "group", "sticker": "101"}),
        ])

    def test_late_and_unrelated_alarms_do_nothing(self):
        for when in ("2026-12-17 04:27", "2026-12-18 02:41", "2026-12-18 05:00",
                     "2026-12-18 19:30", "2026-12-18 22:30", "2026-12-31 20:01",
                     "2026-12-31 23:01", "2027-01-01 00:01", "2027-01-01 23:30"):
            self.wake(when)
        self.api.assert_not_called()
        self.sleep.assert_not_called()

    def test_oversleep_does_not_send_hours_late(self):
        self.sleep.side_effect = lambda _: self.advance(3 * 3600)
        with self.assertRaises(SystemExit):
            self.wake("2026-12-31 22:30")
        self.assertEqual(self.sent, [])

    def test_manual_send_is_still_immediate_and_targeted(self):
        self.now = msk("2026-12-18 14:00")
        bot.run("moscow")
        self.sleep.assert_not_called()
        self.assertEqual(self.sent[0], (
            self.now, "sendMessage", {"chat_id": "test", "text": bot.TEXT_MOSCOW},
        ))
