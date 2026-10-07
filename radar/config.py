"""Sistēmas un kameru konfigurācija (YAML)."""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = Path(os.environ.get("AIRADAR_CONFIG", ROOT / "config"))
CAMERA_DIR = CONFIG_DIR / "cameras"

_ENV = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


def _expand(v):
    if isinstance(v, str):
        return _ENV.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), v)
    if isinstance(v, dict):
        return {k: _expand(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_expand(x) for x in v]
    return v


def load_system() -> dict:
    with open(CONFIG_DIR / "system.yaml", encoding="utf-8") as f:
        cfg = _expand(yaml.safe_load(f))
    data = Path(cfg["system"].get("data_dir") or ROOT / "data")
    if not data.is_absolute():
        data = (ROOT / data).resolve()
    data.mkdir(parents=True, exist_ok=True)
    cfg["system"]["data_dir"] = str(data)
    return cfg


def data_dir(cfg: dict) -> Path:
    return Path(cfg["system"]["data_dir"])


def secret(cfg: dict, name: str) -> bytes:
    """Ierīces slepenās atslēgas (HMAC parakstiem, numuru pseidonimizācijai).
    Tiek ģenerētas pirmajā palaišanā un glabātas datu direktorijā."""
    p = data_dir(cfg) / "keys" / f"{name}.key"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_bytes(secrets.token_bytes(32))
    return p.read_bytes()


def load_cameras() -> dict[str, dict]:
    CAMERA_DIR.mkdir(parents=True, exist_ok=True)
    cams = {}
    for p in sorted(CAMERA_DIR.glob("*.yaml")):
        with open(p, encoding="utf-8") as f:
            c = _expand(yaml.safe_load(f)) or {}
        c.setdefault("id", p.stem)
        cams[c["id"]] = c
    return cams


def save_camera(cam: dict) -> None:
    CAMERA_DIR.mkdir(parents=True, exist_ok=True)
    cid = re.sub(r"[^a-zA-Z0-9_\-]", "_", cam["id"])
    with open(CAMERA_DIR / f"{cid}.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(cam, f, allow_unicode=True, sort_keys=False)


def delete_camera(cid: str) -> None:
    # Tāda pati attīrīšana kā save_camera: "..\\system" nedrīkst izdzēst failu ārpus kameru mapes
    safe = re.sub(r"[^a-zA-Z0-9_\-]", "_", cid)
    p = CAMERA_DIR / f"{safe}.yaml"
    if p.exists():
        p.unlink()
