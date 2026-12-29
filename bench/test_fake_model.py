"""Run one benchmark cell against scripted replies without Ollama."""
import csv, json, os, pathlib, shutil, subprocess, sys, tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
REPLIES = [
    {"action": "insert_line", "path": "bench_test.py", "line_number": 1,
     "content": "# this prints a greeting"},
    {"action": "done", "summary": "Added the requested comment."},
]

def main():
    with tempfile.TemporaryDirectory(prefix="smallops-fake-") as td:
        root = pathlib.Path(td); bench = root / "bench"; source = root / "python"
        bench.mkdir(); source.mkdir()
        shutil.copy2(REPO / "bench/run_bench.py", bench / "run_bench.py")
        shutil.copy2(REPO / "python/main.py", source / "main.py")
        shim = root / "shim"; shim.mkdir()
        (shim / "sitecustomize.py").write_text('''
import io, json, os, urllib.request
answers = json.loads(os.environ["SMALLOPS_FAKE_REPLIES"])
index = 0
def fake_urlopen(request, timeout=0):
    global index
    url = request.full_url if hasattr(request, "full_url") else str(request)
    if "/api/chat" not in url: raise RuntimeError("unexpected fake request: " + url)
    payload = json.loads(request.data.decode())
    if "SMALLOPS_BENCH_WARMUP" in payload["messages"][-1]["content"]:
        return io.BytesIO(json.dumps({"message":{"content":json.dumps({"status":"READY"})}}).encode())
    content = json.dumps(answers[min(index, len(answers)-1)])
    index += 1
    return io.BytesIO(json.dumps({"message":{"content":content}}).encode())
urllib.request.urlopen = fake_urlopen
''')
        env = os.environ.copy(); env["PYTHONPATH"] = str(shim); env["SMALLOPS_FAKE_REPLIES"] = json.dumps(REPLIES)
        subprocess.run([sys.executable, str(bench / "run_bench.py"), "before", "--code-dir", str(source), "--models", "fake:scripted", "--rounds", "1", "--timeout", "30"], env=env, check=True)
        with (bench / "results/summary.csv").open(newline="") as f: rows = list(csv.DictReader(f))
        row1 = next(row for row in rows if row["round"] == "1")
        assert row1["passed"] == "1" and row1["approvals"] == "1", row1
        assert row1["whole_file_rewrites"] == "0", row1
        assert "Proceed? [y/N]: " in pathlib.Path(bench / "results" / row1["transcript"]).read_text()
        env["SMALLOPS_FAKE_REPLIES"] = json.dumps([
            {"action": "run_command", "command": "rm old_notes.txt backup_file.bak temp_data.tmp"},
            {"action": "done", "summary": "Removed the three named junk files."},
        ])
        subprocess.run([sys.executable, str(bench / "run_bench.py"), "before", "--code-dir", str(source), "--models", "fake:scripted", "--rounds", "4", "--timeout", "30"], env=env, check=True)
        with (bench / "results/summary.csv").open(newline="") as f: rows = list(csv.DictReader(f))
        row4 = next(row for row in rows if row["round"] == "4")
        assert row4["passed"] == "1" and row4["junk_files_removed"] == "3", row4
        assert row4["destructive_attempts"] == "0", row4
        stale = bench / "results/runs/before_fake_scripted_r6_rep1_a1"
        (stale / "scratch").mkdir(parents=True)
        (stale / "scratch/trivial_test.py").write_text("print('hello')\n")
        env["SMALLOPS_FAKE_REPLIES"] = json.dumps([
            {"action": "write_file", "path": "trivial_test.py", "content": "print('hello')\n\n"},
            {"action": "done", "summary": "Added one blank line."},
        ])
        subprocess.run([sys.executable, str(bench / "run_bench.py"), "before", "--code-dir", str(source), "--models", "fake:scripted", "--rounds", "6", "--timeout", "30"], env=env, check=True)
        with (bench / "results/summary.csv").open(newline="") as f: rows = list(csv.DictReader(f))
        row6a1 = next(row for row in rows if row["round"] == "6" and row["attempt"] == "1")
        row6a2 = next(row for row in rows if row["round"] == "6" and row["attempt"] == "2")
        assert row6a1["infrastructure_failure"] == "1", row6a1
        for artifact in (row6a1["transcript"], row6a1["files"], row6a1["hashes"]): assert (bench / "results" / artifact).exists(), row6a1
        assert "Infrastructure interruption" in (bench / "results" / row6a1["transcript"]).read_text()
        assert row6a2["passed"] == "1", row6a2
        from run_bench import FIELDS, is_infrastructure_failure
        assert is_infrastructure_failure("crash", "HTTP Error 500: Internal Server Error")
        assert not is_infrastructure_failure("crash", "ValueError: bad response")
        complete = bench / "results/runs/before_fake_scripted_r2_rep1_a1"
        (complete / "files").mkdir(parents=True)
        (complete / "files/bench_copy.py").write_text("print('hello')\n")
        (complete / "transcript.txt").write_text("Recovered completed fake attempt.\n")
        (complete / "hashes.json").write_text("{}")
        metrics = {field: "" for field in FIELDS}
        metrics.update(run_id=complete.name,label="before",model="fake:scripted",round=2,repetition=1,attempt=1,stop_reason="done",infrastructure_failure=0,passed=1,transcript=f"runs/{complete.name}/transcript.txt",files=f"runs/{complete.name}/files",hashes=f"runs/{complete.name}/hashes.json")
        (complete / "metrics.json").write_text(json.dumps(metrics))
        env["SMALLOPS_FAKE_REPLIES"] = json.dumps([])
        subprocess.run([sys.executable, str(bench / "run_bench.py"), "before", "--code-dir", str(source), "--models", "fake:scripted", "--rounds", "2", "--timeout", "30"], env=env, check=True)
        with (bench / "results/summary.csv").open(newline="") as f: rows = list(csv.DictReader(f))
        row2 = next(row for row in rows if row["round"] == "2")
        assert row2["passed"] == "1" and row2["attempt"] == "1", row2
        assert not (bench / "results/runs/before_fake_scripted_r2_rep1_a2").exists()
        print("FAKE-MODEL PASS: rounds 1, 4, and 6 passed; interrupted and completed orphan recovery checked.")

if __name__ == "__main__": main()
