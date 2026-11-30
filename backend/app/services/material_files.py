import logging
from pathlib import Path

from fastapi import HTTPException

from app.config import settings
from app.models.material import Material

logger = logging.getLogger(__name__)


def resolve_material_path(material: Material) -> Path | None:
    if not material.stored_path:
        return None
    path = (settings.upload_dir / material.stored_path).resolve()
    upload_root = settings.upload_dir.resolve()
    if upload_root not in path.parents:
        raise HTTPException(status_code=400, detail={"code": "INVALID_FILE_PATH", "message": "文件路径无效"})
    return path


def remove_material_file(stored_path: Path | None) -> None:
    if stored_path:
        try:
            stored_path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Failed to remove stored material file: %s", stored_path, exc_info=True)
