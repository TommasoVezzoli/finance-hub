"""CSV parsing with provider presets and a generic column-mapping path.

All parsers return NormalizedTransaction lists; ingestion/dedup lives in
app.services.ingest so re-importing overlapping exports is safe.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.services.ingest import NormalizedTransaction

PRESETS = ["paypal", "hype", "trade_republic", "generic"]


@dataclass
class ColumnMapping:
    date_col: str
    amount_col: str
    description_col: str
    counterparty_col: str | None = None
    currency_col: str | None = None
    date_format: str | None = None  # autodetected when None
    decimal_comma: bool | None = None  # autodetected when None
    extra_amount_cols: list[str] = field(default_factory=list)  # e.g. separate debit/credit


class CsvParseError(ValueError):
    pass


def sniff_rows(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """Decode and parse a CSV/TSV, returning (header, rows as dicts)."""
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise CsvParseError("Could not decode file; expected UTF-8 or Latin-1 text")

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise CsvParseError("File has no header row")
    header = [h.strip() for h in reader.fieldnames]
    rows = []
    for raw in reader:
        rows.append({(k or "").strip(): (v or "").strip() for k, v in raw.items()})
    if not rows:
        raise CsvParseError("File contains no data rows")
    return header, rows


def parse_amount(value: str, decimal_comma: bool | None = None) -> Decimal:
    cleaned = re.sub(r"[€$£\s ]", "", value or "")
    if not cleaned or cleaned in {"-", "--"}:
        raise InvalidOperation(f"empty amount: {value!r}")
    if decimal_comma is None:
        # "1.234,56" or "12,30" -> comma decimal; "1,234.56" or "12.30" -> dot decimal
        last_comma, last_dot = cleaned.rfind(","), cleaned.rfind(".")
        if (last_comma == -1) != (last_dot == -1) and _is_thousands_only(cleaned):
            # A single kind of separator followed by groups of exactly three digits
            # ("1.500", "-12,300", "1.234.567") is a thousands separator, not a decimal.
            return Decimal(cleaned.replace(".", "").replace(",", ""))
        decimal_comma = last_comma > last_dot
    if decimal_comma:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    return Decimal(cleaned)


def _is_thousands_only(cleaned: str) -> bool:
    sep = "." if "." in cleaned else ","
    head, *groups = cleaned.lstrip("+-").split(sep)
    return (
        bool(groups)
        and head.isdigit()
        and head not in {"0", ""}
        and len(head) <= 3
        and all(len(g) == 3 and g.isdigit() for g in groups)
    )


_DATE_FORMATS = ["%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%m/%d/%Y"]


def parse_date(value: str, date_format: str | None = None) -> date:
    value = (value or "").strip().split("T")[0].split(" ")[0]
    formats = [date_format] if date_format else _DATE_FORMATS
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise CsvParseError(f"Unrecognized date: {value!r}")


def _find_col(header: list[str], *candidates: str, exact: bool = False) -> str | None:
    lowered = {h.lower(): h for h in header}
    for cand in candidates:
        if cand in lowered:
            return lowered[cand]
    if exact:
        return None
    for cand in candidates:
        for low, original in lowered.items():
            if cand in low:
                return original
    return None


def suggest_mapping(header: list[str]) -> ColumnMapping | None:
    """Best-effort column guess for the generic preset."""
    date_col = _find_col(header, "data contabile", "data operazione", "booking date", "date", "data")
    amount_col = _find_col(header, "importo", "amount", "value", "valore")
    desc_col = _find_col(header, "descrizione", "description", "causale", "note", "details")
    if not (date_col and amount_col):
        return None
    return ColumnMapping(
        date_col=date_col,
        amount_col=amount_col,
        description_col=desc_col or date_col,
        counterparty_col=_find_col(header, "beneficiario", "counterparty", "name", "nome"),
        # Exact match only: Italian bank exports have a "Data Valuta" (value date) column.
        currency_col=_find_col(header, "valuta", "currency", exact=True),
    )


def parse_generic(rows: list[dict[str, str]], mapping: ColumnMapping) -> list[NormalizedTransaction]:
    items = []
    for row in rows:
        raw_amount = row.get(mapping.amount_col, "")
        if not raw_amount and mapping.extra_amount_cols:
            for col in mapping.extra_amount_cols:
                if row.get(col):
                    raw_amount = row[col]
                    break
        try:
            amount = parse_amount(raw_amount, mapping.decimal_comma)
            booking = parse_date(row.get(mapping.date_col, ""), mapping.date_format)
        except (InvalidOperation, CsvParseError):
            continue  # skip summary/footer rows
        items.append(
            NormalizedTransaction(
                booking_date=booking,
                amount=amount,
                currency=_currency(row.get(mapping.currency_col, "") if mapping.currency_col else ""),
                description=row.get(mapping.description_col, ""),
                counterparty=row.get(mapping.counterparty_col, "") or None
                if mapping.counterparty_col
                else None,
            )
        )
    return items


def _currency(value: str) -> str:
    """ISO 4217 code from a cell, falling back to EUR for anything else."""
    value = (value or "").strip().upper()
    return value if re.fullmatch(r"[A-Z]{3}", value) else "EUR"


def parse_paypal(rows: list[dict[str, str]], header: list[str]) -> list[NormalizedTransaction]:
    """PayPal activity export (Data/Date, Nome/Name, Importo/Amount, Valuta/Currency...)."""
    date_col = _find_col(header, "data", "date")
    amount_col = _find_col(header, "netto", "net", "importo", "amount")
    name_col = _find_col(header, "nome", "name")
    type_col = _find_col(header, "descrizione", "tipo", "type", "description")
    currency_col = _find_col(header, "valuta", "currency", exact=True)
    tx_id_col = _find_col(header, "codice transazione", "transaction id")
    if not (date_col and amount_col):
        raise CsvParseError("Not a recognizable PayPal export (missing date/amount columns)")

    items = []
    for row in rows:
        currency = row.get(currency_col, "EUR") if currency_col else "EUR"
        try:
            amount = parse_amount(row.get(amount_col, ""))
            booking = parse_date(row.get(date_col, ""))
        except (InvalidOperation, CsvParseError):
            continue
        kind = row.get(type_col, "") if type_col else ""
        # Skip PayPal's internal currency-conversion double entries.
        if "conversione" in kind.lower() or "currency conversion" in kind.lower():
            continue
        name = row.get(name_col, "") if name_col else ""
        items.append(
            NormalizedTransaction(
                booking_date=booking,
                amount=amount,
                currency=currency or "EUR",
                description=" - ".join(p for p in (kind, name) if p) or "PayPal",
                counterparty=name or None,
                external_id=(row.get(tx_id_col) or None) if tx_id_col else None,
            )
        )
    return items


def parse_hype(rows: list[dict[str, str]], header: list[str]) -> list[NormalizedTransaction]:
    """Hype 'lista movimenti' export."""
    date_col = _find_col(header, "data contabile", "data operazione", "data", "date")
    amount_col = _find_col(header, "importo", "amount")
    desc_col = _find_col(header, "descrizione", "causale", "description", "dettagli")
    if not (date_col and amount_col):
        raise CsvParseError("Not a recognizable Hype export (missing date/amount columns)")
    mapping = ColumnMapping(
        date_col=date_col, amount_col=amount_col, description_col=desc_col or date_col
    )
    return parse_generic(rows, mapping)


def parse_trade_republic(rows: list[dict[str, str]], header: list[str]) -> list[NormalizedTransaction]:
    """Trade Republic transactions export (pytr export_transactions format or app CSV)."""
    date_col = _find_col(header, "csvdate", "date", "data", "datum")
    amount_col = _find_col(header, "csvamount", "value", "amount", "importo", "betrag")
    note_col = _find_col(header, "csvnote", "note", "description", "tipo", "type")
    isin_col = _find_col(header, "isin")
    if not (date_col and amount_col):
        raise CsvParseError("Not a recognizable Trade Republic export (missing date/amount columns)")

    items = []
    for row in rows:
        try:
            amount = parse_amount(row.get(amount_col, ""))
            booking = parse_date(row.get(date_col, ""))
        except (InvalidOperation, CsvParseError):
            continue
        note = row.get(note_col, "") if note_col else ""
        isin = row.get(isin_col, "") if isin_col else ""
        items.append(
            NormalizedTransaction(
                booking_date=booking,
                amount=amount,
                currency="EUR",
                description=" ".join(p for p in (note, isin) if p) or "Trade Republic",
            )
        )
    return items


def parse_with_preset(
    preset: str,
    content: bytes,
    mapping: ColumnMapping | None = None,
) -> list[NormalizedTransaction]:
    header, rows = sniff_rows(content)
    if preset == "paypal":
        return parse_paypal(rows, header)
    if preset == "hype":
        return parse_hype(rows, header)
    if preset == "trade_republic":
        return parse_trade_republic(rows, header)
    if preset == "generic":
        mapping = mapping or suggest_mapping(header)
        if mapping is None:
            raise CsvParseError(
                "Could not auto-detect columns; provide an explicit column mapping"
            )
        return parse_generic(rows, mapping)
    raise CsvParseError(f"Unknown preset: {preset}")
