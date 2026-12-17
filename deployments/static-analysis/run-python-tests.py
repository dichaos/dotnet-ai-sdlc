#!/usr/bin/env python3
"""Runs Python unittest suites with DeprecationWarning as error and emits `unittest-results.json`.

Allows `collate-report.py` to render exact Python test counts, durations, and failure details
inside the unified HTML Release Gate Report.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import unittest
import warnings
from pathlib import Path
from typing import Any, Dict, List


class JsonTrackingTestResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._starts: Dict[str, float] = {}
        self.cases: List[Dict[str, Any]] = []

    def startTest(self, test: unittest.TestCase) -> None:
        self._starts[test.id()] = time.perf_counter()
        super().startTest(test)

    def _record(self, test: unittest.TestCase, status: str, detail: str = "") -> None:
        started = self._starts.get(test.id(), time.perf_counter())
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        entry: Dict[str, Any] = {"id": test.id(), "status": status, "duration_ms": duration_ms}
        if detail:
            entry["detail"] = detail[:500]
        self.cases.append(entry)

    def addSuccess(self, test: unittest.TestCase) -> None:
        self._record(test, "PASS")
        super().addSuccess(test)

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        self._record(test, "FAIL", str(err[1]))
        super().addFailure(test, err)

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        self._record(test, "ERROR", str(err[1]))
        super().addError(test, err)

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        self._record(test, "SKIP", reason)
        super().addSkip(test, reason)


def run_python_tests(tests_dir: Path, output_path: Path, pattern: str = "test*.py") -> Dict[str, Any]:
    warnings.simplefilter("error", DeprecationWarning)
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(tests_dir), pattern=pattern)

    start = time.perf_counter()
    runner = unittest.TextTestRunner(verbosity=2, resultclass=JsonTrackingTestResult)
    result: JsonTrackingTestResult = runner.run(suite)  # type: ignore[assignment]
    elapsed = round(time.perf_counter() - start, 3)

    total = result.testsRun
    failed = len(result.failures)
    errors = len(result.errors)
    skipped = len(result.skipped)
    passed = max(0, total - failed - errors - skipped)

    summary: Dict[str, Any] = {
        "total": total,
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "skipped": skipped,
        "duration_seconds": elapsed,
        "ok": result.wasSuccessful() and total > 0,
        "cases": result.cases,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Python unittest suite and emit unittest-results.json")
    parser.add_argument("--tests-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pattern", default="test*.py")
    args = parser.parse_args()

    summary = run_python_tests(args.tests_dir, args.output, pattern=args.pattern)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
