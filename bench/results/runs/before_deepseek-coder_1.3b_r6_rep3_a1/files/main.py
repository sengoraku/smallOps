import os
import re
import sys
import json
import time
import difflib
import subprocess
import urllib.request

OLLAMA_URL = "http://localhost:11434"
MAX_STEPS = 10
MAX_JSON_RETRIES = 3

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
COSMETIC_KEYWORDS = ["semicolon", "formatting", "whitespace", "indent", "trailing", "import order"]
LOGIC_KEYWORDS = ["if ", "else", "for ", "while ", "function", "def ", "return", "class "]

SYSTEM_PROMPT = """You are a careful coding assistant that works in small, confirmed steps.

You can only respond with ONE JSON object per turn, in exactly this format:
{"action": "read_file", "path": "example.py"}
{"action": "insert_line", "path": "example.py", "line_number": 1, "content": "a new line"}
{"action": "write_file", "path": "example.py", "content": "..."}
{"action": "list_dir", "path": "."}
{"action": "run_command", "command": "..."}
{"action": "done", "summary": "what you accomplished"}

Rules:
- Only output the JSON object. No explanation, no markdown fences, no extra text.
- read_file shows each line as "N| text". The "N| " is not part of the file; never put it in content.
- To add a line to an existing file use insert_line. The new line goes BEFORE line_number; use the last line number + 1 to add at the end.
- Use write_file to create new files.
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
        content = details.get("content", "").lower()
        if any(word in content for word in LOGIC_KEYWORDS):
            return "medium"
        if any(word in content for word in COSMETIC_KEYWORDS):
            return "low"
        return "medium"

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

    answer = input("Proceed? [y/N]: ").strip().lower()
    return answer == "y"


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


def execute_action(action_type, details):
    try:
        if action_type == "read_file":
            with open(details["path"], "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
            return number_lines(text)[:2000]

        elif action_type == "write_file":
            path = details["path"]
            try:
                with open(path, "r", encoding="utf-8") as f:
                    before = f.read()
            except FileNotFoundError:
                before = None

            with open(path, "w", encoding="utf-8") as f:
                f.write(details["content"])

            with open(path, "r", encoding="utf-8") as f:
                after = f.read()

            if before == after:
                return f"NOTHING CHANGED: '{path}' already contained exactly this content."
            if before is not None and same_code(before, after):
                return (f"NO REAL CHANGE: '{path}' has the same code as before; only "
                        "trailing whitespace or the final newline differs. The task is not done by this action.")
            return f"Wrote '{path}' (checked by re-reading the file)."

        elif action_type == "list_dir":
            return os.listdir(details.get("path", "."))

        elif action_type == "run_command":
            result = subprocess.run(
                details["command"], shell=True, capture_output=True, text=True, timeout=30
            )
            return (result.stdout or result.stderr)[:2000]

        else:
            return f"Unknown action type: {action_type}"

    except Exception as e:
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
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Task: {task_description}"}
    ]

    for step in range(1, MAX_STEPS + 1):
        print(f"\n=== Step {step}/{MAX_STEPS} ===")

        action = None
        for attempt in range(1, MAX_JSON_RETRIES + 1):
            raw = ask_model(model, messages)
            action = parse_action(raw)
            if action is not None:
                break
            print(f"Model returned invalid JSON (attempt {attempt}/{MAX_JSON_RETRIES}). Retrying...")
            messages.append({"role": "assistant", "content": raw})
            messages.append({
                "role": "user",
                "content": "That wasn't valid JSON. Respond with ONLY one JSON action object, nothing else."
            })

        if action is None:
            print("Model failed to produce valid JSON after retries. Stopping.")
            break

        action_type = action.get("action")

        if action_type == "done":
            print(f"\n✅ Done: {action.get('summary', 'Task complete.')}")
            break

        if action_type not in ("read_file", "write_file", "insert_line", "list_dir", "run_command"):
            print(f"Unknown action type '{action_type}' from model. Stopping.")
            break

        run_type, run_action = action_type, action
        if action_type == "insert_line":
            new_text, error = build_insert(action)
            if error:
                print(f"Skipped: {error}")
                messages.append({"role": "assistant", "content": json.dumps(action)})
                messages.append({"role": "user", "content": f"Result: REJECTED: {error}"})
                continue
            print(f"Model proposes: insert a line at line {action.get('line_number')}")
            run_type = "write_file"
            run_action = {"action": "write_file", "path": action["path"], "content": new_text}

        risk = classify_risk(run_type, run_action)

        if not confirm_action(run_type, run_action, risk):
            print("Action cancelled by user. Stopping task.")
            break

        result = execute_action(run_type, run_action)
        print(f"Result: {result}")

        messages.append({"role": "assistant", "content": json.dumps(action)})
        messages.append({"role": "user", "content": f"Result: {result}"})

    else:
        print(f"\nReached max steps ({MAX_STEPS}) without completion.")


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