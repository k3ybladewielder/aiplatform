"""Tests for static AST Test Impact Analysis (TIA) runner."""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from run_tia import select_impacted_tests  # noqa: E402


def test_tia_selects_only_drift_tests_for_drift_kernel_change() -> None:
    run_all, selected = select_impacted_tests(
        ["services/ml-engine/src/aiplatform_ml/engine/drift_kernels.py"]
    )
    names = {p.name for p in selected}
    assert run_all is False
    assert "test_phase4_drift.py" in names
    assert "test_phase1_silver.py" not in names


def test_tia_follows_transitive_dependencies_from_domain_catalog() -> None:
    run_all, selected = select_impacted_tests(
        ["services/ml-engine/src/aiplatform_ml/domain/feature_catalog.py"]
    )
    names = {p.name for p in selected}
    assert run_all is False
    assert "test_phase2_parity.py" in names
    assert "test_contract_and_coverage.py" in names


def test_tia_skips_python_tests_when_only_docs_change() -> None:
    run_all, selected = select_impacted_tests(["docs/README.md"])
    assert run_all is False
    assert selected == []


def test_tia_triggers_full_suite_when_shared_contract_changes() -> None:
    run_all, selected = select_impacted_tests(["contracts/prediction.schema.json"])
    assert run_all is True
    assert len(selected) >= 5
