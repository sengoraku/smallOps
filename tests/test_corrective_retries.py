import contextlib
import io
import json
import os
import re
import sys
import unittest
from unittest.mock import patch


PYTHON_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
sys.path.insert(0, PYTHON_DIR)
import main as smallops


class CorrectiveRetryTests(unittest.TestCase):
    def run_scripted_task(self, replies, patches=()):
        output = io.StringIO()
        with patch.object(smallops, "ask_model", side_effect=replies) as ask_model, patch.object(
            smallops, "confirm_action", return_value=True
        ), contextlib.redirect_stdout(output):
            with patches[0] if patches else contextlib.nullcontext():
                smallops.run_task("fake-model", "test retry handling")
        return output.getvalue(), ask_model

    def test_invalid_json_gets_guide_and_can_recover(self):
        output, ask_model = self.run_scripted_task([
            "not json",
            json.dumps({"action": "done", "summary": "recovered"}),
        ])

        self.assertIn("Corrective retry 1/5", output)
        feedback = ask_model.call_args_list[1].args[1][-1]["content"]
        self.assertIn('"action": "replace_line"', feedback)
        self.assertIn('"action": "done"', feedback)

    def test_invented_action_gets_rejected_and_can_recover(self):
        output, _ = self.run_scripted_task([
            json.dumps({"action": "fix_bug"}),
            json.dumps({"action": "done", "summary": "recovered"}),
        ])

        self.assertIn("Unknown action 'fix_bug'", output)
        self.assertIn("Corrective retry 1/5", output)

    def test_consecutive_retry_cap_stops_after_two_retries(self):
        invalid = json.dumps({"action": "edit_file"})
        output, ask_model = self.run_scripted_task([invalid, invalid, invalid])

        self.assertEqual(ask_model.call_count, 3)
        self.assertEqual(len(re.findall(r"Corrective retry \d+/\d+", output)), 2)
        self.assertIn("Corrective retry limit reached", output)

    def test_session_retry_cap_stops_even_when_lower_than_consecutive_cap(self):
        invalid = "not json"
        patches = (
            patch.object(smallops, "MAX_CORRECTIVE_RETRIES_SESSION", 1),
        )
        output, ask_model = self.run_scripted_task([invalid, invalid], patches)

        self.assertEqual(ask_model.call_count, 2)
        self.assertEqual(len(re.findall(r"Corrective retry \d+/\d+", output)), 1)
        self.assertIn("Corrective retry limit reached", output)


if __name__ == "__main__":
    unittest.main()
