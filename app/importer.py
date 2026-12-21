"""Load pipeline output (a JSON list, or JSON Lines) into the database.

Run from the project root:

    python -m app.importer path/to/output.json --dry-run   # check everything, write nothing
    python -m app.importer path/to/output.json             # real import

Safe to run again on the same file: comments already stored are counted as duplicates.
A bad record never stops the import and never leaves half a comment behind: it is
skipped, listed in the report, and written to <file>.rejected.jsonl.
"""
import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.models import Aspect, Comment, Product, ReviewReason
from app.services.ingest import ingest_prediction

# The pipeline may write the long forms; the database only accepts the short ones.
SENTIMENTS = {"pos": "pos", "neu": "neu", "neg": "neg",
              "positive": "pos", "neutral": "neu", "negative": "neg"}


class RecordError(ValueError):
    """One record is unusable; the message says why."""


@dataclass
class Report:
    total: int = 0
    inserted: int = 0
    inserted_needs_review: int = 0
    duplicates: int = 0
    rejected: list = field(default_factory=list)  # (record number, reason, raw record)
    new_aspects: list = field(default_factory=list)
    new_products: list = field(default_factory=list)
    new_review_reasons: list = field(default_factory=list)


# ----------------------------------------------------------------------------- reading
def load_records(path: Path) -> list:
    """Return the records of a .json (list) or .jsonl file. Bad JSON lines become error markers."""
    raw = path.read_text(encoding="utf-8-sig")  # utf-8-sig: tolerates a Windows BOM
    if path.suffix.lower() == ".jsonl":
        records = []
        for n, line in enumerate(raw.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                records.append({"__error__": f"line {n} is not valid JSON ({exc.msg})"})
        return records
    data = json.loads(raw)
    if isinstance(data, dict):
        for key in ("records", "data", "results", "predictions"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]  # a single record
    if not isinstance(data, list):
        raise SystemExit("The file must contain a JSON list of records (or JSON Lines).")
    return data


# --------------------------------------------------------------------------- validation
def _sentiment(value, where: str) -> str:
    key = str(value).strip().lower() if value is not None else ""
    if key not in SENTIMENTS:
        raise RecordError(f"{where}: sentiment '{value}' is not one of pos / neu / neg")
    return SENTIMENTS[key]


def _confidence(value, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise RecordError(f"{where}: confidence '{value}' must be a number between 0 and 1")
    return float(value)


def _text(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f"{where} is missing or empty")
    return value.strip()


def _names(value, where: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise RecordError(f"{where} must be a list of non-empty strings")
    return [v.strip() for v in value]


def validate(rec) -> tuple:
    """Check one record BEFORE touching the database. Returns (payload, commented_at, external_id)."""
    if not isinstance(rec, dict):
        raise RecordError("record is not a JSON object")
    if "__error__" in rec:
        raise RecordError(rec["__error__"])

    payload = {
        "comment": _text(rec.get("comment"), "comment"),
        "model_sentiment": _sentiment(rec.get("model_sentiment"), "model_sentiment"),
        "confidence": _confidence(rec.get("confidence"), "confidence"),
        "products": _names(rec.get("products"), "products"),
        "review_reasons": _names(rec.get("review_reasons"), "review_reasons"),
        "needs_review": bool(rec.get("needs_review", False)),
        "segments": [],
    }
    segments = rec.get("segments") or []
    if not isinstance(segments, list):
        raise RecordError("segments must be a list")
    for i, seg in enumerate(segments, start=1):
        if not isinstance(seg, dict):
            raise RecordError(f"segment {i} is not an object")
        where = f"segment {i}"
        payload["segments"].append({
            "aspect": _text(seg.get("aspect"), f"{where} aspect"),
            "text": _text(seg.get("text"), f"{where} text"),
            "sentiment": _sentiment(seg.get("sentiment"), where),
            "confidence": _confidence(seg.get("confidence"), where),
        })

    commented_at = None
    if rec.get("commented_at"):
        try:
            commented_at = datetime.fromisoformat(str(rec["commented_at"]).replace("Z", "+00:00"))
        except ValueError:
            raise RecordError(f"commented_at '{rec['commented_at']}' is not an ISO date (2026-12-01T09:30:00)")
    external_id = str(rec["external_id"]).strip() if rec.get("external_id") not in (None, "") else None
    return payload, commented_at, external_id


# ------------------------------------------------------------------------------ import
def _names_in(session: Session, model) -> set:
    return set(session.scalars(select(model.name)))


def import_records(session: Session, records: list) -> Report:
    """Store every valid record. Does not commit: the caller commits (real run) or rolls back (dry run)."""
    report = Report(total=len(records))
    before = {m: _names_in(session, m) for m in (Aspect, Product, ReviewReason)}

    for number, rec in enumerate(records, start=1):
        try:
            payload, commented_at, external_id = validate(rec)
        except RecordError as exc:
            report.rejected.append((number, str(exc), rec))
            continue
        try:
            with session.begin_nested():  # savepoint: a failure removes only this record
                comment, created = ingest_prediction(session, payload, commented_at, external_id)
        except DBAPIError as exc:
            report.rejected.append((number, f"database refused it: {str(exc.orig).splitlines()[0]}", rec))
            continue
        if created:
            report.inserted += 1
            report.inserted_needs_review += comment.review_status == "needs_review"
        else:
            report.duplicates += 1

    for model, attr in ((Aspect, "new_aspects"), (Product, "new_products"), (ReviewReason, "new_review_reasons")):
        setattr(report, attr, sorted(_names_in(session, model) - before[model]))
    return report


# ----------------------------------------------------------------------------------- CLI
def print_report(report: Report, dry_run: bool, total_in_db: int) -> None:
    print("\n=== Import report" + (" (DRY RUN: nothing was written)" if dry_run else "") + " ===")
    print(f"records in file        : {report.total}")
    print(f"inserted               : {report.inserted}  (of which flagged needs_review: {report.inserted_needs_review})")
    print(f"already in database    : {report.duplicates}  (duplicates, skipped)")
    print(f"rejected               : {len(report.rejected)}")
    for number, reason, _ in report.rejected[:20]:
        print(f"   record {number}: {reason}")
    if len(report.rejected) > 20:
        print(f"   ... and {len(report.rejected) - 20} more (see the .rejected.jsonl file)")
    for label, names in (("NEW aspects", report.new_aspects), ("NEW products", report.new_products),
                         ("NEW review reasons", report.new_review_reasons)):
        if names:
            print(f"{label} created from the data (check spelling / merge variants): {', '.join(names)}")
    print(f"comments in database   : {total_in_db}" + (" (before this dry run)" if dry_run else ""))
    ok = report.inserted + report.duplicates + len(report.rejected) == report.total
    print("check: inserted + duplicates + rejected == records in file ->", "OK" if ok else "MISMATCH")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # Arabic text in Windows consoles
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Import pipeline output into the database.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="validate and report, write nothing")
    args = parser.parse_args(argv)

    from app.db.session import SessionLocal  # imported late so tests can import this module without a DB

    records = load_records(args.file)
    with SessionLocal() as session:
        before = session.scalar(select(func.count()).select_from(Comment))
        report = import_records(session, records)
        if args.dry_run:
            session.rollback()
        else:
            session.commit()
    print_report(report, args.dry_run, before if args.dry_run else before + report.inserted)

    if report.rejected:
        out = args.file.with_suffix(".rejected.jsonl")
        with out.open("w", encoding="utf-8") as fh:
            for number, reason, rec in report.rejected:
                fh.write(json.dumps({"record": number, "reason": reason, "data": rec}, ensure_ascii=False) + "\n")
        print(f"rejected records written to {out}")
    return 1 if report.rejected else 0


if __name__ == "__main__":
    raise SystemExit(main())