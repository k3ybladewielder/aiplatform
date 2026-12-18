"""Train HistGradientBoostingClassifier and export to ONNX + Model Card JSON."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import brier_score_loss, roc_auc_score


@dataclass(frozen=True, slots=True)
class TrainedArtifact:
    """Paths and metrics of a trained ONNX model."""

    model_id: str
    tenant_id: str
    onnx_path: Path
    model_card_path: Path
    auc: float
    brier_score: float


def train_and_export_onnx(
    tenant_id: str,
    model_id: str,
    version: str,
    x_train: NDArray[np.float32],
    y_train: NDArray[np.int32],
    x_val: NDArray[np.float32],
    y_val: NDArray[np.int32],
    registry_dir: Path,
) -> TrainedArtifact:
    """Train HistGradientBoostingClassifier, export ONNX (zipmap=False), and save Model Card."""
    clf = HistGradientBoostingClassifier(max_iter=40, max_depth=5, random_state=42)
    clf.fit(x_train, y_train)

    probs = clf.predict_proba(x_val)[:, 1]
    auc = float(roc_auc_score(y_val, probs))
    brier = float(brier_score_loss(y_val, probs))

    n_features = x_train.shape[1]
    initial_type = [("float_input", FloatTensorType([None, n_features]))]
    options = {id(clf): {"zipmap": False}}
    onnx_model = convert_sklearn(
        clf,
        initial_types=initial_type,
        options=options,
        target_opset={"": 17, "ai.onnx.ml": 3},
    )
    onnx_model.ir_version = 10

    out_dir = registry_dir / tenant_id / version
    out_dir.mkdir(parents=True, exist_ok=True)

    onnx_bytes = onnx_model.SerializeToString()
    onnx_sha256 = hashlib.sha256(onnx_bytes).hexdigest()

    onnx_path = out_dir / "model.onnx"
    onnx_path.write_bytes(onnx_bytes)

    card = {
        "modelId": model_id,
        "tenantId": tenant_id,
        "version": version,
        "nFeatures": n_features,
        "onnxSha256": onnx_sha256,
        "auc": round(auc, 6),
        "brierScore": round(brier, 6),
        "createdAtIso": datetime.now(timezone.utc).isoformat(),
    }
    card_path = out_dir / "model_card.json"
    card_path.write_text(json.dumps(card, indent=2), encoding="utf-8")

    return TrainedArtifact(
        model_id=model_id,
        tenant_id=tenant_id,
        onnx_path=onnx_path,
        model_card_path=card_path,
        auc=auc,
        brier_score=brier,
    )
