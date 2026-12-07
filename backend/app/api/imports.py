"""CSV import API endpoints."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_admin, get_current_user
from app.core.config import Settings, get_settings, resolve_repo_data_dir
from app.db.session import get_db
from app.models.importing import ImportBatch
from app.models.user import User
from app.schemas.importing import ImportBatchOut, ImportDirRequest
from app.services.importer import (
    CsvInput,
    ImportValidationError,
    classify_csv_payload,
    import_csv_inputs,
    import_directory,
)

router = APIRouter(prefix="/api/imports", tags=["imports"])
logger = logging.getLogger(__name__)


def _read_csv(upload: UploadFile, filename: str, limit: int) -> bytes:
    content = bytearray()
    if upload.size is None or upload.size <= limit:
        while chunk := upload.file.read(min(64 * 1024, limit - len(content) + 1)):
            content.extend(chunk)
            if len(content) > limit:
                break
        else:
            return bytes(content)
    raise HTTPException(
        status_code=413,
        detail=f"File {filename} exceeds max upload limit ({limit} bytes)",
    )


def _batch_response(db: Session, batch: ImportBatch) -> ImportBatchOut:
    logger.info("import batch id=%s source=%s counts=%s", batch.id, batch.source, batch.summary)
    loaded = db.scalar(
        select(ImportBatch)
        .options(selectinload(ImportBatch.issues))
        .where(ImportBatch.id == batch.id)
    )
    return ImportBatchOut.model_validate(loaded)


@router.post("", response_model=ImportBatchOut)
def upload_csv_import(
    files: list[UploadFile] = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ImportBatchOut:
    """Import 1-4 multipart CSV files in accounts -> claims -> payments -> activities order."""
    inputs: list[CsvInput] = []
    categories: set[str] = set()

    # FastAPI closes all multipart uploads when the request exits.
    for upload in files:
        raw_bytes = _read_csv(upload, upload.filename or "files", settings.max_upload_file_bytes)
        filename = upload.filename or "files.csv"
        category = classify_csv_payload(filename, raw_bytes, field_name="files")
        if category is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Unrecognized CSV {filename!r}; expected accounts, claims, payments, or "
                    "activities in the filename or header row."
                ),
            )
        if category in categories:
            raise HTTPException(status_code=422, detail=f"Duplicate CSV category provided: {category}")
        categories.add(category)
        inputs.append(CsvInput(category=category, filename=filename, content=raw_bytes))

    try:
        batch = import_csv_inputs(
            db,
            inputs,
            source="api",
            triggered_by_user_id=current_user.id,
        )
    except ImportValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return _batch_response(db, batch)


@router.post("/dir", response_model=ImportBatchOut)
def import_from_directory(
    payload: ImportDirRequest | None = None,
    current_user: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> ImportBatchOut:
    """Run the unified directory importer (CLI parity)."""
    data_dir = resolve_repo_data_dir().resolve()
    target_dir = data_dir
    if payload and payload.path and payload.path.strip():
        try:
            target_dir = Path(payload.path).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="Import directory path could not be resolved.") from exc

        repo_root = Path(__file__).resolve().parents[3]
        if target_dir != data_dir and repo_root not in target_dir.parents:
            raise HTTPException(
                status_code=422,
                detail="Import path must be the default data directory or a subdirectory of the repository.",
            )

    if not target_dir.is_dir():
        raise HTTPException(status_code=422, detail="Import path is not an existing directory.")

    try:
        batch = import_directory(
            db,
            target_dir,
            source="api_dir",
            triggered_by_user_id=current_user.id,
        )
    except ImportValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return _batch_response(db, batch)


@router.get("/batches", response_model=list[ImportBatchOut])
def list_import_batches(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ImportBatchOut]:
    """List recent import batches and their issues."""
    batches = db.scalars(
        select(ImportBatch)
        .options(selectinload(ImportBatch.issues))
        .order_by(ImportBatch.id.desc())
        .limit(25)
    ).all()
    return [ImportBatchOut.model_validate(b) for b in batches]
