import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch


PYTHON_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
sys.path.insert(0, PYTHON_DIR)
import main as smallops


class RunCommandTests(unittest.TestCase):
    def test_scripted_reply_maps_leading_python_and_reports_it(self):
        replies = [
            json.dumps({"action": "run_command", "command": "python --version"}),
            json.dumps({"action": "done", "summary": "checked Python"}),
        ]
        fake_process = SimpleNamespace(stdout="Python 3.12.3\n", stderr="", returncode=0)
        output = io.StringIO()

        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            with patch.object(smallops, "ask_model", side_effect=replies) as ask_model, patch.object(
                smallops, "confirm_action", return_value=True
            ), patch.object(smallops.subprocess, "run", return_value=fake_process) as run:
                with contextlib.redirect_stdout(output):
                    smallops.run_task("fake-model", "check Python version")

        run.assert_called_once_with(
            "python3 --version", shell=True, capture_output=True, text=True, timeout=30
        )
        self.assertIn("leading `python`", ask_model.call_args_list[0].args[1][0]["content"])
        self.assertIn("Command mapped from python to python3.", output.getvalue())


if __name__ == "__main__":
    unittest.main()
