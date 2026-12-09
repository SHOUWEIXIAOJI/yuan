"""Data import endpoints — upload, list, delete."""
import os
import logging
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Query, BackgroundTasks
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.database import get_db, SessionLocal
from app.core.response import success, error, paged
from app.core.config import settings
# Use optimized service for better performance
from app.services.data_service_optimized import DataImportServiceOptimized as DataImportService
from app.utils.excel_parser import ExcelParseError, fix_encoding
from app.utils import upload_guard

logger = logging.getLogger(__name__)
router = APIRouter()

# Upload directory — auto-resolved for dev/PyInstaller
from app.core.paths import get_uploads_dir
UPLOAD_DIR = str(get_uploads_dir())

# Thread pool for CPU-intensive tasks
executor = ThreadPoolExecutor(max_workers=2)

# In-memory job status storage (use Redis in production)
import_jobs = {}


def _import_in_thread(temp_path: str, import_id: int, job_id: str = None):
    """Run import in a separate thread with its own DB session."""
    db = SessionLocal()
    try:
        if job_id:
            import_jobs[job_id]["status"] = "processing"
        
        service = DataImportService(db)
        result = service.import_file(temp_path, import_id=import_id)
        
        if job_id:
            import_jobs[job_id]["status"] = "completed"
            import_jobs[job_id]["result"] = result
        
        logger.info(f"Background import completed: {result}")
        # U1: 分析完成事件 → 通知中心 + 可选微信推送（失败不影响主流程）
        try:
            from app.portal.events import emit as emit_event
            from app.portal.push import redact
            # 从 result 中提取可读摘要，字段缺失时降级为通用文案
            rows = 0
            if hasattr(result, "get"):
                for key in ("rows", "total_rows", "imported", "count"):
                    v = result.get(key)
                    if isinstance(v, int):
                        rows = v
                        break
            emit_event(
                "analysis_done",
                "数据分析完成",
                "数据文件导入完成%s，可在数据分析平台查看最新结果。" %
                ("，共 %d 行" % rows if rows else ""),
                dedup_key="analysis_%s" % import_id,
            )
        except Exception as e:
            logger.warning("[Event] 分析完成事件写入失败（忽略）: %s", redact(str(e)))
        return result
    except Exception as e:
        logger.exception(f"Background import failed: {e}")
        if job_id:
            import_jobs[job_id]["status"] = "failed"
            import_jobs[job_id]["error"] = str(e)
        raise
    finally:
        db.close()
        # Cleanup temp file
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass


@router.post("/upload")
async def upload_data(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    """Upload Excel file, parse and import into database."""
    start_time = time.time()
    # Fix filename encoding
    original_filename = file.filename
    fixed_filename = fix_encoding(file.filename)
    logger.info(f"Starting upload: {original_filename} -> {fixed_filename}")
    
    # Validate extension + content magic (S2: 服务端校验，防伪装扩展名)
    try:
        ext = upload_guard.check_extension(fixed_filename)
    except ValueError as e:
        return error(40002, str(e))

    # Validate size (read content length)
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    logger.info(f"File size: {size_mb:.2f}MB")
    if size_mb > settings.MAX_UPLOAD_SIZE_MB:
        return JSONResponse(status_code=413, content={"code": 40003, "message": "文件超过 %dMB 限制" % settings.MAX_UPLOAD_SIZE_MB, "data": None})
    try:
        upload_guard.check_content(content, ext)
    except ValueError as e:
        return error(40002, str(e))

    # Save to temp file with timestamp to avoid collision
    timestamp = int(time.time() * 1000)
    base, ex = os.path.splitext(fixed_filename)
    temp_filename = f"{base}_{timestamp}{ex}"
    temp_path = os.path.join(UPLOAD_DIR, temp_filename)

    with open(temp_path, "wb") as f:
        f.write(content)
    logger.info(f"Saved temp file: {temp_path}")

    # Import
    try:
        service = DataImportService(db)
        result = service.import_file(temp_path, original_filename=fixed_filename)
        elapsed = time.time() - start_time
        logger.info(f"Import completed in {elapsed:.2f}s: {result}")
        return success(result)
    except ExcelParseError as e:
        logger.error(f"Parse error: {e}")
        return error(40004, str(e))
    except Exception as e:
        logger.exception(f"Import error: {e}")
        return error(50001, f"服务器内部错误: {str(e)[:200]}")
    finally:
        # Cleanup temp file
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
                logger.info(f"Cleaned up temp file: {temp_path}")
            except Exception as e:
                logger.warning(f"Failed to cleanup temp file: {e}")


@router.post("/upload-async")
async def upload_data_async(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """Upload Excel file and process in background. Returns immediately with job ID."""
    import uuid
    
    job_id = str(uuid.uuid4())[:8]
    # Fix filename encoding
    original_filename = file.filename
    fixed_filename = fix_encoding(file.filename)
    logger.info(f"[Async Upload] Starting job {job_id}: {original_filename} -> {fixed_filename}")
    
    # Validate extension + content magic (S2)
    try:
        ext = upload_guard.check_extension(fixed_filename)
    except ValueError as e:
        return error(40002, str(e))

    # Validate size
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > settings.MAX_UPLOAD_SIZE_MB:
        return JSONResponse(status_code=413, content={"code": 40003, "message": "文件超过 %dMB 限制" % settings.MAX_UPLOAD_SIZE_MB, "data": None})
    try:
        upload_guard.check_content(content, ext)
    except ValueError as e:
        return error(40002, str(e))

    # Save temp file
    timestamp = int(time.time() * 1000)
    base, ex = os.path.splitext(fixed_filename)
    temp_filename = f"{base}_{timestamp}{ex}"
    temp_path = os.path.join(UPLOAD_DIR, temp_filename)

    with open(temp_path, "wb") as f:
        f.write(content)

    # Create import record with fixed filename
    service = DataImportService(db)
    record = service.create_import_record(fixed_filename, len(content))
    
    # Initialize job status
    import_jobs[job_id] = {
        "job_id": job_id,
        "import_id": record.id,
        "status": "pending",
        "filename": file.filename,
        "created_at": time.time(),
    }
    
    # Start background processing
    loop = asyncio.get_event_loop()
    loop.run_in_executor(executor, _import_in_thread, temp_path, record.id, job_id)
    
    logger.info(f"[Async Upload] Job {job_id} queued, import_id={record.id}")
    
    return success({
        "job_id": job_id,
        "import_id": record.id,
        "status": "pending",
        "filename": file.filename,
        "message": "文件已接收，正在后台处理，请通过 /data/job/{job_id} 查询进度"
    })


@router.get("/job/{job_id}")
async def get_job_status(job_id: str):
    """Get async import job status."""
    if job_id not in import_jobs:
        return error(40401, f"任务不存在: {job_id}")
    
    job = import_jobs[job_id]
    return success({
        "job_id": job["job_id"],
        "import_id": job["import_id"],
        "status": job["status"],
        "filename": job["filename"],
        "result": job.get("result"),
        "error": job.get("error"),
    })


@router.get("/imports")
async def list_imports(
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """List import history."""
    service = DataImportService(db)
    result = service.get_imports(page=page, page_size=pageSize)
    return paged(
        result["list"], result["total"], result["page"], result["pageSize"]
    )


@router.delete("/imports/{import_id}")
async def delete_import(import_id: int, db: Session = Depends(get_db)):
    """Delete an import record and its associated data."""
    service = DataImportService(db)
    ok = service.delete_import(import_id)
    if not ok:
        return error(40401, f"导入记录不存在: {import_id}")
    return success(None)
