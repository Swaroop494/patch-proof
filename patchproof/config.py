"""Settings, read once from the environment and `.env`."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "shop"
BENCH = ROOT / "bench"
RESULTS = ROOT / "results"
DATA = Path(os.environ.get("PATCHPROOF_DATA", ROOT / "data"))

STAGES = ("detect", "diagnose", "reproduce", "patch", "verify", "review")
MAX_ATTEMPTS = 3
REPRO_TRIES = 3
REPRO_RUNS = 5
MAX_CALLS = 40
MAX_TOKENS = 400_000


def _dotenv() -> dict[str, str]:
    path = ROOT / ".env"
    if not path.exists():
        return {}
    lines = (line.strip() for line in path.read_text("utf-8").splitlines())
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


_ENV = {**_dotenv(), **{k: v for k, v in os.environ.items() if k.startswith("PATCHPROOF_")}}


def setting(name: str, default: str = "") -> str:
    return _ENV.get(f"PATCHPROOF_{name}") or default


API_KEY = setting("API_KEY") or os.environ.get("NVIDIA_API_KEY", "")
BASE_URL = setting("BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
MODEL = setting("MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
RPM = int(setting("RPM", "35"))
SANDBOXES = int(setting("SANDBOXES", "3"))  # containers at the same time; 1 is kind to a small machine
