# smallOps project guide

## Purpose

smallOps is a local-first coding agent harness for small models served by Ollama. The model returns one JSON action at a time. The Python program validates the action, applies hard-coded risk rules, previews file changes, asks the owner to approve actions, and returns real tool output to the model.

The goal is to make model mistakes visible and bounded. Do not claim that the harness makes small models reliable.

## Current project state

- Main program: `python/main.py`.
- Work branch: `codex-work`.
- Latest pushed commit: `dbdbf41` (`smallOps: harden actions and add local benchmark report`).
- The implementation stages through Stage 13 are complete. Stage 14, README and release preparation, is next and has not started.
- Benchmark code and evidence are under `bench/`.
- The offline report is `bench/results/report.html`; its screenshot is `bench/results/report-screenshot.png`.

The last measured benchmark has 72 planned model/task/repetition cells per version and three repetitions per cell. The CSV contains 76 `before` attempts and 91 `after` attempts, including retained retries and infrastructure failures. Using one terminal non-infrastructure result per cell, the report records 6/40 passes before and 2/36 after, with 27 and 26 false-success cells respectively. The baseline figures cited in the report came from a different laptop. Do not present these results as proof of general model reliability.

## Product invariants

- The shipped program asks the owner to approve file writes and commands. Benchmark auto-approval is provided only by the separate runner in `bench/`.
- The model cannot choose the risk level; program rules classify it.
- File changes show a diff preview. Identical and whitespace-only changes are reported truthfully.
- `write_file` creates new files only. Existing files must be edited through supported line actions.
- Keep path traversal checks, action validation, retry limits, duplicate/no-op rejection, and factual session summaries intact.
- README documentation must say that actions require approval and that risk rules are limited heuristics.

## Collaboration and change rules

1. Work on `codex-work`; do not commit to `main`, force-push, or rewrite the `v1-benchmark` tag.
2. Make one focused change at a time. State the intended change briefly, implement it, report what changed and what was verified, then wait at stage checkpoints for the owner's `go` before starting the next stage.
3. Do not add dependencies without the owner's approval. The agent and benchmark use Python's standard library.
4. Do not run a long benchmark without the owner's approval. Estimate its duration first. Never delete Ollama models or touch unrelated repositories or extension work.
5. Keep all benchmark attempts, including retries and failures. Mark infrastructure failures separately from model outcomes. Do not silently rerun or replace an attempt.
6. Distinguish scripted fake-model checks from real Ollama runs. State exactly what was and was not verified; do not invent measurements.
7. Commit or push only when the owner explicitly asks. Never put credentials or tokens in project files, command output, or chat.
8. Avoid destructive commands such as `git reset --hard`, `git clean`, recursive deletion, or deleting tags and branches unless the owner explicitly authorizes the specific action.

## Implementation map

`python/main.py` currently supports `read_file`, `write_file`, `insert_line`, `replace_line`, `list_dir`, `run_command`, and `done`. It maps a leading `python` command to `python3`, rejects unknown actions with bounded corrective retries, blocks repeated identical actions and no-op edits, and ends after repeated rejections. Session summaries are derived from file hashes and the action log, not from model claims.

Risk classification includes diff-based checks for edits and sensitive paths. Treat it as a heuristic. Do not add automatic approval based on the risk score.

## Benchmark protocol

- Runner: `bench/run_bench.py`; scripted model: `bench/test_fake_model.py`.
- Models: `deepseek-coder:1.3b`, `qwen2.5-coder:1.5b`, `qwen2.5:1.5b`, and `llama3.2:1b`.
- Six frozen tasks are defined in the runner: insert a comment, exact copy, repair an addition bug, clean up named junk files, create and run a two-file counter example, and add one blank line.
- Each cell gets three repetitions and a 900-second per-run timeout. The runner records setup, model digests, transcripts, metrics, hashes, final files, and a hand-score sheet.
- Every action is approved automatically by the benchmark runner. Benchmark outcomes do not measure human rejection decisions.
- The report excludes infrastructure-only cells from pass-rate denominators and keeps attempt rows in the CSV. Consult `bench/results/summary.csv` and per-run files before making a claim.
- The before and after comparison is descriptive. Automated pass/fail is not the original hand-scoring rubric, and the baseline laptop differed from the after laptop.

Useful commands:

```sh
python3 -m py_compile python/main.py
python3 -m unittest discover -s tests -v
python3 bench/report.py
```

Run tests or benchmarks when the owner asks for verification or when the active stage requires them. Do not start a long real-model run without approval.

## Next stage

Stage 14 is README and release preparation. When the owner says `go`, update the README with the project purpose, usage, benchmark command, data-backed results, known limits, and approval behavior. Do not tag or push as part of that stage unless the owner explicitly asks.
