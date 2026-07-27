"""Throughput benchmark.

Generates clean feeds at increasing row counts, processes each through
the full gate (schema, control totals, duplicates with ledger writes,
outliers, file moves, verdict writing) several times with a fresh ledger
per run, and records wall-clock percentiles, throughput, and peak RSS of
the gate process. Results land in benchmark/results/throughput.json.

Note the gate makes four chunked passes over each file by design (one
per check); the measured rows/second is end-to-end, not per-pass.

Usage:
    python benchmark/run_benchmark.py --sizes 100000 1000000 3000000 --runs 3
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def bench_size(rows: int, runs: int, workdir: Path) -> dict:
    src = workdir / f"feed_{rows}.csv"
    gen = subprocess.run(
        [sys.executable, str(REPO_ROOT / "data" / "generator.py"),
         "--rows", str(rows), "--out", str(src), "--seed", "7"],
        capture_output=True, text=True,
    )
    if gen.returncode != 0:
        raise RuntimeError(gen.stderr[-400:])
    size_mb = src.stat().st_size / (1024 * 1024)

    timings = []
    peak_rss_mb = 0.0
    for i in range(runs):
        rundir = workdir / f"run_{rows}_{i}"
        inbox = rundir / "inbox"
        inbox.mkdir(parents=True)
        shutil.copy(src, inbox / "feed.csv")
        shutil.copy(str(src) + ".manifest.json",
                    inbox / "feed.csv.manifest.json")
        # Peak RSS must be measured on the GATE PROCESS ALONE. The first
        # version of this benchmark used RUSAGE_CHILDREN, which lumps the
        # data generator (which holds the whole feed in memory) together
        # with the gate, and pointed a memory investigation at the wrong
        # process entirely. The gate child reports its own RUSAGE_SELF
        # high-water mark at exit.
        rss_file = rundir / "gate_rss_kb"
        runner = (
            "import atexit, resource, runpy, sys\n"
            f"out = {str(rss_file)!r}\n"
            "atexit.register(lambda: open(out, 'w').write(\n"
            "    str(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))\n"
            "sys.argv = ['fqgate'] + sys.argv[1:]\n"
            "runpy.run_module('fqgate.cli', run_name='__main__')\n"
        )
        t0 = time.perf_counter()
        run = subprocess.run(
            [sys.executable, "-c", runner, "process",
             "--inbox", str(inbox),
             "--accepted", str(rundir / "ok"),
             "--quarantine", str(rundir / "bad"),
             "--ledger", str(rundir / "ledger.db")],
            capture_output=True, text=True,
        )
        timings.append(time.perf_counter() - t0)
        if rss_file.exists():
            peak_rss_mb = max(peak_rss_mb, int(rss_file.read_text()) / 1024)
        if run.returncode != 0:
            raise RuntimeError(run.stderr[-400:])
        if not (rundir / "ok" / "feed.csv").exists():
            raise RuntimeError("clean benchmark feed was not accepted")
        shutil.rmtree(rundir)

    return {
        "rows": rows,
        "file_mb": round(size_mb, 1),
        "runs": runs,
        "p50_seconds": round(percentile(timings, 50), 3),
        "p95_seconds": round(percentile(timings, 95), 3),
        "p99_seconds": round(percentile(timings, 99), 3),
        "mean_rows_per_second": round(rows / statistics.mean(timings)),
        "mean_mb_per_second": round(size_mb / statistics.mean(timings), 1),
        "peak_child_rss_mb": round(peak_rss_mb, 1),
        "all_timings_seconds": [round(t, 3) for t in timings],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", nargs="+", type=int,
                    default=[100_000, 1_000_000, 3_000_000])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default=str(REPO_ROOT / "benchmark" / "results" / "throughput.json"))
    args = ap.parse_args()

    env = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": __import__("os").cpu_count(),
        "note": "end-to-end gate run: hash, manifest, 4 chunked check passes, "
                "ledger writes, file moves, verdict writes; fresh ledger per run",
    }
    results = []
    with tempfile.TemporaryDirectory() as td:
        for size in args.sizes:
            print(f"benchmarking {size} rows...", flush=True)
            results.append(bench_size(size, args.runs, Path(td)))
            print(json.dumps(results[-1], indent=2), flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"environment": env, "results": results}, indent=2) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
