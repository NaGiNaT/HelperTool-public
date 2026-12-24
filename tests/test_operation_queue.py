import os
import tempfile
import unittest

from core import database
from services import operation_store
from services.operation_queue import OperationQueue


class OperationQueuePersistenceTests(unittest.TestCase):
    def setUp(self):
        self._db_dir = tempfile.TemporaryDirectory()
        self._old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self._db_dir.name, "test.db")
        database.init_schema()
        self._shot = os.path.join(self._db_dir.name, "shot.png")
        with open(self._shot, "wb") as handle:
            handle.write(b"png")

    def tearDown(self):
        database.DB_PATH = self._old_db
        self._db_dir.cleanup()

    def test_unfinished_screenshot_is_restored_after_restart(self):
        queue = OperationQueue(processing_delay=0)
        queue._pump_send = lambda: None
        job_id = queue.enqueue_screenshot(self._shot, "vk")

        restored = OperationQueue(processing_delay=0)
        restored._pump_send = lambda: None
        restored.restore()

        self.assertIn(job_id, restored._jobs)
        self.assertEqual(restored._jobs[job_id].photo_path, self._shot)
        self.assertIn(job_id, restored._send_queue)
        self.assertTrue(os.path.exists(self._shot))

    def test_missing_screenshot_does_not_block_restore(self):
        queue = OperationQueue(processing_delay=0)
        queue._pump_send = lambda: None
        missing = os.path.join(self._db_dir.name, "missing.png")
        queue.enqueue_screenshot(missing, "vk")
        queue.enqueue_screenshot(self._shot, "vk")

        restored = OperationQueue(processing_delay=0)
        restored._pump_send = lambda: None
        restored.restore()

        statuses = sorted(job.status for job in restored._jobs.values())
        self.assertEqual(statuses, ["captured", "failed"])
        self.assertEqual(len(restored._send_queue), 1)
        self.assertEqual(len(restored.session_history()), 1)

    def test_rejected_job_is_not_restored_for_sending(self):
        queue = OperationQueue(processing_delay=0)
        queue._pump_send = lambda: None
        job_id = queue.enqueue_screenshot(self._shot, "vk")
        self.assertTrue(queue.reject_job(job_id))
        self.assertEqual(queue._jobs[job_id].status, "rejected")

        restored = OperationQueue(processing_delay=0)
        restored._pump_send = lambda: None
        restored.restore()
        self.assertNotIn(job_id, restored._send_queue)
        self.assertTrue(os.path.exists(self._shot))

    def test_successful_send_is_kept_in_session_history(self):
        queue = OperationQueue(processing_delay=0)
        job_id = queue.enqueue_screenshot(self._shot, "vk")
        job = queue._jobs[job_id]
        queue._finish_job(job, "sent", "[SYSTEM] Скриншот отправлен во ВКонтакте")

        history = queue.session_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].status, "sent")
        self.assertEqual(operation_store.load_unfinished(), [])
        self.assertEqual(len(operation_store.load_finished_since(queue.session_started_at - 1)), 1)


if __name__ == "__main__":
    unittest.main()
