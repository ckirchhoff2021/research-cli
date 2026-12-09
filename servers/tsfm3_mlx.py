"""TimesFM 3.0 forecasting service — MLX (Apple Silicon GPU) backend.

Uses `timesfm3.mlx.TimesFM3Forecaster` for hardware-accelerated inference
on Apple Silicon Macs. On non-Apple platforms the import will fail at startup.

The API is identical to the PyTorch backend (servers/tsfm.py); the only
difference is the runtime backend.

Endpoints (mounted at /timesfm3-mlx by main.py):
  GET  /health
  POST /predict
  POST /predict_batch
"""

import logging
import os
from typing import List, Optional

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────────
CHECKPOINT_DIR = os.environ.get(
    "TIMESFM3_CKPT",
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "checkpoints",
        "timesfm-3.0-pytorch",
    ),
)

QUANTILES = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]

# ── Global model handle ─────────────────────────────────────────────────────
_model = None
_loaded = False


def load_model():
    """Load the TimesFM 3.0 MLX forecaster (called by main app lifespan)."""
    global _model, _loaded
    if _loaded:
        return
    from timesfm3.mlx import TimesFM3Forecaster

    logger.info("Loading TimesFM 3.0 (MLX) from %s", CHECKPOINT_DIR)
    _model = TimesFM3Forecaster.from_pretrained(
        CHECKPOINT_DIR,
        per_core_batch_size=4,
        compile=True,  # mx.compile for kernel fusion
    )
    _loaded = True
    logger.info("TimesFM 3.0 (MLX) loaded successfully — Apple Silicon GPU acceleration enabled")


def is_loaded() -> bool:
    return _loaded


router = APIRouter()


# ── Request / Response schemas (same as PyTorch backend) ────────────────────
class PredictRequest(BaseModel):
    series: List[float] = Field(..., description="Univariate time series context")
    horizon: int = Field(default=12, ge=1, le=1024, description="Forecast horizon")
    return_quantiles: bool = Field(default=True, description="Return quantile forecasts")


class PredictBatchRequest(BaseModel):
    series_list: List[List[float]] = Field(..., description="List of univariate time series")
    horizon: int = Field(default=12, ge=1, le=1024, description="Forecast horizon")
    return_quantiles: bool = Field(default=True, description="Return quantile forecasts")


class ForecastResult(BaseModel):
    forecast: List[float]
    quantiles: Optional[List[List[float]]] = None
    quantile_levels: Optional[List[float]] = None


class PredictResponse(BaseModel):
    model: str = "timesfm-3.0-mlx"
    result: ForecastResult


class PredictBatchResponse(BaseModel):
    model: str = "timesfm-3.0-mlx"
    results: List[ForecastResult]


# ── Endpoints ───────────────────────────────────────────────────────────────
@router.get("/health")
def health():
    return {"status": "ok", "model": "timesfm-3.0-mlx", "loaded": _loaded, "backend": "mlx"}


@router.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    if not _loaded or _model is None:
        raise HTTPException(503, "Model not loaded yet")

    context = np.array(req.series, dtype=np.float32)
    if len(context) < 1:
        raise HTTPException(400, "series must not be empty")

    try:
        out = _model.predict(
            context,
            horizon=req.horizon,
            return_quantiles=req.return_quantiles,
        )
    except Exception as e:
        raise HTTPException(500, f"Inference failed: {e}") from e

    result = ForecastResult(forecast=out.forecast.tolist())
    if req.return_quantiles and out.quantiles is not None:
        result.quantiles = out.quantiles.tolist()
        result.quantile_levels = QUANTILES

    return PredictResponse(result=result)


@router.post("/predict_batch", response_model=PredictBatchResponse)
def predict_batch(req: PredictBatchRequest):
    if not _loaded or _model is None:
        raise HTTPException(503, "Model not loaded yet")
    if not req.series_list:
        raise HTTPException(400, "series_list must not be empty")

    contexts = [np.array(s, dtype=np.float32) for s in req.series_list]

    try:
        outputs = list(
            _model.predict_batch(
                contexts,
                horizon=req.horizon,
                return_quantiles=req.return_quantiles,
            )
        )
    except Exception as e:
        raise HTTPException(500, f"Inference failed: {e}") from e

    results = []
    for out in outputs:
        r = ForecastResult(forecast=out.forecast.tolist())
        if req.return_quantiles and out.quantiles is not None:
            r.quantiles = out.quantiles.tolist()
            r.quantile_levels = QUANTILES
        results.append(r)

    return PredictBatchResponse(results=results)
