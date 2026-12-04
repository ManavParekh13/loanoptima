"""Loads serialized model artifacts by version.

Layout:
    <model_dir>/LATEST                       -> "refinance-v1"
    <model_dir>/refinance-v1/model.pkl
    <model_dir>/refinance-v1/scaler.pkl
    <model_dir>/refinance-v1/feature_config.json
    <model_dir>/refinance-v1/model_metadata.json

Artifacts are produced by ``app.ml.train`` from this repository; joblib/pickle
files must never be loaded from untrusted sources.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib

log = logging.getLogger(__name__)

REQUIRED = ("model.pkl", "scaler.pkl", "feature_config.json", "model_metadata.json")


class ModelUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class LoadedModel:
    version: str
    model: Any
    scaler: Any
    feature_config: dict[str, Any]
    metadata: dict[str, Any]

    @property
    def features(self) -> list[str]:
        return list(self.feature_config["features"])


class ModelRegistry:
    def __init__(self, model_dir: Path) -> None:
        self.model_dir = Path(model_dir)
        self._cache: dict[str, LoadedModel] = {}
        self._lock = threading.Lock()

    def latest_version(self) -> str:
        marker = self.model_dir / "LATEST"
        if marker.exists():
            return marker.read_text().strip()
        versions = sorted(p.name for p in self.model_dir.glob("*") if p.is_dir())
        if not versions:
            raise ModelUnavailableError(f"no model versions in {self.model_dir}")
        return versions[-1]

    def load(self, version: str | None = None) -> LoadedModel:
        version = version or self.latest_version()
        with self._lock:
            if version in self._cache:
                return self._cache[version]
            path = self.model_dir / version
            missing = [f for f in REQUIRED if not (path / f).exists()]
            if missing:
                raise ModelUnavailableError(f"model {version} missing artifacts: {', '.join(missing)}")
            try:
                loaded = LoadedModel(
                    version=version,
                    model=joblib.load(path / "model.pkl"),
                    scaler=joblib.load(path / "scaler.pkl"),
                    feature_config=json.loads((path / "feature_config.json").read_text()),
                    metadata=json.loads((path / "model_metadata.json").read_text()),
                )
            except Exception as exc:  # corrupt artifact, incompatible sklearn, blocked native lib...
                raise ModelUnavailableError(f"could not load model {version}: {type(exc).__name__}") from exc
            self._cache[version] = loaded
            log.info("model_loaded", extra={"model_version": version})
            return loaded

    def is_available(self) -> bool:
        try:
            self.load()
            return True
        except ModelUnavailableError:
            return False
