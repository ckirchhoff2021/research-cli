"""Unified forecasting API server.

Mounts one or more model services under distinct prefixes and exposes them
through a single uvicorn application.

Usage:
  # Start default models (PyTorch TimesFM 3.0 + TimesFM 2.5 + Chronos-2):
  uvicorn servers.main:app --host 0.0.0.0 --port 8000

  # Start with MLX-accelerated TimesFM 3.0 (Apple Silicon only):
  FORECAST_MODELS=timesfm3-mlx,tsfm25,chronos2 uvicorn servers.main:app --port 8000

  # Or use the module directly:
  python -m servers.main --models timesfm3-mlx,chronos2 --port 8000

Endpoints after startup:
  GET  /                       -> service info & available models
  GET  /health                 -> aggregate health
  GET  /{model}/health         -> per-model health
  POST /{model}/predict        -> single-series forecast
  POST /{model}/predict_batch  -> batch forecast

Available model keys:
  timesfm3      - TimesFM 3.0 (PyTorch backend, CPU, cross-platform)
  timesfm3-mlx  - TimesFM 3.0 (MLX backend, Apple Silicon GPU, macOS only)
  tsfm25        - TimesFM 2.5 (200M, Transformers/CPU)
  chronos2      - Chronos-2 (120M, CPU/GPU)
"""

import argparse
import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Dict

# ── Ensure project paths are available ──────────────────────────────────────
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

_TIMESFM_SRC = os.path.join(_PROJECT_ROOT, "checkpoints", "timesfm", "src")
if _TIMESFM_SRC not in sys.path:
    sys.path.insert(0, _TIMESFM_SRC)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("forecast-server")

# ── Model registry: key -> (module_path, display_name, optional_reason) ─────
# "optional" models (like MLX) are not loaded by default and require explicit
# selection via FORECAST_MODELS or --models. They are only available on
# platforms that support the backend (e.g. MLX on Apple Silicon).
MODEL_REGISTRY: Dict[str, dict] = {
    "timesfm3": {
        "module": "servers.tsfm",
        "name": "TimesFM 3.0 (PyTorch/CPU)",
        "optional": False,
    },
    "timesfm3-mlx": {
        "module": "servers.tsfm3_mlx",
        "name": "TimesFM 3.0 (MLX/Apple GPU)",
        "optional": True,
        "platform": "darwin",
    },
    "tsfm25": {
        "module": "servers.tsfm25",
        "name": "TimesFM 2.5 (200M)",
        "optional": False,
    },
    "chronos2": {
        "module": "servers.chronos2",
        "name": "Chronos-2",
        "optional": False,
    },
}

# Default models (non-optional, cross-platform)
_DEFAULT_MODELS = "timesfm3,tsfm25,chronos2"


def _resolve_models(models: list[str] | None) -> list[str]:
    if models is None:
        env_models = os.environ.get("FORECAST_MODELS", _DEFAULT_MODELS)
        models = [m.strip() for m in env_models.split(",") if m.strip()]
    available = list(MODEL_REGISTRY.keys())
    for m in models:
        if m not in MODEL_REGISTRY:
            raise ValueError(
                f"Unknown model '{m}'. Available: {available}"
            )
    return models


def create_app(models: list[str] | None = None) -> FastAPI:
    """Create the unified FastAPI application with routers for selected models."""
    models = _resolve_models(models)

    # Import model modules (deferred so import errors are scoped to selected models)
    import importlib
    import platform

    model_modules = {}
    for key in models:
        entry = MODEL_REGISTRY[key]
        mod_path = entry["module"]
        name = entry["name"]

        # Platform check for optional backends
        req_platform = entry.get("platform")
        if req_platform and platform.system().lower() != req_platform:
            logger.warning(
                "Skipping %s: requires platform '%s', current is '%s'",
                name, req_platform, platform.system(),
            )
            continue

        logger.info("Importing %s from %s ...", name, mod_path)
        try:
            model_modules[key] = (importlib.import_module(mod_path), name)
        except ImportError as e:
            if entry.get("optional"):
                logger.warning("Skipping optional model %s: import failed (%s)", name, e)
                continue
            raise

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Load all selected models on startup
        for key, (mod, name) in model_modules.items():
            logger.info("Loading %s ...", name)
            mod.load_model()
        logger.info("All models loaded. Ready to serve.")
        yield
        logger.info("Shutting down.")

    app = FastAPI(
        title="Time Series Forecasting API",
        version="1.0.0",
        description="Unified API for time-series forecasting models: "
        + ", ".join(name for _, name in model_modules.values()),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include each model's router under its prefix
    mounted: Dict[str, str] = {}
    for key, (mod, name) in model_modules.items():
        prefix = f"/{key}"
        app.include_router(mod.router, prefix=prefix, tags=[name])
        mounted[key] = name
        logger.info("  %s mounted at %s", name, prefix)

    # ── Top-level endpoints ─────────────────────────────────────────────
    @app.get("/")
    def root():
        return {
            "service": "Time Series Forecasting API",
            "version": "1.0.0",
            "models": mounted,
            "endpoints": {
                k: {
                    "health": f"/{k}/health",
                    "predict": f"POST /{k}/predict",
                    "predict_batch": f"POST /{k}/predict_batch",
                }
                for k in mounted
            },
        }

    @app.get("/health")
    def health():
        model_status = {}
        for key, (mod, name) in model_modules.items():
            model_status[key] = {"name": name, "loaded": mod.is_loaded()}
        return {"status": "ok", "models": model_status}

    return app


# Default app instance (used by `uvicorn servers.main:app`)
app = create_app()


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Time Series Forecasting Server")
    parser.add_argument(
        "--models",
        type=str,
        default=None,
        help="Comma-separated model keys. Available: timesfm3, timesfm3-mlx (Apple Silicon only), tsfm25, chronos2. Default: timesfm3,tsfm25,chronos2",
    )
    parser.add_argument("--host", type=str, default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload")
    args = parser.parse_args()

    import uvicorn

    if args.reload:
        if args.models:
            os.environ["FORECAST_MODELS"] = args.models
        uvicorn.run("servers.main:app", host=args.host, port=args.port, reload=True)
    else:
        models = [m.strip() for m in args.models.split(",") if m.strip()] if args.models else None
        app_instance = create_app(models)
        uvicorn.run(app_instance, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
