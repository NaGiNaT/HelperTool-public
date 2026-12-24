import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from domain import worker_client


class _Response:
    def __init__(self, status_code, text="", payload=None):
        self.status_code = status_code
        self.text = text
        self._payload = payload if payload is not None else {}
        self.headers = {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


class WorkerClientTests(unittest.TestCase):
    def test_log_post_uses_secret_and_does_not_send_bot_tokens(self):
        response = _Response(200, '{"ok": true}', {"ok": True})
        with patch("domain.worker_client.requests.post", return_value=response) as post:
            worker_client.send_tg_log("Блюститель: <code>Nick</code>")

        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args[0], worker_client.WORKER_URL)
        self.assertEqual(kwargs["json"]["action"], "tg_log")
        self.assertEqual(kwargs["json"]["text"], "Блюститель: <code>Nick</code>")
        self.assertEqual(
            kwargs["headers"]["Authorization"],
            f"Bearer {worker_client.APP_SECRET}",
        )
        body = str(kwargs["json"])
        self.assertNotIn("VK_TOKEN", body)
        self.assertNotIn("TELEGRAM_REDIR", body)

    def test_vk_text_post_has_peer_and_no_photo(self):
        response = _Response(200, '{"ok": true}', {"ok": True})
        with patch("domain.worker_client.requests.post", return_value=response) as post:
            worker_client.send_vk_message("42", "мут")

        _, kwargs = post.call_args
        self.assertEqual(kwargs["json"]["action"], "vk_message")
        self.assertEqual(kwargs["json"]["peer_id"], "42")
        self.assertEqual(kwargs["json"]["text"], "мут")
        self.assertNotIn("files", kwargs)

    def test_vk_photo_goes_to_vk_not_through_the_worker_file(self):
        worker_upload = _Response(200, payload={"ok": True, "upload_url": "https://pu.vk.com/upload"})
        vk_upload = _Response(200, payload={"server": 1, "photo": "pic", "hash": "abc"})
        worker_send = _Response(200, payload={"ok": True})
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            handle.write(b"png")
            path = handle.name
        try:
            with patch(
                "domain.worker_client.requests.post",
                side_effect=[worker_upload, vk_upload, worker_send],
            ) as post:
                worker_client.send_vk_message("7", "скрин", path)
            self.assertEqual(post.call_args_list[0].kwargs["json"]["action"], "vk_upload_server")
            vk_call = post.call_args_list[1]
            self.assertEqual(vk_call.args[0], "https://pu.vk.com/upload")
            self.assertIn("photo", vk_call.kwargs["files"])
            sent = post.call_args_list[2].kwargs["json"]
            self.assertEqual(sent["action"], "vk_message")
            self.assertEqual(sent["uploaded_photo"], "pic")
            self.assertNotIn("files", post.call_args_list[0].kwargs)
            self.assertNotIn("files", post.call_args_list[2].kwargs)
        finally:
            os.remove(path)

    def test_worker_error_is_raised(self):
        response = _Response(401, "unauthorized")
        with patch("domain.worker_client.requests.post", return_value=response):
            with self.assertRaises(RuntimeError) as caught:
                worker_client.send_tg_log("текст")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn("unauthorized", str(caught.exception))


class NotifierTests(unittest.TestCase):
    def _payload(self, event_type, photoid="1"):
        from domain.events import PunishmentType
        from domain.notifier import SendPayload

        return SendPayload(
            event_type=event_type,
            user_id="100",
            moderator_html="<code>Mod</code>",
            target_html="<code>Bad</code>",
            reason="причина",
            dating="01.01.2026",
            timing="12:00:00",
            photoid=photoid,
        )

    def test_telegram_kick_sends_text_and_log_without_photo(self):
        from domain.events import PunishmentType
        from domain.notifier import TelegramNotifier

        bot = MagicMock()
        with patch("domain.notifier.g") as globals_mod, \
                patch("domain.notifier.telebot.TeleBot", return_value=bot), \
                patch("domain.notifier.send_tg_log") as log:
            globals_mod.bot_id = "1:token"
            ok, message = TelegramNotifier().send_punishment(self._payload(PunishmentType.KICK))

        self.assertTrue(ok)
        self.assertIn("Кик", message)
        bot.send_message.assert_called_once()
        bot.send_photo.assert_not_called()
        log.assert_called_once()
        self.assertEqual(bot.send_message.call_args[0][0], 100)

    def test_telegram_mute_sends_log_and_photo(self):
        from domain.events import PunishmentType
        from domain.notifier import TelegramNotifier

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            handle.write(b"png")
            path = handle.name
        bot = MagicMock()
        try:
            with patch("domain.notifier.screenshot_path", return_value=path), \
                    patch("domain.notifier.g") as globals_mod, \
                    patch("domain.notifier.telebot.TeleBot", return_value=bot), \
                    patch("domain.notifier.send_tg_log") as log:
                globals_mod.bot_id = "1:token"
                ok, _message = TelegramNotifier().send_punishment(self._payload(PunishmentType.MUTE))
            self.assertTrue(ok)
            log.assert_called_once()
            bot.send_photo.assert_called_once()
            self.assertFalse(os.path.exists(path))
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_vk_kick_does_not_attach_photo(self):
        from domain.events import PunishmentType
        from domain.notifier import VkNotifier

        with patch("domain.notifier.send_vk_message") as send:
            ok, message = VkNotifier().send_punishment(self._payload(PunishmentType.KICK), vk_user_id="55")
        self.assertTrue(ok)
        self.assertIn("Кик", message)
        peer_id, _text, photo = send.call_args[0]
        self.assertEqual(peer_id, "55")
        self.assertIsNone(photo)

    def test_vk_screenshot_failure_keeps_file_for_retry(self):
        from domain.notifier import VkNotifier

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            path = handle.name
        try:
            with patch("domain.notifier.send_vk_message", side_effect=RuntimeError("нет сети")):
                with self.assertRaises(RuntimeError):
                    VkNotifier().send_screenshot(path, vk_user_id="9")
            self.assertTrue(os.path.exists(path))
        finally:
            if os.path.exists(path):
                os.remove(path)


class QueueTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from core import database

        self._db_dir = tempfile.TemporaryDirectory()
        self._old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self._db_dir.name, "test.db")
        database.init_schema()

    def tearDown(self):
        from core import database

        database.DB_PATH = self._old_db
        self._db_dir.cleanup()

    def _event(self, reason="флуд"):
        from domain.events import ModerationEvent, PunishmentType

        return ModerationEvent(
            event_type=PunishmentType.MUTE,
            line=f"line {reason}",
            moderator_html="<code>Mod</code>",
            target_html="<code>Bad</code>",
            reason=reason,
            needs_screenshot=True,
        )

    def test_duplicate_event_is_ignored(self):
        from services.operation_queue import OperationQueue

        queue = OperationQueue(processing_delay=0)
        queue._process_next = lambda: None
        event = self._event()
        queue.enqueue(event)
        queue.enqueue(event)
        self.assertEqual(len(queue._capture_queue), 1)
        self.assertFalse(queue.is_busy)

    def test_failed_screenshot_is_retried_after_the_next_one(self):
        import sys
        from PyQt5.QtCore import QTimer
        from PyQt5.QtWidgets import QApplication
        from services.operation_queue import OperationQueue
        from threads.message_sender import MessageSenderThread
        from domain.worker_client import DeliveryError

        app = QApplication.instance() or QApplication(sys.argv)
        queue = OperationQueue()
        logs = []
        queue.log_signal.connect(logs.append)
        queue.warning_signal.connect(logs.append)
        order = []
        calls = {}

        class Flaky(MessageSenderThread):
            def _attempt(self):
                name = self.args[0]
                calls[name] = calls.get(name, 0) + 1
                order.append(name)
                if name == "one" and calls[name] == 1:
                    raise DeliveryError("ВК не подтвердил загрузку скриншота", retry=True)
                return True, f"[SYSTEM] sent {name}"

        queue._make_sender = lambda job: Flaky(
            "screenshot", "vk", job.photo_path, vk_user_id="1"
        )
        queue.enqueue_screenshot("one", "vk")
        queue.enqueue_screenshot("two", "vk")

        finished = {"done": False}

        def finish():
            finished["done"] = True
            app.quit()

        QTimer.singleShot(4500, finish)
        app.exec_()
        self.assertTrue(finished["done"])
        self.assertEqual(calls, {"one": 2, "two": 1})
        self.assertEqual(order, ["one", "two", "one"])
        self.assertEqual(logs, ["[SYSTEM] sent two", "[SYSTEM] sent one"])

    def test_different_reasons_are_both_queued(self):
        from services.operation_queue import OperationQueue

        queue = OperationQueue(processing_delay=0)
        queue._process_next = lambda: None
        queue.enqueue(self._event("флуд"))
        queue.enqueue(self._event("спам"))
        self.assertEqual(len(queue._capture_queue), 2)


