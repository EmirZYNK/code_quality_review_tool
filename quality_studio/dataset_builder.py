"""Collect human / AI code samples from folders into one labeled CSV (with a quality report).

Folder layout (the label is the folder name):

    dataset/human/t01_palindrome__ceren.py
    dataset/ai/t01_palindrome__claude.py

File name = <task>__<author>.py. Using the SAME tasks for every label lets compare.py run a
paired test, which removes the task difficulty as a confounder. Nothing is executed: files are
only read and parsed.
"""
from __future__ import annotations

import ast
import csv
import hashlib
import re
from collections import defaultdict
from pathlib import Path

MIN_NONBLANK_LINES = 3
_NAME = re.compile(r"^(?P<task>[A-Za-z0-9][A-Za-z0-9_\-]*)__(?P<author>[A-Za-z0-9][A-Za-z0-9_.\-]*)$")
COLUMNS = ("label", "code", "task", "author", "source")


def _fingerprint(code: str) -> str:
    """Hash of the AST dump, so formatting/comment-only copies are detected as duplicates."""
    try:
        return hashlib.sha256(ast.dump(ast.parse(code)).encode()).hexdigest()
    except SyntaxError:
        return hashlib.sha256(" ".join(code.split()).encode()).hexdigest()


def collect(root: str | Path) -> tuple[list[dict], list[str]]:
    """Read every <root>/<label>/*.py. Returns (samples, problems)."""
    root = Path(root)
    samples: list[dict] = []
    problems: list[str] = []
    if not root.is_dir():
        raise ValueError(f"Dataset folder not found: {root}")
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        for path in sorted(folder.glob("*.py")):
            match = _NAME.match(path.stem)
            if not match:
                problems.append(f"{path}: name must be <task>__<author>.py (e.g. t01_palindrome__ceren.py)")
                continue
            try:
                code = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as exc:
                problems.append(f"{path}: cannot read ({exc})")
                continue
            samples.append({"label": folder.name, "code": code, "task": match["task"],
                            "author": match["author"], "source": str(path.relative_to(root))})
    return samples, problems


def _scan(samples: list[dict]) -> dict:
    """Single pass over the samples collecting counts and per-file problems."""
    scan = {"labels": defaultdict(int), "by_task": defaultdict(lambda: defaultdict(int)),
            "authors": defaultdict(set), "syntax": [], "short": [], "duplicates": []}
    seen: dict[str, str] = {}
    for s in samples:
        scan["labels"][s["label"]] += 1
        scan["by_task"][s["task"]][s["label"]] += 1
        scan["authors"][s["author"]].add(s["label"])
        try:
            ast.parse(s["code"])
        except SyntaxError as exc:
            scan["syntax"].append(f"{s['source']}: line {exc.lineno}")
        if sum(bool(line.strip()) for line in s["code"].splitlines()) < MIN_NONBLANK_LINES:
            scan["short"].append(s["source"])
        key = _fingerprint(s["code"])
        if key in seen:
            scan["duplicates"].append(f"{s['source']} == {seen[key]}")
        else:
            seen[key] = s["source"]
    return scan


def _warnings(scan: dict, incomplete: list[str], mixed: list[str]) -> list[str]:
    checks = (
        (len(scan["labels"]) < 2, "Need at least two labels (folders) to compare."),
        (scan["syntax"], f"{len(scan['syntax'])} file(s) have syntax errors (kept, but counted per group)."),
        (scan["duplicates"], f"{len(scan['duplicates'])} duplicate sample(s): remove them."),
        (scan["short"], f"{len(scan['short'])} file(s) have fewer than {MIN_NONBLANK_LINES} non-blank lines."),
        (incomplete, f"{len(incomplete)} task(s) are missing a label: {', '.join(incomplete)} "
                     "(they are skipped by the paired test)."),
        (mixed, f"Author name used under several labels: {', '.join(mixed)}."),
    )
    return [message for condition, message in checks if condition]


def validate(samples: list[dict]) -> dict:
    """Quality report: counts, syntax errors, duplicates, short files, task coverage."""
    scan = _scan(samples)
    names = sorted(scan["labels"])
    incomplete = sorted(t for t, c in scan["by_task"].items() if any(c.get(n, 0) == 0 for n in names))
    mixed = sorted(a for a, labels in scan["authors"].items() if len(labels) > 1)
    return {"samples": len(samples), "labels": dict(scan["labels"]), "tasks": len(scan["by_task"]),
            "paired_tasks": len(scan["by_task"]) - len(incomplete), "syntax_errors": scan["syntax"],
            "duplicates": scan["duplicates"], "short": scan["short"], "incomplete_tasks": incomplete,
            "warnings": _warnings(scan, incomplete, mixed)}


def write_csv(samples: list[dict], path: str | Path) -> None:
    """Write samples as UTF-8 CSV; the first two columns are what compare.load_dataset expects."""
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(samples)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point: build the CSV and print the quality report."""
    import argparse
    parser = argparse.ArgumentParser(prog="python -m quality_studio.dataset_builder",
                                     description="Build label,code CSV from dataset/<label>/<task>__<author>.py")
    parser.add_argument("folder", nargs="?", default="dataset")
    parser.add_argument("-o", "--output", default="data/collected_dataset.csv")
    args = parser.parse_args(argv)
    try:
        samples, problems = collect(args.folder)
    except ValueError as exc:
        print(exc)
        return 2
    report = validate(samples)
    print(f"Samples: {report['samples']}  Labels: {report['labels']}  "
          f"Tasks: {report['tasks']} (paired: {report['paired_tasks']})")
    for line in problems + report["warnings"]:
        print("WARNING:", line)
    if not samples:
        return 2
    write_csv(samples, args.output)
    print(f"Wrote {args.output}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
