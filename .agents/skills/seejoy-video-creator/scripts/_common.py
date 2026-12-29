#!/usr/bin/env python3
"""Shared cross-platform path resolution, .env loading, and media helpers for SEE JOY video scripts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

EXPECTED_LOGO_SHA256 = "d03004fc92d79cac47101ebe4642a17e8f4487e08d9829ab1233bf7cef2afaa3"
DEFAULT_VIDEO_API_BASE_URL = "https://social-media.connexup-uat.net"
DEFAULT_SEEJOY_MERCHANT_ID = "f0750173-0113-464d-bb90-cbebb9c08ba7"
VIDEO_CLIPS_SEARCH_PATH = "/api/video/clips/search"

FONT_FILES: Dict[str, str] = {
    "sans_primary": "PlusJakartaSans-Bold.ttf",
    "sans_sub": "PlusJakartaSans-SemiBold.ttf",
    "serif_accent": "Lora-BoldItalic.ttf",
    "serif_bold": "Lora-Bold.ttf",
    "serif_festive": "PlayfairDisplay-BoldItalic.ttf",
}


def get_skill_dir() -> Path:
    """Return `.agents/skills/seejoy-video-creator` directory."""
    return Path(__file__).resolve().parent.parent


def get_repo_root() -> Path:
    """Return repository root containing `ledger/` and `.agents/`."""
    cur = get_skill_dir()
    for parent in [cur, *cur.parents]:
        if (parent / "ledger").is_dir() and (parent / ".agents").is_dir():
            return parent
    # Fallback: scripts -> skill -> skills -> .agents -> repo_root
    return get_skill_dir().parent.parent.parent


def get_assets_dir() -> Path:
    return get_skill_dir() / "assets"


def get_references_dir() -> Path:
    return get_skill_dir() / "references"


def get_ledger_dir() -> Path:
    return get_repo_root() / "ledger"


def get_cache_dir() -> Path:
    d = get_repo_root() / ".cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_outputs_dir() -> Path:
    d = get_repo_root() / "outputs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_logo_path() -> Path:
    return get_assets_dir() / "logo" / "SEEJOY_White.png"


def get_authorized_models_dir() -> Path:
    return get_assets_dir() / "authorized_models"


def get_fonts_dir() -> Path:
    return get_assets_dir() / "fonts"


def get_font_path(style: str = "sans_primary") -> Path:
    fname = FONT_FILES.get(style, FONT_FILES["sans_primary"])
    p = get_fonts_dir() / fname
    if not p.is_file():
        raise FileNotFoundError(f"Bundled font missing: {p}")
    return p


def get_bgm_dir() -> Path:
    return get_assets_dir() / "bgm"


def load_bgm_catalog() -> Dict[str, Any]:
    path = get_bgm_dir() / "bgm_catalog.json"
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_bgm_track(track_id: str) -> Tuple[Path, Dict[str, Any]]:
    cat = load_bgm_catalog()
    for tr in cat.get("tracks", []):
        if tr.get("id") == track_id:
            p = get_bgm_dir() / tr["file"]
            if not p.is_file():
                raise FileNotFoundError(f"BGM file missing: {p}")
            return p, tr
    available = [t.get("id") for t in cat.get("tracks", [])]
    raise ValueError(f"Unknown BGM track_id '{track_id}'. Available: {available}")


def load_dotenv(env_path: Optional[Path] = None) -> Dict[str, str]:
    """Parse simple KEY=VALUE lines from repo `.env` without overriding explicit OS env vars."""
    path = env_path or (get_repo_root() / ".env")
    loaded: Dict[str, str] = {}
    if not path.is_file():
        return loaded
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
            v = v[1:-1]
        loaded[k] = v
        if k not in os.environ:
            os.environ[k] = v
    return loaded


def get_env(key: str, default: Optional[str] = None) -> Optional[str]:
    load_dotenv()
    val = os.environ.get(key)
    if val is None or val.strip() == "":
        return default
    return val.strip()


def get_video_api_base_url(override: Optional[str] = None) -> str:
    """Resolve video API base URL (CLI override -> VIDEO_API_BASE_URL -> legacy OA_API_BASE_URL -> default)."""
    if override and override.strip():
        return override.strip().rstrip("/")
    val = get_env("VIDEO_API_BASE_URL") or get_env("OA_API_BASE_URL") or DEFAULT_VIDEO_API_BASE_URL
    return val.rstrip("/")


def get_video_api_key(override: Optional[str] = None) -> Optional[str]:
    """Resolve optional video API key (CLI override -> VIDEO_API_KEY -> legacy OA_VIDEO_API_KEY)."""
    if override is not None:
        cleaned = override.strip()
        return cleaned or None
    return get_env("VIDEO_API_KEY") or get_env("OA_VIDEO_API_KEY")


def get_merchant_id(override: Optional[str] = None) -> str:
    """Resolve target merchant ID (CLI override -> SEEJOY_MERCHANT_ID -> default SEE JOY UUID)."""
    if override and override.strip():
        return override.strip()
    return get_env("SEEJOY_MERCHANT_ID") or DEFAULT_SEEJOY_MERCHANT_ID


def build_video_api_headers(merchant_id: str, api_key: Optional[str] = None) -> Dict[str, str]:
    """Build HTTP headers for Video Clips API; attach x-video-api-key only when non-empty."""
    headers: Dict[str, str] = {
        "x-merchant-id": merchant_id,
        "Content-Type": "application/json",
    }
    resolved_key = get_video_api_key(api_key)
    if resolved_key:
        headers["x-video-api-key"] = resolved_key
    return headers


def build_video_clips_search_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}{VIDEO_CLIPS_SEARCH_PATH}"


def should_force_system_proxy() -> bool:
    """Return True when VIDEO_HTTP_USE_PROXY explicitly forces system proxy (trust_env=True)."""
    val = (get_env("VIDEO_HTTP_USE_PROXY") or "").strip().lower()
    return val in ("1", "true", "yes", "on")


def request_with_proxy_fallback(
    method: str,
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    json: Any = None,
    params: Any = None,
    timeout: float = 30.0,
    follow_redirects: bool = True,
) -> Any:
    """Send an HTTP request preferring direct (trust_env=False), falling back to system proxy on connect/timeout errors."""
    import httpx

    if should_force_system_proxy():
        with httpx.Client(trust_env=True, follow_redirects=follow_redirects, timeout=timeout) as client:
            return client.request(method, url, headers=headers, json=json, params=params)

    try:
        with httpx.Client(trust_env=False, follow_redirects=follow_redirects, timeout=timeout) as client:
            return client.request(method, url, headers=headers, json=json, params=params)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException):
        with httpx.Client(trust_env=True, follow_redirects=follow_redirects, timeout=timeout) as client:
            return client.request(method, url, headers=headers, json=json, params=params)


def _stream_download_once(
    url: str,
    tmp_path: Path,
    *,
    trust_env: bool,
    timeout: float,
    chunk_size: int,
    follow_redirects: bool,
) -> None:
    import httpx

    with httpx.Client(trust_env=trust_env, follow_redirects=follow_redirects, timeout=timeout) as client:
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            with tmp_path.open("wb") as f:
                for chunk in resp.iter_bytes(chunk_size=chunk_size):
                    f.write(chunk)


def stream_download_with_proxy_fallback(
    url: str,
    dest: Path,
    *,
    timeout: float = 120.0,
    chunk_size: int = 131072,
    follow_redirects: bool = True,
) -> Path:
    """Stream-download a URL to dest via atomic .part rename, preferring direct with automatic proxy fallback."""
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    try:
        if should_force_system_proxy():
            _stream_download_once(
                url, tmp, trust_env=True, timeout=timeout, chunk_size=chunk_size, follow_redirects=follow_redirects
            )
        else:
            try:
                _stream_download_once(
                    url, tmp, trust_env=False, timeout=timeout, chunk_size=chunk_size, follow_redirects=follow_redirects
                )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException):
                if tmp.exists():
                    tmp.unlink()
                _stream_download_once(
                    url, tmp, trust_env=True, timeout=timeout, chunk_size=chunk_size, follow_redirects=follow_redirects
                )
        tmp.replace(dest)
        return dest
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def find_binary(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise FileNotFoundError(
            f"Required binary '{name}' not found in PATH. Install FFmpeg and ensure '{name}' is on PATH."
        )
    return found


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_official_logo() -> Tuple[Path, str]:
    p = get_logo_path()
    if not p.is_file():
        raise FileNotFoundError(f"Official logo missing: {p}")
    digest = sha256_file(p)
    if digest != EXPECTED_LOGO_SHA256:
        raise ValueError(
            f"Official logo SHA-256 mismatch: {digest} != {EXPECTED_LOGO_SHA256}"
        )
    return p, digest


def resolve_input_path(path_str: str, base_dir: Optional[Path] = None) -> Path:
    """Resolve a path relative to base_dir or repo root while preserving absolute paths if given."""
    p = Path(path_str)
    if p.is_absolute():
        return p
    if base_dir is not None:
        cand = (base_dir / p).resolve()
        if cand.exists():
            return cand
    return (get_repo_root() / p).resolve()


def parse_fraction(frac: str) -> float:
    if not frac or frac == "0/0":
        return 0.0
    if "/" in frac:
        n, d = frac.split("/", 1)
        dn = float(d)
        return float(n) / dn if dn else 0.0
    return float(frac)


def ffprobe_media(path: Path) -> Dict[str, Any]:
    ffprobe = find_binary("ffprobe")
    out = subprocess.check_output(
        [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        text=True,
    )
    data = json.loads(out)
    v_streams = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    a_streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    v = v_streams[0] if v_streams else {}
    rotation = 0
    tags = v.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = int(float(tags["rotate"])) % 360
        except ValueError:
            rotation = 0
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rotation = int(float(sd["rotation"])) % 360
            except ValueError:
                pass
    w = int(v.get("width", 0))
    h = int(v.get("height", 0))
    disp_w, disp_h = (h, w) if rotation in (90, 270) else (w, h)
    r_fps = parse_fraction(v.get("r_frame_rate", "0/1"))
    avg_fps = parse_fraction(v.get("avg_frame_rate", "0/1"))
    true_fps = avg_fps if avg_fps > 1.0 else r_fps
    pix_fmt = v.get("pix_fmt", "")
    trc = (v.get("color_transfer") or "").lower()
    prim = (v.get("color_primaries") or "").lower()
    space = (v.get("color_space") or "").lower()
    is_hdr = trc in ("arib-std-b67", "smpte2084") or prim == "bt2020" or "10" in pix_fmt
    dur = float(v.get("duration") or data.get("format", {}).get("duration") or 0.0)
    return {
        "path": str(path),
        "width": w,
        "height": h,
        "display_width": disp_w,
        "display_height": disp_h,
        "rotation": rotation,
        "r_frame_rate": v.get("r_frame_rate"),
        "avg_frame_rate": v.get("avg_frame_rate"),
        "true_fps": round(true_fps, 4),
        "duration_sec": round(dur, 4),
        "codec_name": v.get("codec_name"),
        "pix_fmt": pix_fmt,
        "color_space": space or None,
        "color_primaries": prim or None,
        "color_transfer": trc or None,
        "is_hdr": is_hdr,
        "has_audio": len(a_streams) > 0,
        "audio_streams": len(a_streams),
        "raw": data,
    }


def ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass
