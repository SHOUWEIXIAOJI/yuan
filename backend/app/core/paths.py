"""Path resolution for development and PyInstaller packaging.

In development: app_dir = project root (port-dashboard/backend/)
In PyInstaller onedir: 
  - app_dir = EXE directory (for writable data: DB, uploads)
  - _MEIPASS = EXE_DIR/_internal/ (for read-only bundled: web static files)

All runtime data (DB, uploads) goes under app_dir/data/.
"""
import sys
import os
from pathlib import Path


def is_frozen() -> bool:
    """Check if running in PyInstaller frozen mode."""
    return getattr(sys, 'frozen', False)


def get_app_dir() -> Path:
    """Get the application root directory (for writable data).
    
    - PyInstaller: directory containing the EXE
    - Development: backend/ directory (parent of app/)
    """
    if is_frozen():
        return Path(sys.executable).parent
    # __file__ = backend/app/core/paths.py → .parent.parent.parent = backend/
    return Path(__file__).resolve().parent.parent.parent


def get_meipass() -> Path:
    """Get PyInstaller's _MEIPASS directory (bundled read-only files).
    
    In onedir mode, this is EXE_DIR/_internal/.
    In development, returns get_app_dir().
    """
    if is_frozen():
        return Path(sys._MEIPASS)
    return get_app_dir()


def get_data_dir() -> Path:
    """Get the data directory (DB + uploads). Creates if not exists."""
    d = get_app_dir() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_db_path() -> Path:
    """Get the SQLite database file path."""
    return get_data_dir() / "port_dashboard.db"


def get_uploads_dir() -> Path:
    """Get the uploads directory. Creates if not exists."""
    d = get_data_dir() / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_static_dir() -> Path:
    """Get the frontend static files directory.
    
    - PyInstaller: _MEIPASS/web/ (bundled alongside EXE in _internal/)
    - Development: configured via STATIC_DIR env or ../frontend/vue-app/dist
    """
    if is_frozen():
        return get_meipass() / "web"
    static = os.environ.get("STATIC_DIR", "")
    if static:
        return Path(static)
    # Default dev path
    return get_app_dir().parent / "frontend" / "vue-app" / "dist"
