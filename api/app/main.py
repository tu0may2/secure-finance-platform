import csv
import io
import os
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal

import psycopg
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://finance@localhost:5432/finance")
app = FastAPI(title="Secure Finance Data Platform", version="0.1.0")
FRONTEND = Path(__file__).parent / "static" / "dashboard.html"

@app.get("/", include_in_schema=False)
def frontend():
    return FileResponse(FRONTEND)


@app.get("/specifications", include_in_schema=False)
def specifications():
    return FileResponse(Path(__file__).parent / "static" / "specifications.html")


class OperationCreate(BaseModel):
    operation_date: date
    amount: Decimal = Field(max_digits=14, decimal_places=2)
    operation_type: str = Field(min_length=2, max_length=40)
    category: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)


def connection():
    return psycopg.connect(DATABASE_URL)


def init_db():
    with connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS operations (
                id BIGSERIAL PRIMARY KEY,
                operation_date DATE NOT NULL,
                amount NUMERIC(14,2) NOT NULL,
                operation_type VARCHAR(40) NOT NULL,
                category VARCHAR(80) NOT NULL,
                description VARCHAR(500) NOT NULL DEFAULT '',
                source VARCHAR(30) NOT NULL DEFAULT 'manual',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_events (
                id BIGSERIAL PRIMARY KEY,
                event_type VARCHAR(80) NOT NULL,
                entity_type VARCHAR(80) NOT NULL,
                entity_id BIGINT,
                details JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)


@app.on_event("startup")
def startup():
    for _ in range(10):
        try:
            init_db()
            return
        except psycopg.OperationalError:
            import time
            time.sleep(2)
    raise RuntimeError("Database is unavailable")


@app.get("/health")
def health():
    with connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "service": "finance-api"}


@app.post("/api/operations")
def create_operation(payload: OperationCreate):
    with connection() as conn:
        row = conn.execute(
            """INSERT INTO operations
            (operation_date, amount, operation_type, category, description)
            VALUES (%s,%s,%s,%s,%s) RETURNING id""",
            (payload.operation_date, payload.amount, payload.operation_type,
             payload.category, payload.description),
        ).fetchone()
        conn.execute(
            "INSERT INTO audit_events(event_type, entity_type, entity_id, details) VALUES (%s,%s,%s,%s)",
            ("operation.created", "operation", row[0], {"source": "manual"}),
        )
    return {"id": row[0], "status": "created", "source": "manual"}


@app.get("/api/operations")
def list_operations(limit: int = 100):
    limit = min(max(limit, 1), 500)
    with connection() as conn:
        rows = conn.execute(
            """SELECT id, operation_date, amount, operation_type, category,
            description, source, created_at FROM operations
            ORDER BY operation_date DESC, id DESC LIMIT %s""", (limit,)
        ).fetchall()
    return [dict(zip(("id", "operation_date", "amount", "operation_type", "category", "description", "source", "created_at"), row)) for row in rows]


@app.get("/api/summary")
def summary():
    with connection() as conn:
        row = conn.execute("""
            SELECT
              COALESCE(SUM(CASE WHEN operation_type IN ('доход','поступление') THEN amount ELSE 0 END), 0),
              COALESCE(SUM(CASE WHEN operation_type IN ('расход','expense') THEN amount ELSE 0 END), 0),
              COUNT(*)
            FROM operations
        """).fetchone()
    income, expenses, count = row
    return {"income": income, "expenses": expenses, "balance": income - expenses, "count": count}


@app.post("/api/operations/import-csv")
async def import_csv(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Поддерживается только CSV")
    content = (await file.read()).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(content))
    required = {"operation_date", "amount", "operation_type", "category"}
    if not required.issubset(set(reader.fieldnames or [])):
        raise HTTPException(400, "Колонки: operation_date, amount, operation_type, category")
    imported = 0
    with connection() as conn:
        for item in reader:
            conn.execute(
                """INSERT INTO operations(operation_date, amount, operation_type, category, description, source)
                VALUES (%s,%s,%s,%s,%s,'csv')""",
                (item["operation_date"], item["amount"], item["operation_type"], item["category"], item.get("description", "")),
            )
            imported += 1
        conn.execute(
            "INSERT INTO audit_events(event_type, entity_type, details) VALUES (%s,%s,%s)",
            ("operations.imported", "operation", {"count": imported, "filename": file.filename}),
        )
    return {"status": "imported", "count": imported, "source": "csv"}

