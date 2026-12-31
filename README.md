# smallOps

smallOps is a local-first coding agent harness for asking a small language model to make focused changes in a working folder. It runs the control loop in Python and talks to a local [Ollama](https://ollama.com/) server. The model proposes one JSON action at a time; smallOps shows the proposed change and asks you before it executes the action.

smallOps is an experiment in supervised local coding. It does not make a small model dependable, and the confirmation prompt is not a substitute for reviewing changes or keeping backups.

## What it does

For each turn, smallOps sends the task and conversation history to Ollama, parses the model's JSON response, validates the requested action, displays the relevant details or a file diff, and waits for your approval. It then executes the approved action and returns the actual result to the model. The loop ends when the model says it is done, reaches the step limit, or repeated invalid or rejected actions cause a stop.

Supported actions:

| Action | What it does |
| --- | --- |
| `read_file` | Reads a file and displays numbered lines. |
| `list_dir` | Lists entries in a directory. |
| `write_file` | Creates a new file. It refuses to overwrite an existing path. |
| `insert_line` | Inserts text at a specified line in an existing file. |
| `replace_line` | Replaces one existing line. The preview shows the old and proposed text. |
| `run_command` | Runs a shell command in the current working directory and returns captured output. |
| `done` | Ends the task with the model's summary, shown separately from the factual session summary. |

File writes and edits show a unified diff before approval. Exact no-ops and whitespace-only rewrites are rejected with truthful messages. Repeated identical actions and repeated rejected actions are bounded. A leading `python` in a command is mapped to `python3`.

## Requirements

- Linux, macOS, or Windows with a terminal. The project is developed and benchmarked on Linux; shell commands suggested by a model may need adjustment on other operating systems.
- Python 3 available as `python3` (the agent and benchmark use only the Python standard library; no `pip install` is required).
- [Ollama](https://ollama.com/download) installed and running locally. smallOps calls the Ollama API at `http://localhost:11434`.
- At least one model downloaded into Ollama. A small coding model is a reasonable starting point; for example, `qwen2.5-coder:1.5b`.
- Enough memory and disk space for the model you choose. Model sizes and runtime speed vary; CPU-only systems may respond slowly.

The repository does not bundle Python, Ollama, or model weights.

## Installation

### 1. Install Python and Ollama

Install Python 3 and Git using your operating system's package manager if they are not already available. Confirm Python is callable:

```bash
python3 --version
git --version
```

For Linux, Ollama's official installer is:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Review the installer and use Ollama's official [Linux installation guide](https://docs.ollama.com/linux) if you need a manual or customized setup. On macOS and Windows, use the installers on [ollama.com/download](https://ollama.com/download). Installation and service startup differ by platform.

### 2. Start Ollama and download a model

On Linux, the installer may start the Ollama service for you. First check whether it is already available:

```bash
ollama list
```

If the server is not running, start it in a separate terminal and leave that terminal open:

```bash
ollama serve
```

Download one model if the list is empty or does not include your chosen model:

```bash
ollama pull qwen2.5-coder:1.5b
ollama list
```

The model name passed to smallOps must match an installed model name. The example model is listed in Ollama's [model library](https://ollama.com/library/qwen2.5-coder:1.5b). You can use another installed model; smallOps does not download models automatically.

### 3. Get smallOps

Clone the repository and enter it:

```bash
git clone https://github.com/sengoraku/smallOps.git
cd smallOps
```

There are no Python package installation steps. You can check that the program parses with:

```bash
python3 -m py_compile python/main.py
```

## Run a task

**Run smallOps from a disposable working folder, not from a folder containing important files.** The program treats the terminal's current directory as the task workspace.

For a first smoke test:

```bash
mkdir -p ~/smallops-sandbox
cd ~/smallops-sandbox
python3 ~/Documents/smallOps/python/main.py qwen2.5-coder:1.5b "Create greet.py with one line that prints hello."
```

Adjust the path to `main.py` if you cloned the repository somewhere else. You can also run the program from the repository root, but then the repository becomes the model's working folder.

To let smallOps choose the first model returned by Ollama, omit the model name:

```bash
python3 /path/to/smallOps/python/main.py "Create greet.py with one line that prints hello."
```

Or run it without a task argument and type the task when prompted:

```bash
python3 /path/to/smallOps/python/main.py qwen2.5-coder:1.5b
```

When an action is proposed, inspect its type, path or command, risk label, and diff. Enter `y` at `Proceed? [y/N]:` to approve it. Press Enter or enter any other response to reject it; the default is no. Approval is requested for each action, not just once per task. After the session, check the factual summary of files changed and commands run. For the smoke test, verify the created file yourself:

```bash
python3 greet.py
```

Expected output is `hello`.

## Safety model and limitations

smallOps is supervised, not sandboxed.

- **You approve each action.** The model cannot approve its own proposals. Read the displayed command or diff before entering `y`. At the prompt, `r` asks the model for a revised proposal; you must still approve the new proposal. You can enter a short reason for the revision. Enter or any other response cancels the task. Revision requests are capped at two per session.
- **Approval does not make an action safe.** `run_command` uses the shell with your account's permissions. An approved command can affect files outside the project or perform other system changes. Do not approve commands you do not understand.
- **File path checks are limited.** File creation and line edits are checked to keep their resolved paths inside the current working folder. This is not operating-system isolation. Review paths and use a disposable folder for experiments.
- **Risk labels are heuristics.** The program uses fixed rules, including sensitive-path checks and diff size. A low or medium label is not a guarantee that a change is harmless.
- **The model can be wrong.** It may return malformed JSON, invent an action, misunderstand the task, make a bad edit, or claim success when the result is incomplete. The loop has a 10-step limit and retry/rejection caps, but those caps do not establish correctness.
- **Commands have limits.** Each shell command has a 30-second timeout and captured output is truncated to 2,000 characters. A command may still have side effects before it times out.
- **Local inference can be slow or fail.** Response time depends on the model, hardware, memory pressure, and Ollama. A failed Ollama request is an infrastructure failure, not evidence that the model completed or failed the task.
- **No automatic test execution.** smallOps returns command output but does not independently decide whether a project change is correct. Ask it to run a test or run the test yourself and inspect the result.
- **Model choice matters.** Smaller models may struggle with multi-file work, long context, or ambiguous requests. Give narrow tasks, state exact filenames and expected behavior, and verify the result.

The factual end-of-session summary is based on observed file hashes and action results. The model's own final claim is displayed separately; read both.

## Tests

Run the Python unit tests from the repository root:

```bash
python3 -m unittest discover -s tests -v
```

The scripted fake-model harness test runs without Ollama and uses a temporary directory:

```bash
python3 bench/test_fake_model.py
```

These checks do not show how a real Ollama model will behave on your hardware. The benchmark and smoke test are separate from the unit tests.

## Benchmark

The benchmark runner is under `bench/` and is separate from the shipped interactive approval flow. It feeds approval responses automatically so it can measure model behavior consistently. **Benchmark runs do not measure whether a human would reject a bad action.**

The frozen benchmark has six tasks and four models:

- `deepseek-coder:1.3b`
- `qwen2.5-coder:1.5b`
- `qwen2.5:1.5b`
- `llama3.2:1b`

The tasks check a line insertion, exact file copy, a planted bug fix, cleanup of named junk files, a two-file coding task, and a one-blank-line edit. Each model/task cell has three repetitions and a 900-second per-run timeout. Results, transcripts, final files, hashes, and metrics are kept in `bench/results/`. Infrastructure failures and retries are retained as separate attempts.

The checked-in comparison contains 72 planned cells for each version. The report uses the last non-infrastructure attempt per cell and excludes infrastructure-only cells from pass-rate denominators: baseline 6 passes among 40 evaluable cells, and after 2 among 36. It records 27 baseline and 26 after false-success cells. The runs had substantial Ollama infrastructure failures, the earlier baseline numbers came from a different laptop, and three repetitions are not enough to make broad statistical claims. Read the methodology and limitations in the [offline benchmark report](bench/results/report.html) before interpreting these numbers.

To run a **fresh** benchmark without appending to the checked-in results, copy the runner to a new temporary directory. The runner writes results beside itself and resumes cells already present in that results folder:

```bash
mkdir -p /tmp/smallops-bench/bench
cp bench/run_bench.py /tmp/smallops-bench/bench/
python3 /tmp/smallops-bench/bench/run_bench.py after \
  --code-dir "$PWD/python" \
  --repetitions 3 \
  --timeout 900
```

The command above runs all four default models and six tasks. It can take a long time; each run can last up to 15 minutes, and local inference speed varies. Make sure Ollama is available and the four models are installed first. The fresh results will be under `/tmp/smallops-bench/bench/results/`. To benchmark a different code version as `before`, use `--code-dir /path/to/that/version/python` and label the run `before`.

## Troubleshooting

**`Could not connect to Ollama`** — Check that Ollama is installed and running, then try `ollama list`. On Linux, start the service with `ollama serve` if necessary.

**`No Ollama models found`** — Download a model with `ollama pull qwen2.5-coder:1.5b`, or pass a different installed model name.

**`model not found`** — Compare the spelling in the command with `ollama list`. The model must be installed locally.

**The model takes a long time or stops early** — Local CPU inference may be slow. A task is limited to 10 action steps, model requests have a 180-second request timeout with retries, and shell commands have a 30-second timeout. Try a smaller or more focused task and inspect the transcript printed in the terminal.

**A file write is refused** — `write_file` only creates new files. For an existing file, ask for a focused `insert_line` or `replace_line` action. Writes outside the working folder are rejected.

**A change is refused as a no-op** — The proposed content is identical or differs only in whitespace. Clarify the exact change if you expected a real edit.

## Project layout

```text
python/main.py                 Interactive supervised agent
tests/                         Unit tests for action handling
bench/run_bench.py             Benchmark-only runner
bench/test_fake_model.py       Scripted harness test
bench/results/summary.csv      Per-attempt benchmark metrics
bench/results/runs/            Transcripts and per-run artifacts
bench/results/report.html      Offline benchmark report
```

## License

See [LICENSE](LICENSE).
