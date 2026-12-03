"""Application settings loaded from environment variables."""

from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parents[2]


def _parse_csv(raw: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    db_host: str = os.getenv("DB_HOST", "127.0.0.1")
    db_port: int = int(os.getenv("DB_PORT", "5432"))
    db_name: str = os.getenv("DB_NAME", "vehicle_analytics")
    db_user: str = os.getenv("DB_USER", "vehicle_admin")
    db_password: str = os.getenv("DB_PASSWORD", "")
    db_pool_min: int = int(os.getenv("DB_POOL_MIN", "2"))
    db_pool_max: int = int(os.getenv("DB_POOL_MAX", "10"))

    cors_origins: tuple[str, ...] = _parse_csv(
        os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000")
    )
    log_level: str = os.getenv("LOG_LEVEL", "INFO").upper()

    mediamtx_api_url: str = os.getenv("MEDIAMTX_API_URL", "http://127.0.0.1:9997").rstrip("/")
    mediamtx_public_host: str = os.getenv("MEDIAMTX_PUBLIC_HOST", "localhost")
    rtsp_port: int = int(os.getenv("RTSP_PORT", "8554"))
    rtsp_input_path: str = os.getenv("RTSP_INPUT_PATH", "vehicle").strip("/")
    rtsp_output_path: str = os.getenv("RTSP_OUTPUT_PATH", "annotated").strip("/")
    webrtc_port: int = int(os.getenv("WEBRTC_PORT", "8889"))
    hls_port: int = int(os.getenv("HLS_PORT", "8888"))
    default_camera_id: str = os.getenv("CAMERA_ID", "cam_1")
    media_dir: Path = Path(os.getenv("MEDIA_DIR", str(REPO_ROOT / "media")))
    counting_line_config_path: Path = Path(
        os.getenv("COUNTING_LINE_CONFIG", str(REPO_ROOT / "config" / "counting_line.json"))
    )
    skip_db_init: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_host=os.getenv("DB_HOST", "127.0.0.1"),
            db_port=int(os.getenv("DB_PORT", "5432")),
            db_name=os.getenv("DB_NAME", "vehicle_analytics"),
            db_user=os.getenv("DB_USER", "vehicle_admin"),
            db_password=os.getenv("DB_PASSWORD", ""),
            db_pool_min=int(os.getenv("DB_POOL_MIN", "2")),
            db_pool_max=int(os.getenv("DB_POOL_MAX", "10")),
            cors_origins=_parse_csv(
                os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000")
            ),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            mediamtx_api_url=os.getenv("MEDIAMTX_API_URL", "http://127.0.0.1:9997").rstrip("/"),
            mediamtx_public_host=os.getenv("MEDIAMTX_PUBLIC_HOST", "localhost"),
            rtsp_port=int(os.getenv("RTSP_PORT", "8554")),
            rtsp_input_path=os.getenv("RTSP_INPUT_PATH", "vehicle").strip("/"),
            rtsp_output_path=os.getenv("RTSP_OUTPUT_PATH", "annotated").strip("/"),
            webrtc_port=int(os.getenv("WEBRTC_PORT", "8889")),
            hls_port=int(os.getenv("HLS_PORT", "8888")),
            default_camera_id=os.getenv("CAMERA_ID", "cam_1"),
            media_dir=Path(os.getenv("MEDIA_DIR", str(REPO_ROOT / "media"))),
            counting_line_config_path=Path(
                os.getenv("COUNTING_LINE_CONFIG", str(REPO_ROOT / "config" / "counting_line.json"))
            ),
        )
