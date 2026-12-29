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


class ReplaceLineTests(unittest.TestCase):
    def run_scripted_task(self, fixture, replies):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            with open("example.py", "w", encoding="utf-8") as file:
                file.write(fixture)

            with patch.object(smallops, "ask_model", side_effect=replies), patch(
                "builtins.input", return_value="y"
            ), contextlib.redirect_stdout(output):
                smallops.run_task("fake-model", "edit the fixture")

            with open("example.py", "r", encoding="utf-8") as file:
                result = file.read()
        return result, output.getvalue()

    def test_scripted_reply_replaces_line_and_diff_shows_old_line(self):
        replies = [
            json.dumps({
                "action": "replace_line",
                "path": "example.py",
                "line_number": 2,
                "content": "    return a + b",
            }),
            json.dumps({"action": "done", "summary": "fixed addition"}),
        ]

        result, output = self.run_scripted_task("def add(a, b):\n    return a - b\n", replies)

        self.assertEqual(result, "def add(a, b):\n    return a + b\n")
        self.assertIn("-    return a - b", output)
        self.assertIn("+    return a + b", output)

    def test_scripted_reply_rejects_out_of_range_line_number(self):
        replies = [
            json.dumps({
                "action": "replace_line",
                "path": "example.py",
                "line_number": 2,
                "content": "replacement",
            }),
            json.dumps({"action": "done", "summary": "stop after rejection"}),
        ]

        result, output = self.run_scripted_task("one line\n", replies)

        self.assertEqual(result, "one line\n")
        self.assertIn("line_number 2 is out of range", output)


if __name__ == "__main__":
    unittest.main()
