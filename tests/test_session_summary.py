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


class SessionSummaryTests(unittest.TestCase):
    def run_scripted_task(self, folder, replies, command_runner=None):
        output = io.StringIO()
        with contextlib.chdir(folder):
            with patch.object(smallops, "ask_model", side_effect=replies), patch.object(
                smallops, "confirm_action", return_value=True
            ), patch.object(smallops.subprocess, "run", side_effect=command_runner) if command_runner else contextlib.nullcontext(), contextlib.redirect_stdout(output):
                smallops.run_task("fake-model", "test session summary")
        return output.getvalue()

    def test_summary_reports_created_file_and_separates_model_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            replies = [
                json.dumps({"action": "write_file", "path": "new.txt", "content": "created"}),
                json.dumps({"action": "done", "summary": "I created the file"}),
            ]

            output = self.run_scripted_task(folder, replies)

            self.assertIn("Files created: new.txt", output)
            self.assertIn("Model final claim: I created the file", output)
            self.assertNotIn("MISMATCH:", output)

    def test_summary_reports_modified_file(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "edit.txt"), "w", encoding="utf-8") as file:
                file.write("before\n")
            replies = [
                json.dumps({"action": "replace_line", "path": "edit.txt", "line_number": 1, "content": "after"}),
                json.dumps({"action": "done", "summary": "updated file"}),
            ]

            output = self.run_scripted_task(folder, replies)

            self.assertIn("Files modified: edit.txt", output)

    def test_summary_reports_deleted_file_and_real_command_exit_code(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "old.txt"), "w", encoding="utf-8") as file:
                file.write("remove me")

            def fake_run(command, **kwargs):
                os.remove("old.txt")
                return SimpleNamespace(stdout="", stderr="simulated error", returncode=7)

            replies = [
                json.dumps({"action": "run_command", "command": "python --version"}),
                json.dumps({"action": "done", "summary": "finished cleanup"}),
            ]

            output = self.run_scripted_task(folder, replies, fake_run)

            self.assertIn("Files deleted: old.txt", output)
            self.assertIn("python --version (exit code: 7)", output)

    def test_done_without_file_changes_is_flagged(self):
        with tempfile.TemporaryDirectory() as folder:
            replies = [json.dumps({"action": "done", "summary": "everything is fixed"})]

            output = self.run_scripted_task(folder, replies)

            self.assertIn("Model final claim: everything is fixed", output)
            self.assertIn("MISMATCH: model said done; no files changed.", output)

    def test_model_request_failure_still_prints_session_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            output = self.run_scripted_task(folder, [RuntimeError("connection failed")])

            self.assertIn("Stop reason: model request failed", output)
            self.assertIn("Model final claim: none", output)

    def test_summary_counts_corrective_retries_and_rejected_actions(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "same.txt"), "w", encoding="utf-8") as file:
                file.write("same\n")
            replies = [
                "not json",
                json.dumps({"action": "replace_line", "path": "same.txt", "line_number": 1, "content": "same"}),
                json.dumps({"action": "done", "summary": "task complete"}),
            ]

            output = self.run_scripted_task(folder, replies)

            self.assertIn("Corrective retries: 1", output)
            self.assertIn("Rejected actions: 1", output)


if __name__ == "__main__":
    unittest.main()
