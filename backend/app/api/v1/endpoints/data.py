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
    
    # Validate extension
    ext = os.path.splitext(fixed_filename)[1].lower()
    if ext not in (".xls", ".xlsx"):
        return error(40002, f"文件格式不支持: {ext}，仅支持 .xls / .xlsx")

    # Validate size (read content length)
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    logger.info(f"File size: {size_mb:.2f}MB")
    if size_mb > settings.MAX_UPLOAD_SIZE_MB:
        return error(40003, f"文件过大: {size_mb:.1f}MB，最大 {settings.MAX_UPLOAD_SIZE_MB}MB")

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
    
    # Validate extension
    ext = os.path.splitext(fixed_filename)[1].lower()
    if ext not in (".xls", ".xlsx"):
        return error(40002, f"文件格式不支持: {ext}，仅支持 .xls / .xlsx")

    # Validate size
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > settings.MAX_UPLOAD_SIZE_MB:
        return error(40003, f"文件过大: {size_mb:.1f}MB")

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
