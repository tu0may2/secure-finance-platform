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


@app.get("/operations", include_in_schema=False)
def operations_page():
    return FileResponse(FRONTEND)


@app.get("/entities", include_in_schema=False)
def entities():
    return FileResponse(Path(__file__).parent / "static" / "entities.html")


class OperationCreate(BaseModel):
    operation_date: date
    amount: Decimal = Field(max_digits=14, decimal_places=2)
    operation_type: str = Field(min_length=2, max_length=40)
    category: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)


class OperationUpdate(OperationCreate):
    pass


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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS counterparties (
                id BIGSERIAL PRIMARY KEY,
                name VARCHAR(250) NOT NULL,
                inn VARCHAR(20) NOT NULL DEFAULT '',
                contact VARCHAR(250) NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS contracts (
                id BIGSERIAL PRIMARY KEY,
                counterparty_id BIGINT NOT NULL REFERENCES counterparties(id) ON DELETE CASCADE,
                number VARCHAR(80) NOT NULL,
                contract_date DATE NOT NULL,
                status VARCHAR(30) NOT NULL DEFAULT 'Активен',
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


@app.delete("/api/operations/{operation_id}")
def delete_operation(operation_id: int):
    with connection() as conn:
        conn.execute("DELETE FROM operations WHERE id=%s", (operation_id,))
    return {"status": "deleted"}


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


class CounterpartyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=250)
    inn: str = Field(default="", max_length=20)
    contact: str = Field(default="", max_length=250)


class ContractCreate(BaseModel):
    counterparty_id: int
    number: str = Field(min_length=1, max_length=80)
    contract_date: date


@app.get("/api/counterparties")
def list_counterparties():
    with connection() as conn:
        rows = conn.execute("""SELECT id, name, inn, contact, created_at FROM counterparties ORDER BY name""").fetchall()
    return [dict(zip(("id", "name", "inn", "contact", "created_at"), row)) for row in rows]


@app.post("/api/counterparties")
def create_counterparty(payload: CounterpartyCreate):
    with connection() as conn:
        row = conn.execute("""INSERT INTO counterparties(name, inn, contact) VALUES (%s,%s,%s) RETURNING id""", (payload.name, payload.inn, payload.contact)).fetchone()
    return {"id": row[0], "status": "created"}


@app.delete("/api/counterparties/{counterparty_id}")
def delete_counterparty(counterparty_id: int):
    with connection() as conn:
        conn.execute("DELETE FROM counterparties WHERE id=%s", (counterparty_id,))
    return {"status": "deleted"}


@app.get("/api/contracts")
def list_contracts():
    with connection() as conn:
        rows = conn.execute("""SELECT c.id, c.counterparty_id, p.name, c.number, c.contract_date, c.status FROM contracts c JOIN counterparties p ON p.id=c.counterparty_id ORDER BY c.contract_date DESC""").fetchall()
    return [dict(zip(("id", "counterparty_id", "counterparty", "number", "contract_date", "status"), row)) for row in rows]


@app.post("/api/contracts")
def create_contract(payload: ContractCreate):
    with connection() as conn:
        row = conn.execute("""INSERT INTO contracts(counterparty_id, number, contract_date) VALUES (%s,%s,%s) RETURNING id""", (payload.counterparty_id, payload.number, payload.contract_date)).fetchone()
    return {"id": row[0], "status": "created"}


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

