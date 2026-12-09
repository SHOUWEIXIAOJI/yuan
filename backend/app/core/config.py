"""Configuration"""
from pydantic_settings import BaseSettings
from typing import List
from app.core.paths import get_db_path


class Settings(BaseSettings):
    # App
    APP_NAME: str = "Port Dashboard"
    APP_VERSION: str = __import__('app.version', fromlist=['__version__']).__version__
    DEBUG: bool = False

    # Database — auto-resolved for dev/PyInstaller
    DATABASE_URL: str = f"sqlite:///{get_db_path()}"

    # CORS
    CORS_ORIGINS: List[str] = ["*"]

    # Frontend static files — auto-resolved for dev/PyInstaller
    STATIC_DIR: str = ""

    # Upload — 单文件上限 50MB（PRD v1.1 D2）
    MAX_UPLOAD_SIZE_MB: int = 50

    class Config:
        env_file = ".env"

    def get_static_dir(self) -> str:
        """Resolve static dir — env override, else auto from paths.py."""
        if self.STATIC_DIR:
            return self.STATIC_DIR
        from app.core.paths import get_static_dir
        return str(get_static_dir())


settings = Settings()
