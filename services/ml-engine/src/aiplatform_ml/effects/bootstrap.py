"""Bootstrap or load integrity-verified ONNX models without TOCTOU disk reopens."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
from pathlib import Path

import numpy as np

from aiplatform_ml.effects.io import _open_dir_nofollow, _validate_path
from aiplatform_ml.effects.trainer import train_and_export_onnx
from aiplatform_ml.engine.inference_ort import OnnxWorker

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_MAX_CARD_BYTES = 1 * 1024 * 1024
_MAX_ONNX_BYTES = 64 * 1024 * 1024


def _read_regular_file_nofollow(
    dir_fd: int,
    name: str,
    max_bytes: int,
    target: Path,
) -> bytes | None:
    try:
        fd = os.open(name, os.O_RDONLY | _O_NOFOLLOW, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError(f"Symlink rejected in model registry: {target}") from exc
        if exc.errno == errno.ENOENT:
            return None
        raise
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise ValueError(f"Registry entry is not a regular file: {target}")
    if st.st_size > max_bytes:
        os.close(fd)
        raise ValueError(f"Registry artifact exceeds size limit: {target}")
    with os.fdopen(fd, "rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Registry artifact exceeds size limit: {target}")
    return data


def _verify_model_card_digest(
    card_bytes: bytes,
    onnx_bytes: bytes,
    card_path: Path,
    onnx_path: Path,
    expected_tenant_id: str | None,
) -> None:
    try:
        card = json.loads(card_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid model_card.json in {card_path}") from exc

    if not isinstance(card, dict):
        raise ValueError(f"model_card.json must be a JSON object: {card_path}")
    if expected_tenant_id is not None and card.get("tenantId") != expected_tenant_id:
        raise ValueError(f"model_card.json tenantId mismatch in {card_path}")

    expected_hash = card.get("onnxSha256")
    actual_hash = hashlib.sha256(onnx_bytes).hexdigest()
    if not isinstance(expected_hash, str) or actual_hash != expected_hash:
        raise ValueError(f"ONNX digest mismatch for {onnx_path}")


def _verify_existing_artifact(
    onnx_path: Path,
    card_path: Path,
    registry_dir: Path,
    expected_tenant_id: str | None = None,
) -> bytes | None:
    """Verify containment, no-symlink prefixes, and SHA-256; return verified ONNX bytes."""
    for p in (onnx_path, card_path):
        err_info = _validate_path(p, registry_dir)
        if err_info is not None:
            raise ValueError(f"{err_info.reason}: {err_info.path}")

    if not onnx_path.parent.exists():
        return None

    try:
        dir_fd = _open_dir_nofollow(onnx_path.parent, registry_dir, create=False)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError(f"Symlink rejected in model registry: {onnx_path}") from exc
        if exc.errno == errno.ENOENT:
            return None
        raise

    try:
        onnx_bytes = _read_regular_file_nofollow(dir_fd, onnx_path.name, _MAX_ONNX_BYTES, onnx_path)
        card_bytes = _read_regular_file_nofollow(dir_fd, card_path.name, _MAX_CARD_BYTES, card_path)
    finally:
        os.close(dir_fd)

    if onnx_bytes is None or card_bytes is None:
        return None

    _verify_model_card_digest(card_bytes, onnx_bytes, card_path, onnx_path, expected_tenant_id)
    return onnx_bytes


def ensure_serving_workers(registry_dir: Path, n_features: int = 3) -> dict[str, OnnxWorker]:
    """Ensure verified ONNX artifacts exist and load sessions strictly from verified bytes."""
    rng = np.random.default_rng(42)
    workers: dict[str, OnnxWorker] = {}

    for tenant_id, model_id, bias in (
        ("payments_fraud", "fraud-hgb-v1", 0.2),
        ("credit_risk", "credit-hgb-v1", -0.1),
    ):
        version_dir = registry_dir / tenant_id / "1.0.0"
        onnx_path = version_dir / "model.onnx"
        card_path = version_dir / "model_card.json"

        onnx_bytes = _verify_existing_artifact(
            onnx_path, card_path, registry_dir, expected_tenant_id=tenant_id
        )
        if onnx_bytes is None:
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
            onnx_bytes = _verify_existing_artifact(
                artifact.onnx_path,
                artifact.model_card_path,
                registry_dir,
                expected_tenant_id=tenant_id,
            )
            if onnx_bytes is None:
                raise ValueError(f"Failed to verify exported ONNX artifact for {tenant_id}")

        workers[tenant_id] = OnnxWorker(
            onnx_path=onnx_bytes,
            n_features=n_features,
            intra_threads=2,
        )

    return workers
