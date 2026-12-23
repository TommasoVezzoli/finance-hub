import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.schemas import ImportCommitResult
from app.connectors.csv_import import (
    PRESETS,
    ColumnMapping,
    CsvParseError,
    parse_with_preset,
    sniff_rows,
    suggest_mapping,
)
from app.db.models import Account, TransactionSource
from app.db.session import get_db
from app.services.ingest import ingest_transactions
from app.services.savings import update_linked_accounts

router = APIRouter(prefix="/api/import", tags=["import"])


def _parse_mapping(mapping_json: str | None) -> ColumnMapping | None:
    if not mapping_json:
        return None
    try:
        return ColumnMapping(**json.loads(mapping_json))
    except (json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(400, f"Invalid column mapping: {exc}")


@router.get("/presets")
def list_presets():
    return PRESETS


@router.post("/preview")
async def preview(
    file: UploadFile = File(...),
    preset: str = Form("generic"),
    mapping: str | None = Form(None),
):
    content = await file.read()
    try:
        header, rows = sniff_rows(content)
        items = parse_with_preset(preset, content, _parse_mapping(mapping))
    except CsvParseError as exc:
        raise HTTPException(422, str(exc))
    suggested = suggest_mapping(header)
    return {
        "header": header,
        "row_count": len(rows),
        "parsed_count": len(items),
        "suggested_mapping": suggested.__dict__ if suggested else None,
        "sample": [
            {
                "booking_date": tx.booking_date.isoformat(),
                "amount": float(tx.amount),
                "currency": tx.currency,
                "description": tx.description,
                "counterparty": tx.counterparty,
            }
            for tx in items[:20]
        ],
    }


@router.post("/commit", response_model=ImportCommitResult)
async def commit(
    file: UploadFile = File(...),
    account_id: int = Form(...),
    preset: str = Form("generic"),
    mapping: str | None = Form(None),
    db: Session = Depends(get_db),
):
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    content = await file.read()
    try:
        items = parse_with_preset(preset, content, _parse_mapping(mapping))
    except CsvParseError as exc:
        raise HTTPException(422, str(exc))
    inserted = ingest_transactions(db, account, items, TransactionSource.csv)
    update_linked_accounts(db)
    return ImportCommitResult(
        parsed=len(items),
        imported=len(inserted),
        skipped_duplicates=len(items) - len(inserted),
    )
