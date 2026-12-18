"""Bootstrap or load integrity-verified ONNX models for live serving."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from aiplatform_ml.effects.trainer import train_and_export_onnx
from aiplatform_ml.engine.inference_ort import OnnxWorker


def _verify_existing_artifact(onnx_path: Path, card_path: Path, registry_dir: Path) -> bool:
    """Verify containment, no-symlink, and SHA-256 digest against model_card.json."""
    if onnx_path.is_symlink() or card_path.is_symlink():
        raise ValueError(f"Symlink rejected in model registry: {onnx_path}")
    if not onnx_path.exists() or not card_path.exists():
        return False
    reg_root = registry_dir.resolve()
    if not onnx_path.resolve().is_relative_to(reg_root) or not card_path.resolve().is_relative_to(
        reg_root
    ):
        raise ValueError(f"Artifact escapes registry directory: {onnx_path}")
    card = json.loads(card_path.read_text(encoding="utf-8"))
    expected_hash = card.get("onnxSha256")
    actual_hash = hashlib.sha256(onnx_path.read_bytes()).hexdigest()
    if not isinstance(expected_hash, str) or actual_hash != expected_hash:
        raise ValueError(f"ONNX digest mismatch for {onnx_path}")
    return True


def ensure_serving_workers(registry_dir: Path, n_features: int = 3) -> dict[str, OnnxWorker]:
    """Ensure verified ONNX artifacts exist for payments_fraud and credit_risk."""
    rng = np.random.default_rng(42)
    workers: dict[str, OnnxWorker] = {}

    for tenant_id, model_id, bias in (
        ("payments_fraud", "fraud-hgb-v1", 0.2),
        ("credit_risk", "credit-hgb-v1", -0.1),
    ):
        version_dir = registry_dir / tenant_id / "1.0.0"
        onnx_path = version_dir / "model.onnx"
        card_path = version_dir / "model_card.json"

        if not _verify_existing_artifact(onnx_path, card_path, registry_dir):
            n = 2500
            x = rng.normal(0.0, 1.0, size=(n, n_features)).astype(np.float32)
            logits = 1.4 * x[:, 0] + 0.6 * x[:, 1] - 0.8 * x[:, 2] + bias
            y = (logits + rng.normal(0.0, 0.35, size=n) > 0.0).astype(np.int32)
            artifact = train_and_export_onnx(
                tenant_id=tenant_id,
                model_id=model_id,
                version="1.0.0",
                x_train=x[:2000],
                y_train=y[:2000],
                x_val=x[2000:],
                y_val=y[2000:],
                registry_dir=registry_dir,
            )
            onnx_path = artifact.onnx_path

        workers[tenant_id] = OnnxWorker(onnx_path=onnx_path, n_features=n_features, intra_threads=2)

    return workers
