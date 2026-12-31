import os
import re
import sys
import json
import hashlib
import time
import difflib
import subprocess
import urllib.request

OLLAMA_URL = "http://localhost:11434"
MAX_STEPS = 10
MAX_CORRECTIVE_RETRIES_CONSECUTIVE = 2
MAX_CORRECTIVE_RETRIES_SESSION = 5
MAX_CONSECUTIVE_REJECTIONS = 3
MAX_HUMAN_REVISION_REQUESTS = 2
VALID_ACTIONS = {
    "read_file", "write_file", "insert_line", "replace_line", "list_dir", "run_command", "done"
}
ACTION_EXAMPLES = """Valid actions (one-line examples):
{"action": "read_file", "path": "example.py"}
{"action": "write_file", "path": "new.txt", "content": "hello"}
{"action": "insert_line", "path": "example.py", "line_number": 1, "content": "new line"}
{"action": "replace_line", "path": "example.py", "line_number": 1, "content": "replacement"}
{"action": "list_dir", "path": "."}
{"action": "run_command", "command": "python3 --version"}
{"action": "done", "summary": "task complete"}"""

MODEL_PROFILES = {
    "deepseek-coder:1.3b": {
        "strengths": ["small code edits", "syntax fixes", "simple single-file functions"],
        "weaknesses": ["multi-file reasoning", "complex logic", "long context"],
    },
    "qwen2.5-coder:1.5b": {
        "strengths": ["small components", "basic forms", "simple CRUD logic"],
        "weaknesses": ["architecture decisions", "long multi-step tasks"],
    },
    "llama3.2:1b": {
        "strengths": ["simple text edits", "basic scripting"],
        "weaknesses": ["code-specific tasks", "complex reasoning"],
    },
}

DESTRUCTIVE_COMMANDS = ["rm ", "sudo ", "del ", "format ", "mkfs", "dd if="]
SENSITIVE_PATH_PARTS = {"secret", "secrets", "credential", "credentials", "auth", "security"}

SYSTEM_PROMPT = """You are a careful coding assistant that works in small, confirmed steps.

You can only respond with ONE JSON object per turn, in exactly this format:
{"action": "read_file", "path": "example.py"}
{"action": "insert_line", "path": "example.py", "line_number": 1, "content": "a new line"}
{"action": "replace_line", "path": "example.py", "line_number": 1, "content": "replacement line"}
{"action": "write_file", "path": "example.py", "content": "..."}
{"action": "list_dir", "path": "."}
{"action": "run_command", "command": "..."}
{"action": "done", "summary": "what you accomplished"}

Rules:
- Only output the JSON object. No explanation, no markdown fences, no extra text.
- read_file shows each line as "N| text". The "N| " is not part of the file; never put it in content.
- To add a line to an existing file use insert_line. The new line goes BEFORE line_number; use the last line number + 1 to add at the end.
- To change one existing line use replace_line. The diff preview shows the old line and its replacement.
- Use write_file to create new files.
- A leading `python` in a run_command is changed to `python3` before execution; the result will say when this happens.
- Use "done" once the task is complete.
- Keep each action small and focused on one file or one change at a time.
- When editing a file, preserve all existing content except the specific part you are changing.
"""


def classify_risk(action_type, details):
    if action_type == "run_command":
        cmd = details.get("command", "").lower()
        if any(bad in cmd for bad in DESTRUCTIVE_COMMANDS):
            return "high"
        return "medium"

    if action_type == "write_file":
        path = details.get("path", "")
        content = details.get("content", "")
        normalized_path = path.replace("\\", "/").lower()
        path_parts = normalized_path.split("/")
        filename = path_parts[-1] if path_parts else ""
        filename_stem = os.path.splitext(filename)[0]
        sensitive_extension = os.path.splitext(filename)[1] in (".pem", ".key", ".p12", ".pfx")
        if (any(part in SENSITIVE_PATH_PARTS for part in path_parts)
                or filename_stem in SENSITIVE_PATH_PARTS
                or filename == ".env" or filename.startswith(".env.") or sensitive_extension):
            return "high"

        try:
            with open(path, "r", encoding="utf-8") as file:
                old_content = file.read()
        except FileNotFoundError:
            old_content = None
        except (OSError, UnicodeDecodeError):
            return "medium"

        new_lines = content.splitlines()
        if old_content is None:
            return "high" if len(new_lines) >= 20 else "medium"

        old_lines = old_content.splitlines()
        removed = 0
        added = 0
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
            if tag in ("delete", "replace"):
                removed += old_end - old_start
            if tag in ("insert", "replace"):
                added += new_end - new_start

        changed_share = (removed + added) / max(len(old_lines) + len(new_lines), 1)
        if removed >= 20 or changed_share >= 0.5:
            return "high"
        if removed > 0 or added >= 20 or changed_share >= 0.2:
            return "medium"
        return "low"

    if action_type in ("read_file", "list_dir"):
        return "low"

    return "medium"


