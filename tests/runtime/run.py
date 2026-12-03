#!/usr/bin/env python3
"""Opt-in QEMU TUI validation; never invoked by ordinary pytest collection."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from runtime.cases import CASES
from runtime.core import Blocked, QemuRun, json_write


def report(directory, results):
    counts = Counter(result["status"] for result in results)
    json_write(directory / "results.json", {"counts": dict(counts), "cases": results})
    lines = ["# TUI Runtime Results", "", "Scope: opt-in automated terminal integration.",
             "Human-approved screenshot baseline: unavailable. Hardware: not tested.",
             "Resize: explicit guest TTY ioctl, not automatic host resize propagation.", "",
             "| Case | Priority | Result | Detail |", "| --- | --- | --- | --- |"]
    for result in results:
        detail = result.get("reason", result["title"]).replace("|", "\\|").replace("\n", " ")
        lines.append(f'| {result["id"]} | {result["priority"]} | {result["status"]} | {detail[:500]} |')
    lines += ["", "Counts: " + json.dumps(dict(counts), sort_keys=True), ""]
    (directory / "report.md").write_text("\n".join(lines))


def main():
    from runtime import tmux_cases  # noqa: F401
    from runtime import combination_cases  # noqa: F401
    from runtime import stress_cases  # noqa: F401
    for package in ("mc",):
        path = ROOT / "packages" / package / "tests" / "tui.py"
        spec = importlib.util.spec_from_file_location(f"{package}_tui_cases", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", choices=("qemu-virt-riscv64", "qemu-virt-aarch64"), default="qemu-virt-riscv64")
    parser.add_argument("--case", action="append", choices=tuple(CASES))
    parser.add_argument("--priority", action="append", choices=("P0", "P1", "P2"))
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--fault-probe", action="store_true", help="also verify deliberate null-fault process isolation")
    parser.add_argument("--input-probe", action="store_true", help="also record raw ncurses input decoding")
    parser.add_argument("--run-id")
    args = parser.parse_args()
    candidates = [CASES[identifier] for identifier in dict.fromkeys(args.case)] if args.case else CASES.values()
    selected = [entry for entry in candidates if (not args.case or entry.id in args.case)
                and (not args.priority or entry.priority in args.priority)]
    if args.list:
        for entry in selected:
            print(entry.id, entry.priority, "READY" if entry.execute else "NOT_IMPLEMENTED", entry.title)
        return 0
    run = QemuRun(args.machine, run_id=args.run_id)
    results = []
    for entry in selected:
        results.append({"id": entry.id, "priority": entry.priority, "title": entry.title,
                        "status": "NOT_RUN" if entry.execute else "NOT_IMPLEMENTED"})
    try:
        with run:
            print(f"preflight: PASS evidence={run.directory}", flush=True)
            if args.fault_probe:
                run.fault_probe()
                print("fatal user fault isolation: PASS", flush=True)
            if args.input_probe:
                run.input_probe()
                print("ncurses input probe: PASS", flush=True)
            if args.preflight:
                json_write(run.directory / "preflight-result.json", {"status": "PASS"})
                return 0
            for entry, result in zip(selected, results):
                if entry.execute is None:
                    continue
                start = time.monotonic()
                run.console.event("case-start", id=entry.id)
                try:
                    entry.execute(run)
                    result["status"] = "PASS"
                    run.console.checkpoint(entry.id + "-pass")
                except Blocked as exc:
                    result.update(status="BLOCKED", reason=str(exc))
                except Exception as exc:
                    result.update(status="FAIL" if isinstance(exc, AssertionError) else "ERROR", reason=str(exc))
                    (run.directory / (entry.id + "-traceback.txt")).write_text(traceback.format_exc())
                    run.console.checkpoint(entry.id + "-first-failure")
                    break
                finally:
                    result["seconds"] = round(time.monotonic() - start, 3)
                    run.console.event("case-result", **result)
                    report(run.directory, results)
                    print(f'{entry.id}: {result["status"]} {result.get("reason", "")}', flush=True)
    except Exception as exc:
        run.directory.mkdir(parents=True, exist_ok=True)
        (run.directory / "runner-error.txt").write_text(traceback.format_exc())
        print(f"runner: ERROR {exc}; evidence={run.directory}", file=sys.stderr)
        return 2
    finally:
        if run.directory.exists():
            report(run.directory, results)
    return 0 if all(result["status"] == "PASS" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
