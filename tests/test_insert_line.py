import contextlib
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch


PYTHON_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
sys.path.insert(0, PYTHON_DIR)
import main as smallops


class InsertLineTests(unittest.TestCase):
    def run_scripted_task(self, fixture, replies):
        with tempfile.TemporaryDirectory() as folder:
            with contextlib.chdir(folder):
                with open("example.py", "w", encoding="utf-8") as file:
                    file.write(fixture)

                with patch.object(smallops, "ask_model", side_effect=replies), patch.object(
                    smallops, "confirm_action", return_value=True
                ):
                    smallops.run_task("fake-model", "edit the fixture")

                with open("example.py", "r", encoding="utf-8") as file:
                    return file.read()

    def test_scripted_reply_inserts_line_before_requested_line(self):
        replies = [
            json.dumps({
                "action": "insert_line",
                "path": "example.py",
                "line_number": 1,
                "content": "# greeting",
            }),
            json.dumps({"action": "done", "summary": "inserted comment"}),
        ]

        result = self.run_scripted_task("print('hello')\n", replies)

        self.assertEqual(result, "# greeting\nprint('hello')\n")

    def test_scripted_reply_rejects_out_of_range_line_number(self):
        replies = [
            json.dumps({
                "action": "insert_line",
                "path": "example.py",
                "line_number": 3,
                "content": "# out of range",
            }),
            json.dumps({"action": "done", "summary": "stop after rejection"}),
        ]

        result = self.run_scripted_task("print('hello')\n", replies)

        self.assertEqual(result, "print('hello')\n")


if __name__ == "__main__":
    unittest.main()