def show_model_profile(model_name):
    profile = MODEL_PROFILES.get(model_name)
    if not profile:
        print(f"\nNo profile data for '{model_name}' yet — proceed with caution.\n")
        return
    print(f"\nModel: {model_name}")
    print(f"  Good at: {', '.join(profile['strengths'])}")
    print(f"  Weak at: {', '.join(profile['weaknesses'])}\n")


def show_diff(path, new_content):
    """Show a unified diff between the existing file (if any) and the proposed new content."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            old_lines = f.readlines()
    except FileNotFoundError:
        old_lines = []

    new_lines = new_content.splitlines(keepends=True)

    diff = list(difflib.unified_diff(
        old_lines, new_lines,
        fromfile=f"{path} (current)",
        tofile=f"{path} (proposed)",
        lineterm=""
    ))

    if not diff:
        print("(no visible changes)")
        return

    print("\n--- Diff preview ---")
    for line in diff:
        print(line if line.endswith("\n") else line + "\n", end="")


def confirm_action(action_type, details, risk):
    print(f"\n--- Proposed action ---")
    print(f"Type: {action_type}")

    if action_type == "write_file":
        path = details.get("path", "")
        content = details.get("content", "")
        print(f"Path: {path}")
        show_diff(path, content)
    else:
        print(f"Details: {json.dumps(details, indent=2)}")

    print(f"\nRisk level: {risk.upper()}")

    if risk == "high":
        print("\n⚠️  This is a HIGH RISK action and requires explicit confirmation.")

    answer = input("Proceed? [y=approve / r=revise / Enter=cancel]: ").strip().lower()
    if answer == "y":
        return "approve"
    if answer == "r":
        return "revise"
    return "cancel"


def same_code(a, b):
    """True if two texts have the same lines, ignoring trailing spaces and the final newline."""
    return [line.rstrip() for line in a.splitlines()] == [line.rstrip() for line in b.splitlines()]


NUMBER_PREFIX = re.compile(r"^\d+\| ?")


def number_lines(text):
    """Show a file's lines as 'N| text' so the model can refer to a line number."""
    lines = text.splitlines()
    if not lines:
        return "(file is empty)"
    return "\n".join(f"{i}| {line}" for i, line in enumerate(lines, start=1))


def build_insert(action):
    """Work out the new file text for an insert_line action. Returns (new_text, error)."""
    path = action.get("path", "")
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines(keepends=True)
    except FileNotFoundError:
        return None, f"'{path}' does not exist. Use write_file to create a new file."
    except (OSError, UnicodeDecodeError) as e:
        return None, f"could not read '{path}': {e}"

    try:
        number = int(action.get("line_number"))
    except (TypeError, ValueError):
        return None, "line_number must be a whole number."

    if number < 1 or number > len(lines) + 1:
        return None, (f"line_number {number} is out of range. The file has {len(lines)} "
                      f"line(s); use 1 to {len(lines) + 1}.")

    text = str(action.get("content", ""))
    parts = text.split("\n")
    if all(NUMBER_PREFIX.match(p) for p in parts):
        text = "\n".join(NUMBER_PREFIX.sub("", p, count=1) for p in parts)

    if number == len(lines) + 1 and lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.insert(number - 1, text + "\n")
    return "".join(lines), None


def build_replace(action):
    """Work out the new file text for a replace_line action. Returns (new_text, error)."""
    path = action.get("path", "")
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines(keepends=True)
    except FileNotFoundError:
        return None, f"'{path}' does not exist. Use write_file to create a new file."
    except (OSError, UnicodeDecodeError) as e:
        return None, f"could not read '{path}': {e}"

    try:
        number = int(action.get("line_number"))
    except (TypeError, ValueError):
        return None, "line_number must be a whole number."

    if number < 1 or number > len(lines):
        return None, (f"line_number {number} is out of range. The file has {len(lines)} "
                      f"line(s); use 1 to {len(lines)}.")

    text = str(action.get("content", ""))
    parts = text.split("\n")
    if all(NUMBER_PREFIX.match(p) for p in parts):
        text = "\n".join(NUMBER_PREFIX.sub("", p, count=1) for p in parts)

    ending = "\n" if lines[number - 1].endswith("\n") else ""
    lines[number - 1] = text + ending
    return "".join(lines), None


