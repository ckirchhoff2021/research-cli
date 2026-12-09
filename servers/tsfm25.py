"""TimesFM 2.5 (200M) forecasting service (FastAPI router).

Uses the HuggingFace Transformers port (`TimesFm2_5ModelForPrediction`).
Provides an APIRouter that the main application mounts.
"""

import logging
import os
from typing import List, Optional

import numpy as np
import torch
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────────
CHECKPOINT_DIR = os.environ.get(
    "TIMESFM25_CKPT",
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "checkpoints",
        "timesfm-2.5-200m-transformers",
    ),
)

QUANTILES = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
MAX_CONTEXT = 16384
OUTPUT_PATCH_LEN = 128

# ── Global model handle ─────────────────────────────────────────────────────
_model = None
_loaded = False


def load_model():
    """Load the TimesFM 2.5 model (called by main app lifespan)."""
    global _model, _loaded
    if _loaded:
        return
    from transformers import TimesFm2_5ModelForPrediction

    logger.info("Loading TimesFM 2.5 from %s", CHECKPOINT_DIR)
    _model = TimesFm2_5ModelForPrediction.from_pretrained(
        CHECKPOINT_DIR,
        local_files_only=True,
        torch_dtype=torch.float32,
    )
    _model.eval()
    _loaded = True
    logger.info("TimesFM 2.5 loaded successfully")


def is_loaded() -> bool:
    return _loaded


router = APIRouter()


# ── Request / Response schemas ──────────────────────────────────────────────
class PredictRequest(BaseModel):
    series: List[float] = Field(..., description="Univariate time series context")
    horizon: int = Field(default=12, ge=1, le=OUTPUT_PATCH_LEN, description="Forecast horizon (max 128)")
    return_quantiles: bool = Field(default=True, description="Return quantile forecasts")
    context_len: int = Field(default=512, ge=32, le=MAX_CONTEXT, description="Context length for model")


class PredictBatchRequest(BaseModel):
    series_list: List[List[float]] = Field(..., description="List of univariate time series")
    horizon: int = Field(default=12, ge=1, le=OUTPUT_PATCH_LEN, description="Forecast horizon (max 128)")
    return_quantiles: bool = Field(default=True, description="Return quantile forecasts")
    context_len: int = Field(default=512, ge=32, le=MAX_CONTEXT, description="Context length for model")


class ForecastResult(BaseModel):
    forecast: List[float]
    quantiles: Optional[List[List[float]]] = None
    quantile_levels: Optional[List[float]] = None


class PredictResponse(BaseModel):
    model: str = "timesfm-2.5"
    result: ForecastResult


class PredictBatchResponse(BaseModel):
    model: str = "timesfm-2.5"
    results: List[ForecastResult]


# ── Inference helper ────────────────────────────────────────────────────────
def _run_inference(
    series_list: List[np.ndarray],
    horizon: int,
    return_quantiles: bool,
    context_len: int,
) -> List[ForecastResult]:
    past_values = []
    for s in series_list:
        arr = np.array(s, dtype=np.float32)
        if len(arr) > context_len:
            arr = arr[-context_len:]
        past_values.append(torch.tensor(arr))

    with torch.no_grad():
        outputs = _model(
            past_values=past_values,
            forecast_context_len=context_len,
        )

    mean_preds = outputs.mean_predictions[:, :horizon].cpu().numpy()
    full_preds = outputs.full_predictions[:, :horizon, :].cpu().numpy()

    results = []
    for i in range(len(series_list)):
        forecast = mean_preds[i].tolist()
        r = ForecastResult(forecast=forecast)
        if return_quantiles:
            # full_preds[i] shape: [horizon, 10], channel 0 = point, 1-9 = quantiles
            q = full_preds[i, :, 1:].tolist()
            r.quantiles = q
            r.quantile_levels = QUANTILES
        results.append(r)

    return results


# ── Endpoints ───────────────────────────────────────────────────────────────
@router.get("/health")
def health():
    return {"status": "ok", "model": "timesfm-2.5", "loaded": _loaded}


@router.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    if not _loaded or _model is None:
        raise HTTPException(503, "Model not loaded yet")
    if len(req.series) < 1:
        raise HTTPException(400, "series must not be empty")

    try:
        results = _run_inference(
            [np.array(req.series, dtype=np.float32)],
            horizon=req.horizon,
            return_quantiles=req.return_quantiles,
            context_len=req.context_len,
        )
    except Exception as e:
        raise HTTPException(500, f"Inference failed: {e}") from e

    return PredictResponse(result=results[0])


@router.post("/predict_batch", response_model=PredictBatchResponse)
def predict_batch(req: PredictBatchRequest):
    if not _loaded or _model is None:
        raise HTTPException(503, "Model not loaded yet")
    if not req.series_list:
        raise HTTPException(400, "series_list must not be empty")

    try:
        results = _run_inference(
            [np.array(s, dtype=np.float32) for s in req.series_list],
            horizon=req.horizon,
            return_quantiles=req.return_quantiles,
            context_len=req.context_len,
        )
    except Exception as e:
        raise HTTPException(500, f"Inference failed: {e}") from e

    return PredictBatchResponse(results=results)
