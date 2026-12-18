"""DOD ONNX Runtime inference worker with thread-safe pre-allocated float32 buffers."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import onnxruntime as ort
from numpy.typing import NDArray


class OnnxWorker:
    """CPU-tuned ONNX Runtime inference session with thread-safe pre-allocated buffer."""

    def __init__(self, onnx_path: Path | bytes, n_features: int, intra_threads: int = 2) -> None:
        if n_features <= 0:
            raise ValueError("n_features must be positive")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = intra_threads
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        model_source: bytes | str = onnx_path if isinstance(onnx_path, bytes) else str(onnx_path)
        self._session = ort.InferenceSession(
            model_source,
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        inputs = self._session.get_inputs()
        outputs = self._session.get_outputs()
        if not inputs or len(outputs) < 2:
            raise ValueError("Invalid ONNX model signature")
        expected_dim = inputs[0].shape[1] if len(inputs[0].shape) > 1 else None
        if isinstance(expected_dim, int) and expected_dim != n_features:
            raise ValueError(f"ONNX model expects {expected_dim} features, got {n_features}")

        self._n_features = n_features
        self._input_name = inputs[0].name
        self._probs_name = outputs[1].name
        self._in_buf: NDArray[np.float32] = np.zeros((1, n_features), dtype=np.float32)
        self._lock = threading.Lock()

    @property
    def n_features(self) -> int:
        """Return expected feature vector length."""
        return self._n_features

    def predict_one(self, features: NDArray[np.float32]) -> float:
        """Run thread-safe synchronous single-row inference using pre-allocated buffer."""
        if features.shape != (self._n_features,):
            raise ValueError(f"Expected shape ({self._n_features},), got {features.shape}")
        with self._lock:
            np.copyto(self._in_buf[0], features)
            if not bool(np.all(np.isfinite(self._in_buf[0]))):
                raise ValueError("Features must be finite in float32")
            probs = self._session.run([self._probs_name], {self._input_name: self._in_buf})[0]
            return float(probs[0, 1])