def validate_working_path(path):
    """Reject file write paths that resolve outside the working folder."""
    base = os.path.realpath(os.getcwd())
    target = os.path.realpath(path)
    try:
        if os.path.commonpath((base, target)) != base:
            return f"'{path}' resolves outside the working folder."
    except ValueError:
        return f"'{path}' resolves outside the working folder."
    return None


def validate_new_file_target(path):
    """Reject write targets outside the working folder or paths that already exist."""
    error = validate_working_path(path)
    if error:
        return error
    if os.path.lexists(path):
        return f"'{path}' already exists. Use insert_line or replace_line to edit it."
    return None


def write_change_rejection(path, proposed):
    """Return a rejection reason when a rewrite changes no code or only whitespace."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            current = f.read()
    except (OSError, UnicodeDecodeError) as e:
        return f"could not read '{path}' to check the proposed change: {e}"

    if current == proposed:
        return f"NOTHING CHANGED: '{path}' already contains exactly this content."
    if same_code(current, proposed):
        return f"NO REAL CHANGE: '{path}' differs only in whitespace."
    return None


def snapshot_files(root=None):
    """Return SHA-256 hashes for regular files under root, excluding Git metadata."""
    root = os.path.realpath(root or os.getcwd())
    snapshot = {}
    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        directories[:] = [
            name for name in directories
            if name != ".git" and not os.path.islink(os.path.join(current, name))
        ]
        for name in filenames:
            path = os.path.join(current, name)
            if os.path.islink(path):
                continue
            digest = hashlib.sha256()
            try:
                with open(path, "rb") as file:
                    for chunk in iter(lambda: file.read(1024 * 1024), b""):
                        digest.update(chunk)
            except OSError:
                continue
            snapshot[os.path.relpath(path, root)] = digest.hexdigest()
    return snapshot


def print_session_summary(before, after, action_log, corrective_retries, stop_reason, model_claim):
    created = sorted(after.keys() - before.keys())
    deleted = sorted(before.keys() - after.keys())
    modified = sorted(
        path for path in before.keys() & after.keys() if before[path] != after[path]
    )

    def show_files(label, paths):
        print(f"{label}: {', '.join(paths) if paths else 'none'}")

    print("\n=== Session summary ===")
    show_files("Files created", created)
    show_files("Files modified", modified)
    show_files("Files deleted", deleted)

    commands = [
        event for event in action_log
        if event.get("type") == "action" and event.get("action") == "run_command"
        and event.get("status") in ("executed", "error")
    ]
    if commands:
        print("Commands run:")
        for event in commands:
            exit_code = event.get("exit_code", "unavailable")
            print(f"- {event.get('command', '')} (exit code: {exit_code})")
    else:
        print("Commands run: none")

    rejections = sum(
        event.get("type") == "action" and event.get("status") == "rejected"
        for event in action_log
    )
    print(f"Corrective retries: {corrective_retries}")
    human_revisions = sum(
        event.get("type") == "action" and event.get("status") == "revision_requested"
        for event in action_log
    )
    print(f"Human revision requests: {human_revisions}")
    print(f"Rejected actions: {rejections}")
    print(f"Stop reason: {stop_reason}")
    print(f"Model final claim: {model_claim if model_claim is not None else 'none'}")
    if model_claim is not None and not (created or modified or deleted):
        print("MISMATCH: model said done; no files changed.")


def execute_action(action_type, details, allow_existing=False, action_event=None):
    try:
        if action_type == "read_file":
            with open(details["path"], "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
            return number_lines(text)[:2000]

        elif action_type == "write_file":
            path = details["path"]
            error = validate_working_path(path)
            if error:
                return f"REJECTED: {error}"
            if not allow_existing:
                error = validate_new_file_target(path)
                if error:
                    return f"REJECTED: {error}"

            with open(path, "w", encoding="utf-8") as f:
                f.write(details["content"])

            with open(path, "r", encoding="utf-8") as f:
                after = f.read()

            return f"Wrote '{path}' (checked by re-reading the file)."

        elif action_type == "list_dir":
            return os.listdir(details.get("path", "."))

        elif action_type == "run_command":
            command = details["command"]
            mapped_command = re.sub(r"^(\s*)python(?=\s|$)", r"\1python3", command)
            result = subprocess.run(
                mapped_command, shell=True, capture_output=True, text=True, timeout=30
            )
            if action_event is not None:
                action_event["exit_code"] = result.returncode
            output = (result.stdout or result.stderr)[:2000]
            if mapped_command != command:
                output = f"Command mapped from python to python3.\n{output}"
            return output

        else:
            return f"Unknown action type: {action_type}"

    except Exception as e:
        if action_event is not None and action_type == "run_command":
            action_event["status"] = "error"
        return f"Error executing action: {e}"


def get_installed_model():
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=10) as response:
            data = json.loads(response.read())
            models = data.get("models", [])
            if not models:
                print("No Ollama models found. Run 'ollama pull <model>' first.")
                sys.exit(1)
            return models[0]["name"]
    except Exception as e:
        print(f"Could not connect to Ollama: {e}")
        sys.exit(1)


def ask_model(model, messages, max_retries=3, retry_delay=3):
    """Send conversation history to Ollama chat endpoint, return raw text response."""
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "stream": False,
        "format": "json"
    }).encode("utf-8")

    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            req = urllib.request.Request(
                f"{OLLAMA_URL}/api/chat",
                data=payload,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=180) as response:
                result = json.loads(response.read())
                return result.get("message", {}).get("content", "")
        except Exception as e:
            last_error = e
            print(f"Model request failed (attempt {attempt}/{max_retries}): {e}")
            if attempt < max_retries:
                print(f"Retrying in {retry_delay} seconds...")
                time.sleep(retry_delay)

    raise RuntimeError(f"Model request failed after {max_retries} attempts: {last_error}")


def parse_action(raw_text):
    try:
        return json.loads(raw_text.strip())
    except json.JSONDecodeError:
        return None


def run_task(model, task_description):
    before_files = snapshot_files()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Task: {task_description}"}
    ]

    corrective_retries = 0
    consecutive_retries = 0
    consecutive_rejections = 0
    human_revision_requests = 0
    last_action_signature = None
    action_log = []
    model_claim = None
    stop_reason = "step limit"

    def reject_action(action, reason):
        nonlocal consecutive_rejections, stop_reason
        consecutive_rejections += 1
        print(f"Rejected ({consecutive_rejections}/{MAX_CONSECUTIVE_REJECTIONS}): {reason}")
        event = {
            "type": "action",
            "action": action.get("action"),
            "status": "rejected",
            "reason": reason,
        }
        if action.get("path") is not None:
            event["path"] = action["path"]
        action_log.append(event)
        messages.append({"role": "assistant", "content": json.dumps(action)})
        messages.append({"role": "user", "content": f"Result: REJECTED: {reason}"})
        if consecutive_rejections >= MAX_CONSECUTIVE_REJECTIONS:
            print(f"Stopping: reached {MAX_CONSECUTIVE_REJECTIONS} consecutive rejected actions.")
            stop_reason = "consecutive rejection limit"
            return True
        return False

    for step in range(1, MAX_STEPS + 1):
        print(f"\n=== Step {step}/{MAX_STEPS} ===")

        stop_for_retry_limit = False
        while True:
            try:
                raw = ask_model(model, messages)
            except Exception as e:
                print(f"Model request failed; stopping: {e}")
                stop_reason = "model request failed"
                stop_for_retry_limit = True
                break
            action = parse_action(raw)
            correction = None
            if not isinstance(action, dict):
                correction = "Response must be one valid JSON action object."
            elif action.get("action") not in VALID_ACTIONS:
                correction = f"Unknown action '{action.get('action')}'."

            if correction is None:
                break

            if (consecutive_retries >= MAX_CORRECTIVE_RETRIES_CONSECUTIVE
                    or corrective_retries >= MAX_CORRECTIVE_RETRIES_SESSION):
                print(
                    "Corrective retry limit reached "
                    f"({consecutive_retries} consecutive, {corrective_retries} this session). Stopping."
                )
                stop_for_retry_limit = True
                break

            corrective_retries += 1
            consecutive_retries += 1
            action_log.append({"type": "retry", "reason": correction})
            print(
                f"Corrective retry {corrective_retries}/{MAX_CORRECTIVE_RETRIES_SESSION} "
                f"({consecutive_retries}/{MAX_CORRECTIVE_RETRIES_CONSECUTIVE} consecutive): {correction}"
            )
            messages.append({"role": "assistant", "content": raw})
            messages.append({
                "role": "user",
                "content": (
                    f"{correction} Do not execute that response. Try again with ONLY one JSON action object.\n"
                    f"{ACTION_EXAMPLES}"
                )
            })

        if stop_for_retry_limit:
            if stop_reason == "step limit":
                stop_reason = "corrective retry limit"
            break

        action_type = action.get("action")
        consecutive_retries = 0

        if action_type == "done":
            model_claim = action.get("summary", "Task complete.")
            print(f"\n✅ Done: {model_claim}")
            action_log.append({"type": "model_claim", "claim": model_claim})
            stop_reason = "model said done"
            break

        action_signature = json.dumps(action, sort_keys=True, separators=(",", ":"))
        if action_signature == last_action_signature:
            if reject_action(action, "same action with the same arguments was repeated back to back."):
                break
            continue
        last_action_signature = action_signature

        if action_type in ("write_file", "insert_line", "replace_line"):
            path = action.get("path", "")
            if action_type == "write_file":
                error = validate_new_file_target(path)
            else:
                error = validate_working_path(path)
            if error:
                if reject_action(action, error):
                    break
                continue

        run_type, run_action = action_type, action
        if action_type == "insert_line":
            new_text, error = build_insert(action)
            if error:
                if reject_action(action, error):
                    break
                continue
            error = write_change_rejection(action["path"], new_text)
            if error:
                show_diff(action["path"], new_text)
                if reject_action(action, error):
                    break
                continue
            print(f"Model proposes: insert a line at line {action.get('line_number')}")
            run_type = "write_file"
            run_action = {"action": "write_file", "path": action["path"], "content": new_text}
        elif action_type == "replace_line":
            new_text, error = build_replace(action)
            if error:
                if reject_action(action, error):
                    break
                continue
            error = write_change_rejection(action["path"], new_text)
            if error:
                show_diff(action["path"], new_text)
                if reject_action(action, error):
                    break
                continue
            print(f"Model proposes: replace line {action.get('line_number')}")
            run_type = "write_file"
            run_action = {"action": "write_file", "path": action["path"], "content": new_text}

        risk = classify_risk(run_type, run_action)

        decision = confirm_action(run_type, run_action, risk)
        if decision == "revise":
            if human_revision_requests >= MAX_HUMAN_REVISION_REQUESTS:
                print(
                    "Stopping: reached "
                    f"{MAX_HUMAN_REVISION_REQUESTS} human revision requests."
                )
                stop_reason = "human revision limit"
                break

            reason = input("Why should the model revise this action? (optional): ").strip()
            if not reason:
                reason = "The proposed action was rejected. Propose a corrected action."
            human_revision_requests += 1
            event = {
                "type": "action",
                "action": action_type,
                "status": "revision_requested",
                "reason": reason,
            }
            if action.get("path") is not None:
                event["path"] = action["path"]
            if action.get("command") is not None:
                event["command"] = action["command"]
            action_log.append(event)
            messages.append({"role": "assistant", "content": json.dumps(action)})
            messages.append({
                "role": "user",
                "content": (
                    "The owner rejected the proposed action before execution. "
                    f"Reason: {reason} No part of that action was performed. "
                    "Propose a corrected action as one valid JSON object. "
                    "Do not claim the task is complete unless it is actually complete."
                ),
            })
            print(
                f"Revision requested ({human_revision_requests}/"
                f"{MAX_HUMAN_REVISION_REQUESTS}); the revised action will need approval."
            )
            continue

        if decision not in (True, "approve"):
            print("Action cancelled by user. Stopping task.")
            stop_reason = "user cancelled action"
            event = {"type": "action", "action": action_type, "status": "cancelled"}
            if action.get("path") is not None:
                event["path"] = action["path"]
            if action.get("command") is not None:
                event["command"] = action["command"]
            action_log.append(event)
            break

        event = {"type": "action", "action": action_type, "status": "executed"}
        if action.get("path") is not None:
            event["path"] = action["path"]
        if action.get("command") is not None:
            event["command"] = action["command"]
        result = execute_action(
            run_type,
            run_action,
            allow_existing=action_type in ("insert_line", "replace_line"),
            action_event=event,
        )
        print(f"Result: {result}")
        action_log.append(event)
        consecutive_rejections = 0

        messages.append({"role": "assistant", "content": json.dumps(action)})
        messages.append({"role": "user", "content": f"Result: {result}"})

    else:
        print(f"\nReached max steps ({MAX_STEPS}) without completion.")
        stop_reason = "step limit"

    after_files = snapshot_files()
    print_session_summary(
        before_files, after_files, action_log, corrective_retries, stop_reason, model_claim
    )


def main():
    print("smallOps — supervised small-model agent loop\n")

    if len(sys.argv) >= 2 and not sys.argv[1].startswith("--"):
        model = sys.argv[1]
        task_start_idx = 2
    else:
        model = get_installed_model()
        task_start_idx = 1

    show_model_profile(model)

    if len(sys.argv) > task_start_idx:
        task = " ".join(sys.argv[task_start_idx:])
    else:
        task = input("What would you like smallOps to do? ")

    run_task(model, task)


if __name__ == "__main__":
    main()
