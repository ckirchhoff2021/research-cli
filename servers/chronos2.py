"""Chronos-2 forecasting service (FastAPI router).

Uses the official `chronos-forecasting` package (`Chronos2Pipeline`).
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
    "CHRONOS2_CKPT",
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "checkpoints",
        "chronos-2",
    ),
)

QUANTILES = [0.01, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45,
             0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.99]
MEDIAN_IDX = QUANTILES.index(0.5)
MAX_PREDICTION_LENGTH = 1024

# ── Global model handle ─────────────────────────────────────────────────────
_pipeline = None
_loaded = False


def load_model():
    """Load the Chronos-2 pipeline (called by main app lifespan)."""
    global _pipeline, _loaded
    if _loaded:
        return
    from chronos import Chronos2Pipeline

    logger.info("Loading Chronos-2 from %s", CHECKPOINT_DIR)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    _pipeline = Chronos2Pipeline.from_pretrained(
        CHECKPOINT_DIR,
        device_map=device,
    )
    _pipeline.model.eval()
    _loaded = True
    logger.info("Chronos-2 loaded successfully (device=%s)", device)


def is_loaded() -> bool:
    return _loaded


router = APIRouter()


# ── Request / Response schemas ──────────────────────────────────────────────
class PredictRequest(BaseModel):
    series: List[float] = Field(..., description="Univariate time series context")
    horizon: int = Field(default=12, ge=1, le=MAX_PREDICTION_LENGTH, description="Forecast horizon")
    return_quantiles: bool = Field(default=True, description="Return quantile forecasts")
    quantile_levels: Optional[List[float]] = Field(
        default=None,
        description="Subset of quantiles to return; defaults to all 21 quantiles",
    )


class PredictBatchRequest(BaseModel):
    series_list: List[List[float]] = Field(..., description="List of univariate time series")
    horizon: int = Field(default=12, ge=1, le=MAX_PREDICTION_LENGTH, description="Forecast horizon")
    return_quantiles: bool = Field(default=True, description="Return quantile forecasts")
    quantile_levels: Optional[List[float]] = Field(
        default=None,
        description="Subset of quantiles to return; defaults to all 21 quantiles",
    )


class ForecastResult(BaseModel):
    forecast: List[float]
    quantiles: Optional[List[List[float]]] = None
    quantile_levels: Optional[List[float]] = None


class PredictResponse(BaseModel):
    model: str = "chronos-2"
    result: ForecastResult


class PredictBatchResponse(BaseModel):
    model: str = "chronos-2"
    results: List[ForecastResult]


# ── Inference helper ────────────────────────────────────────────────────────
def _run_inference(
    series_list: List[np.ndarray],
    horizon: int,
    return_quantiles: bool,
    quantile_levels: Optional[List[float]],
) -> List[ForecastResult]:
    contexts = [np.array(s, dtype=np.float32) for s in series_list]

    with torch.no_grad():
        raw_forecasts = _pipeline.predict(contexts, prediction_length=horizon)

    results = []
    for raw in raw_forecasts:
        f = raw.squeeze(0).cpu().numpy()  # [num_quantiles, horizon]
        median = f[MEDIAN_IDX].tolist()
        r = ForecastResult(forecast=median)

        if return_quantiles:
            if quantile_levels is not None:
                selected_indices = []
                selected_levels = []
                for q in quantile_levels:
                    if q in QUANTILES:
                        selected_indices.append(QUANTILES.index(q))
                        selected_levels.append(q)
                if selected_indices:
                    q_data = f[selected_indices].T.tolist()
                    r.quantiles = q_data
                    r.quantile_levels = selected_levels
            else:
                r.quantiles = f.T.tolist()
                r.quantile_levels = list(QUANTILES)

        results.append(r)

    return results


# ── Endpoints ───────────────────────────────────────────────────────────────
@router.get("/health")
def health():
    return {"status": "ok", "model": "chronos-2", "loaded": _loaded}


@router.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    if not _loaded or _pipeline is None:
        raise HTTPException(503, "Model not loaded yet")
    if len(req.series) < 1:
        raise HTTPException(400, "series must not be empty")

    try:
        results = _run_inference(
            [np.array(req.series, dtype=np.float32)],
            horizon=req.horizon,
            return_quantiles=req.return_quantiles,
            quantile_levels=req.quantile_levels,
        )
    except Exception as e:
        raise HTTPException(500, f"Inference failed: {e}") from e

    return PredictResponse(result=results[0])


@router.post("/predict_batch", response_model=PredictBatchResponse)
def predict_batch(req: PredictBatchRequest):
    if not _loaded or _pipeline is None:
        raise HTTPException(503, "Model not loaded yet")
    if not req.series_list:
        raise HTTPException(400, "series_list must not be empty")

    try:
        results = _run_inference(
            [np.array(s, dtype=np.float32) for s in req.series_list],
            horizon=req.horizon,
            return_quantiles=req.return_quantiles,
            quantile_levels=req.quantile_levels,
        )
    except Exception as e:
        raise HTTPException(500, f"Inference failed: {e}") from e

    return PredictBatchResponse(results=results)
