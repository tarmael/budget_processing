import os
from dataclasses import dataclass, field
from pathlib import Path


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("BUDGIE_DATA_DIR", "data")))
    # Database written by Budgie 1.x. Only ever opened read-only.
    legacy_db: Path = field(
        default_factory=lambda: Path(os.getenv("BUDGIE_LEGACY_DB", "transactions.db"))
    )
    open_registration: bool = field(default_factory=lambda: _flag("BUDGIE_OPEN_REGISTRATION"))
    secure_cookies: bool = field(default_factory=lambda: _flag("BUDGIE_SECURE_COOKIES"))
    static_dir: Path = field(
        default_factory=lambda: Path(__file__).resolve().parent.parent / "frontend" / "dist"
    )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "budgie.db"


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