class DeliveryRetryTests(unittest.TestCase):
    def _png(self):
        from PIL import Image

        handle = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        handle.close()
        Image.new("RGB", (2, 2), "red").save(handle.name)
        return handle.name

    def test_retry_reuses_random_id_and_uploaded_photo(self):
        state = worker_client.VkDelivery()
        upload = _Response(200, payload={"ok": True, "upload_url": "https://pu.vk.com/upload"})
        saved = _Response(200, payload={"server": 1, "photo": "pic", "hash": "abc"})
        failed = _Response(502, payload={"ok": False})
        sent = _Response(200, payload={"ok": True})
        path = self._png()
        try:
            with patch(
                "domain.worker_client.requests.post",
                side_effect=[upload, saved, failed, sent],
            ) as post:
                with self.assertRaises(worker_client.DeliveryError) as caught:
                    worker_client.send_vk_message("7", "скрин", path, state=state)
                self.assertTrue(caught.exception.retry)
                worker_client.send_vk_message("7", "скрин", path, state=state)
            first = post.call_args_list[2].kwargs["json"]
            second = post.call_args_list[3].kwargs["json"]
            self.assertEqual(first["random_id"], state.random_id)
            self.assertEqual(second["random_id"], state.random_id)
            self.assertEqual(second["uploaded_photo"], "pic")
            self.assertEqual(post.call_count, 4)
        finally:
            os.remove(path)

    def test_jpeg_is_used_only_after_png_upload_failure(self):
        state = worker_client.VkDelivery()
        upload = _Response(200, payload={"ok": True, "upload_url": "https://pu.vk.com/upload"})
        rejected = _Response(500, payload={})
        saved = _Response(200, payload={"server": 1, "photo": "pic", "hash": "abc"})
        sent = _Response(200, payload={"ok": True})
        path = self._png()
        try:
            with patch(
                "domain.worker_client.requests.post",
                side_effect=[upload, rejected, upload, saved, sent],
            ) as post:
                with self.assertRaises(worker_client.DeliveryError):
                    worker_client.send_vk_message("7", "скрин", path, state=state)
                self.assertTrue(state.use_jpeg)
                self.assertEqual(post.call_args_list[1].kwargs["files"]["photo"][0], "screenshot.png")
                worker_client.send_vk_message("7", "скрин", path, state=state)
            self.assertEqual(post.call_args_list[3].kwargs["files"]["photo"][0], "screenshot.jpg")
            self.assertEqual(post.call_args_list[3].kwargs["files"]["photo"][2], "image/jpeg")
        finally:
            os.remove(path)

    def test_network_error_hides_url_and_token(self):
        import requests

        secret = "https://pu.vk.com/upload?token=SECRET"
        with patch(
            "domain.worker_client.requests.post",
            side_effect=requests.ConnectionError(secret),
        ):
            with self.assertRaises(worker_client.DeliveryError) as caught:
                worker_client.send_vk_message("7", "мут")
        text = str(caught.exception)
        self.assertTrue(caught.exception.retry)
        self.assertNotIn("SECRET", text)
        self.assertNotIn("pu.vk.com", text)
        self.assertNotIn("https://", text)

    def test_worker_without_acknowledgement_is_retried(self):
        response = _Response(200, payload={"upload_url": "https://pu.vk.com/upload"})
        with patch("domain.worker_client.requests.post", return_value=response):
            with self.assertRaises(worker_client.DeliveryError) as caught:
                worker_client.send_vk_message("7", "мут")
        self.assertTrue(caught.exception.retry)

    def test_upload_405_is_retried(self):
        state = worker_client.VkDelivery()
        upload = _Response(200, payload={"ok": True, "upload_url": "https://pu.vk.com/upload"})
        rejected = _Response(405, payload={})
        path = self._png()
        try:
            with patch(
                "domain.worker_client.requests.post",
                side_effect=[upload, rejected],
            ):
                with self.assertRaises(worker_client.DeliveryError) as caught:
                    worker_client.send_vk_message("7", "скрин", path, state=state)
            self.assertTrue(caught.exception.retry)
            self.assertIn("405", str(caught.exception))
        finally:
            os.remove(path)

    def test_auth_error_is_not_retried(self):
        response = _Response(401, payload={})
        with patch("domain.worker_client.requests.post", return_value=response):
            with self.assertRaises(worker_client.DeliveryError) as caught:
                worker_client.send_vk_message("7", "мут")
        self.assertFalse(caught.exception.retry)

    def test_sender_schedules_increasing_retry_delays(self):
        from threads.message_sender import RETRY_DELAYS, MessageSenderThread

        sender = MessageSenderThread("screenshot", "vk", "missing.png", vk_user_id="7")
        delays = []
        with patch.object(
            sender,
            "_attempt",
            side_effect=worker_client.DeliveryError("ВК: соединение прервано", retry=True),
        ):
            for _ in RETRY_DELAYS:
                sender.run()
                delays.append(sender.retry_delay)
            sender.run()
            delays.append(sender.retry_delay)
        self.assertEqual(delays, [3, 10, 30, 60, 300, 300])


if __name__ == "__main__":
    unittest.main()
