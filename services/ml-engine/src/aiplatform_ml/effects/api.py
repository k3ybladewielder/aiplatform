"""FastAPI ML inference worker aligned with contracts/prediction.schema.json."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from aiplatform_ml.engine.inference_ort import OnnxWorker


class PredictionRequest(BaseModel):
    """Strict request contract matching contracts/prediction.schema.json."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    tenant_id: Literal["payments_fraud", "credit_risk"]
    entity_id: int = Field(ge=0)
    zone_id: int = Field(ge=0, le=11)
    timestamp_epoch_ms: int = Field(ge=0)
    features: list[float] = Field(min_length=1, max_length=64)

    @field_validator("features")
    @classmethod
    def check_finite_features(cls, value: list[float]) -> list[float]:
        """Reject NaN or Infinity values before inference."""
        _ = cls
        if not all(math.isfinite(x) for x in value):
            raise ValueError("All features must be finite numbers")
        return value


class PredictionResponse(BaseModel):
    """Prediction response payload."""

    request_id: str
    tenant_id: str
    score: float


def create_app(workers: dict[str, OnnxWorker]) -> FastAPI:
    """Create FastAPI worker app with loaded ONNX sessions."""
    app = FastAPI(title="aiplatform-ml-worker")

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/predict", response_model=PredictionResponse)
    def predict(req: PredictionRequest) -> PredictionResponse:
        worker = workers.get(req.tenant_id)
        if worker is None:
            raise HTTPException(status_code=404, detail=f"Unknown tenant: {req.tenant_id}")
        if len(req.features) != worker.n_features:
            raise HTTPException(
                status_code=422,
                detail=f"Expected {worker.n_features} features, got {len(req.features)}",
            )
        vec = np.asarray(req.features, dtype=np.float32)
        if not bool(np.all(np.isfinite(vec))):
            raise HTTPException(
                status_code=422,
                detail="Features overflow float32 range",
            )
        score = worker.predict_one(vec)
        return PredictionResponse(request_id=req.request_id, tenant_id=req.tenant_id, score=score)

    return app
