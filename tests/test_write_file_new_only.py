import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch


PYTHON_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
sys.path.insert(0, PYTHON_DIR)
import main as smallops


class WriteFileNewOnlyTests(unittest.TestCase):
    def run_scripted_task(self, folder, replies, confirm_action):
        output = io.StringIO()
        with contextlib.chdir(folder):
            with patch.object(smallops, "ask_model", side_effect=replies), patch.object(
                smallops, "confirm_action", confirm_action
            ), contextlib.redirect_stdout(output):
                smallops.run_task("fake-model", "create a file")
        return output.getvalue()

    def test_scripted_reply_creates_new_file_after_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            confirm = unittest.mock.Mock(return_value=True)
            replies = [
                json.dumps({"action": "write_file", "path": "new.txt", "content": "hello\n"}),
                json.dumps({"action": "done", "summary": "created file"}),
            ]

            self.run_scripted_task(folder, replies, confirm)

            confirm.assert_called_once()
            with open(os.path.join(folder, "new.txt"), encoding="utf-8") as file:
                self.assertEqual(file.read(), "hello\n")

    def test_scripted_reply_refuses_existing_file_and_names_alternatives(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "existing.txt")
            with open(path, "w", encoding="utf-8") as file:
                file.write("keep this\n")
            confirm = unittest.mock.Mock(return_value=True)
            replies = [
                json.dumps({"action": "write_file", "path": "existing.txt", "content": "overwrite\n"}),
                json.dumps({"action": "done", "summary": "stop after rejection"}),
            ]

            output = self.run_scripted_task(folder, replies, confirm)

            confirm.assert_not_called()
            self.assertIn("Use insert_line or replace_line", output)
            with open(path, encoding="utf-8") as file:
                self.assertEqual(file.read(), "keep this\n")

    def test_scripted_reply_blocks_path_traversal(self):
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "workspace")
            os.mkdir(folder)
            confirm = unittest.mock.Mock(return_value=True)
            replies = [
                json.dumps({"action": "write_file", "path": "../escape.txt", "content": "outside\n"}),
                json.dumps({"action": "done", "summary": "stop after rejection"}),
            ]

            output = self.run_scripted_task(folder, replies, confirm)

            confirm.assert_not_called()
            self.assertIn("resolves outside the working folder", output)
            self.assertFalse(os.path.exists(os.path.join(root, "escape.txt")))


if __name__ == "__main__":
    unittest.main()
