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


class NoopAndDuplicateTests(unittest.TestCase):
    def run_scripted_task(self, fixture, replies):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            if fixture is not None:
                with open("example.txt", "w", encoding="utf-8") as file:
                    file.write(fixture)
            with patch.object(smallops, "ask_model", side_effect=replies), patch.object(
                smallops, "confirm_action", return_value=True
            ) as confirm, contextlib.redirect_stdout(output):
                smallops.run_task("fake-model", "test rejection handling")
            final = None
            if fixture is not None:
                with open("example.txt", encoding="utf-8") as file:
                    final = file.read()
        return output.getvalue(), final, confirm

    def test_identical_replacement_is_rejected_without_approval(self):
        replies = [
            json.dumps({"action": "replace_line", "path": "example.txt", "line_number": 1, "content": "same"}),
            json.dumps({"action": "done", "summary": "stop after no-op"}),
        ]

        output, final, confirm = self.run_scripted_task("same\n", replies)

        self.assertIn("NOTHING CHANGED", output)
        self.assertEqual(final, "same\n")
        confirm.assert_not_called()

    def test_whitespace_only_replacement_is_rejected(self):
        replies = [
            json.dumps({"action": "replace_line", "path": "example.txt", "line_number": 1, "content": "same   "}),
            json.dumps({"action": "done", "summary": "stop after no-op"}),
        ]

        output, final, _ = self.run_scripted_task("same\n", replies)

        self.assertIn("NO REAL CHANGE", output)
        self.assertEqual(final, "same\n")

    def test_same_action_and_arguments_are_rejected_back_to_back(self):
        list_dir = json.dumps({"action": "list_dir", "path": "."})
        replies = [list_dir, list_dir, json.dumps({"action": "done", "summary": "stopped"})]

        output, _, confirm = self.run_scripted_task(None, replies)

        self.assertIn("same action with the same arguments", output)
        self.assertEqual(confirm.call_count, 1)

    def test_session_stops_after_three_consecutive_rejections(self):
        rejected = json.dumps({"action": "insert_line", "path": "missing.txt", "line_number": 1, "content": "x"})
        output, _, _ = self.run_scripted_task(None, [rejected, rejected, rejected])

        self.assertIn("Stopping: reached 3 consecutive rejected actions", output)


if __name__ == "__main__":
    unittest.main()
