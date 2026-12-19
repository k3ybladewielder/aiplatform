"""Static AST import-graph Test Impact Analysis (TIA) runner for ml-engine."""

from __future__ import annotations

import argparse
import ast
import subprocess  # nosec B404
import sys
from collections import defaultdict, deque
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
SRC_DIR = SERVICE_ROOT / "src"
TESTS_DIR = SERVICE_ROOT / "tests"

GLOBAL_TRIGGERS = (
    "services/ml-engine/pyproject.toml",
    "services/ml-engine/uv.lock",
    "services/ml-engine/scripts/run_tia.py",
    "contracts/prediction.schema.json",
)


def _path_to_module(path: Path) -> str | None:
    try:
        rel = path.resolve().relative_to(SRC_DIR.resolve())
    except ValueError:
        try:
            rel = path.resolve().relative_to(SERVICE_ROOT.resolve())
        except ValueError:
            return None
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else None


def _extract_imports(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    return imported


def build_reverse_dependency_graph() -> tuple[dict[str, set[str]], dict[str, Path]]:
    """Build module -> dependent modules/test-keys map and test-key -> Path map."""
    rev_deps: dict[str, set[str]] = defaultdict(set)
    test_files: dict[str, Path] = {}

    for py_file in sorted(SRC_DIR.rglob("*.py")):
        mod = _path_to_module(py_file)
        if not mod:
            continue
        for imp in _extract_imports(py_file):
            rev_deps[imp].add(mod)

    for test_file in sorted(TESTS_DIR.glob("test_*.py")):
        tkey = f"tests.{test_file.stem}"
        test_files[tkey] = test_file
        for imp in _extract_imports(test_file):
            rev_deps[imp].add(tkey)

    return rev_deps, test_files


def _normalize_repo_path(raw: str) -> str:
    return raw.strip().replace("\\", "/")


def collect_changed_files(base_ref: str) -> list[str]:
    """Collect changed files vs base_ref plus working-tree modifications."""
    changed: set[str] = set()
    diff_res = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(REPO_ROOT), "diff", "--name-only", f"{base_ref}...HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if diff_res.returncode == 0:
        changed.update(_normalize_repo_path(p) for p in diff_res.stdout.splitlines() if p.strip())

    status_res = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if status_res.returncode == 0:
        for line in status_res.stdout.splitlines():
            if len(line) > 3:
                changed.add(_normalize_repo_path(line[3:].split(" -> ")[-1]))

    return sorted(changed)


def _seed_changed_modules(changed_files: list[str]) -> tuple[deque[str], set[str]]:
    queue: deque[str] = deque()
    impacted_keys: set[str] = set()
    for rel in changed_files:
        abs_path = (REPO_ROOT / rel).resolve()
        if rel.startswith("services/ml-engine/tests/test_") and rel.endswith(".py"):
            if abs_path.exists():
                impacted_keys.add(f"tests.{abs_path.stem}")
        elif rel.startswith("services/ml-engine/src/") and rel.endswith(".py"):
            mod = _path_to_module(abs_path)
            if mod:
                queue.append(mod)
    return queue, impacted_keys


def select_impacted_tests(changed_files: list[str]) -> tuple[bool, list[Path]]:
    """Return (run_all, impacted_test_paths) for the given repo-relative changed files."""
    if any(p in GLOBAL_TRIGGERS for p in changed_files):
        return True, sorted(TESTS_DIR.glob("test_*.py"))

    rev_deps, test_files = build_reverse_dependency_graph()
    queue, impacted_keys = _seed_changed_modules(changed_files)

    visited: set[str] = set()
    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        for dep in rev_deps.get(current, ()):
            if dep.startswith("tests."):
                impacted_keys.add(dep)
            elif dep not in visited:
                queue.append(dep)

    return False, [test_files[k] for k in sorted(impacted_keys) if k in test_files]


def main() -> int:
    """Run pytest only on tests impacted by changed files."""
    parser = argparse.ArgumentParser(description="Test Impact Analysis (TIA) runner")
    parser.add_argument("--base", default="HEAD", help="Git base ref to diff against")
    parser.add_argument("--all", action="store_true", help="Force full test suite with coverage")
    parser.add_argument("--dry-run", action="store_true", help="Print selected tests only")
    parser.add_argument("--changed-file", action="append", default=[], help="Override changed list")
    args = parser.parse_args()

    if args.all:
        run_all = True
        selected = sorted(TESTS_DIR.glob("test_*.py"))
    else:
        changed = args.changed_file or collect_changed_files(args.base)
        run_all, selected = select_impacted_tests(changed)

    if not selected:
        print("[TIA] No Python tests impacted by changes; skipping pytest.")
        return 0

    rel_tests = [str(p.relative_to(SERVICE_ROOT)) for p in selected]
    print(f"[TIA] Selected {len(rel_tests)} test file(s) (run_all={run_all}): {rel_tests}")
    if args.dry_run:
        return 0

    cmd = [sys.executable, "-m", "pytest", "-q"]
    if run_all:
        cmd.extend(["--cov=src", "--cov-branch", "--cov-fail-under=80"])
    else:
        cmd.extend(rel_tests)

    proc = subprocess.run(cmd, cwd=SERVICE_ROOT, check=False)  # nosec B603
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
