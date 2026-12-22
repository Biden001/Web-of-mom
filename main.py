from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hmac
import os
from pathlib import Path
import sqlite3
import unicodedata

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse, JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
VN_TZ = timezone(timedelta(hours=7))


def get_db_path() -> Path:
    """Return the SQLite database path, honoring the DB_PATH env override."""
    env_path = os.getenv("DB_PATH")
    if env_path:
        return Path(env_path)
    return BASE_DIR / "data" / "prices.db"


def get_connection() -> sqlite3.Connection:
    """Open a configured SQLite connection with WAL mode and foreign keys."""
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db() -> None:
    """Create database tables and indexes if they do not exist."""
    conn = get_connection()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                barcode TEXT UNIQUE,
                name TEXT NOT NULL,
                name_normalized TEXT NOT NULL,
                unit TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS price_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                price INTEGER NOT NULL CHECK(price >= 0),
                store TEXT NOT NULL DEFAULT '',
                bought_at TEXT NOT NULL,
                FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_price_logs_product_time
                ON price_logs(product_id, bought_at DESC, id DESC);

            CREATE INDEX IF NOT EXISTS idx_products_name_norm
                ON products(name_normalized);
            """
        )
        conn.commit()
    finally:
        conn.close()


def normalize_vi(text: str) -> str:
    """Normalize Vietnamese text to lowercase ASCII without diacritics."""
    cleaned = text.strip().lower().replace("đ", "d").replace("Đ", "d")
    decomposed = unicodedata.normalize("NFD", cleaned)
    stripped = "".join(
        ch for ch in decomposed if unicodedata.category(ch) != "Mn"
    )
    return " ".join(stripped.split())


def now_vn_str() -> str:
    """Return current Vietnam time (UTC+7) formatted as YYYY-MM-DD HH:MM:SS."""
    return datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _build_product_detail(
    conn: sqlite3.Connection, product_row: sqlite3.Row
) -> dict:
    """Assemble product info with latest/previous prices and up to 10 logs."""
    logs = conn.execute(
        """
        SELECT id, price, store, bought_at
        FROM price_logs
        WHERE product_id = ?
        ORDER BY bought_at DESC, id DESC
        LIMIT 10
        """,
        (product_row["id"],),
    ).fetchall()

    history = [
        {
            "id": row["id"],
            "price": row["price"],
            "store": row["store"],
            "bought_at": row["bought_at"],
        }
        for row in logs
    ]

    latest_price = history[0]["price"] if len(history) >= 1 else None
    previous_price = history[1]["price"] if len(history) >= 2 else None

    return {
        "id": product_row["id"],
        "barcode": product_row["barcode"],
        "name": product_row["name"],
        "unit": product_row["unit"],
        "latest_price": latest_price,
        "previous_price": previous_price,
        "history": history,
    }


class ProductCreate(BaseModel):
    barcode: str | None = None
    name: str
    unit: str = ""
    initial_price: int | None = Field(default=None, ge=0)
    store: str = ""


class PriceCreate(BaseModel):
    product_id: int
    price: int = Field(ge=0)
    store: str = ""


class BulkProductDelete(BaseModel):
    product_ids: list[int] = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Sổ Giá Của Mẹ", lifespan=lifespan)
Instrumentator().instrument(app).expose(app)


@app.get("/", include_in_schema=False)
def serve_index():
    """Serve the single-file mobile-first frontend."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check():
    """Verify SQLite database connectivity."""
    conn: sqlite3.Connection | None = None
    try:
        conn = get_connection()
        conn.execute("SELECT 1;").fetchone()
        return {"status": "ok", "db": "connected"}
    except sqlite3.Error:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error", "db": "disconnected"},
        )
    finally:
        if conn is not None:
            conn.close()


@app.get("/api/products/lookup")
def lookup_product(barcode: str = Query(..., min_length=1)):
    """Look up a product by exact barcode."""
    clean_barcode = barcode.strip()
    if not clean_barcode:
        raise HTTPException(status_code=400, detail="Mã vạch không hợp lệ.")

    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, barcode, name, unit FROM products WHERE barcode = ?",
            (clean_barcode,),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=404, detail="Không tìm thấy sản phẩm với mã vạch này."
            )
        return _build_product_detail(conn, row)
    finally:
        conn.close()


@app.get("/api/products/search")
def search_products(q: str = Query(default="")):
    """Search products by accent-insensitive Vietnamese name (up to 20)."""
    norm_q = normalize_vi(q)
    if not norm_q:
        return []

    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                p.id,
                p.barcode,
                p.name,
                p.unit,
                (
                    SELECT pl.price
                    FROM price_logs pl
                    WHERE pl.product_id = p.id
                    ORDER BY pl.bought_at DESC, pl.id DESC
                    LIMIT 1
                ) AS latest_price,
                (
                    SELECT pl.bought_at
                    FROM price_logs pl
                    WHERE pl.product_id = p.id
                    ORDER BY pl.bought_at DESC, pl.id DESC
                    LIMIT 1
                ) AS latest_bought_at,
                (
                    SELECT pl.store
                    FROM price_logs pl
                    WHERE pl.product_id = p.id
                    ORDER BY pl.bought_at DESC, pl.id DESC
                    LIMIT 1
                ) AS latest_store
            FROM products p
            WHERE p.name_normalized LIKE ?
            ORDER BY p.name ASC
            LIMIT 20
            """,
            (f"%{norm_q}%",),
        ).fetchall()

        return [
            {
                "id": row["id"],
                "barcode": row["barcode"],
                "name": row["name"],
                "unit": row["unit"],
                "latest_price": row["latest_price"],
                "latest_bought_at": row["latest_bought_at"],
                "latest_store": row["latest_store"],
            }
            for row in rows
        ]
    finally:
        conn.close()


@app.post("/api/products/bulk-delete")
def bulk_delete_products(payload: BulkProductDelete):
    """Delete selected products and their price history after password check."""
    expected_password = os.getenv("DELETE_PASSWORD")
    if not expected_password:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tính năng xóa chưa được cấu hình mật khẩu trên máy chủ.",
        )
    if not hmac.compare_digest(
        payload.password.encode("utf-8"),
        expected_password.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mật khẩu không đúng.",
        )

    product_ids = list(dict.fromkeys(payload.product_ids))
    placeholders = ",".join("?" for _ in product_ids)
    conn = get_connection()
    try:
        rows = conn.execute(
            f"SELECT id FROM products WHERE id IN ({placeholders})",
            product_ids,
        ).fetchall()
        if {row["id"] for row in rows} != set(product_ids):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Một hoặc nhiều món không còn tồn tại.",
            )

        cursor = conn.execute(
            f"DELETE FROM products WHERE id IN ({placeholders})",
            product_ids,
        )
        conn.commit()
        return {"deleted_count": cursor.rowcount}
    finally:
        conn.close()


@app.get("/api/products/top")
def get_top_products():
    """Return the ten products with the most recorded purchases."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                p.id,
                p.name,
                p.unit,
                COUNT(pl.id) AS purchase_count,
                MAX(pl.bought_at) AS latest_bought_at,
                (
                    SELECT latest.price
                    FROM price_logs AS latest
                    WHERE latest.product_id = p.id
                    ORDER BY latest.bought_at DESC, latest.id DESC
                    LIMIT 1
                ) AS latest_price
            FROM products AS p
            JOIN price_logs AS pl ON pl.product_id = p.id
            GROUP BY p.id
            ORDER BY purchase_count DESC, p.name COLLATE NOCASE ASC, p.id ASC
            LIMIT ?
            """,
            (10,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "unit": row["unit"],
                "purchase_count": row["purchase_count"],
                "latest_bought_at": row["latest_bought_at"],
                "latest_price": row["latest_price"],
            }
            for row in rows
        ]
    finally:
        conn.close()


@app.get("/api/analytics/trends")
def get_purchase_trends():
    """Return daily spending and purchase counts for charting."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                substr(bought_at, 1, 10) AS date,
                SUM(price) AS spending,
                COUNT(*) AS purchases
            FROM price_logs
            GROUP BY substr(bought_at, 1, 10)
            ORDER BY date ASC
            """
        ).fetchall()
        return [
            {
                "date": row["date"],
                "spending": row["spending"],
                "purchases": row["purchases"],
            }
            for row in rows
        ]
    finally:
        conn.close()


@app.get("/api/products/{product_id}")
def get_product_detail(product_id: int):
    """Get product details and up to 10 recent price logs by product ID."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, barcode, name, unit FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=404, detail="Không tìm thấy sản phẩm."
            )
        return _build_product_detail(conn, row)
    finally:
        conn.close()


@app.get("/api/products/{product_id}/history")
def get_product_price_history(product_id: int):
    """Return the full chronological price history for a product chart."""
    conn = get_connection()
    try:
        exists = conn.execute(
            "SELECT id FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        if exists is None:
            raise HTTPException(
                status_code=404, detail="Không tìm thấy sản phẩm."
            )

        rows = conn.execute(
            """
            SELECT id, price, store, bought_at
            FROM price_logs
            WHERE product_id = ?
            ORDER BY bought_at ASC, id ASC
            """,
            (product_id,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "price": row["price"],
                "store": row["store"],
                "bought_at": row["bought_at"],
            }
            for row in rows
        ]
    finally:
        conn.close()


@app.post("/api/products", status_code=status.HTTP_201_CREATED)
def create_product(payload: ProductCreate):
    """Create a new product with optional barcode and initial price log."""
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(
            status_code=422, detail="Tên sản phẩm không được để trống."
        )

    clean_barcode = (
        payload.barcode.strip()
        if payload.barcode and payload.barcode.strip()
        else None
    )
    clean_unit = payload.unit.strip()
    clean_store = payload.store.strip()
    name_norm = normalize_vi(clean_name)

    conn = get_connection()
    try:
        try:
            cursor = conn.execute(
                """
                INSERT INTO products (barcode, name, name_normalized, unit)
                VALUES (?, ?, ?, ?)
                """,
                (clean_barcode, clean_name, name_norm, clean_unit),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Mã vạch này đã tồn tại trong sổ giá.",
            )

        product_id = cursor.lastrowid
        if payload.initial_price is not None:
            conn.execute(
                """
                INSERT INTO price_logs (product_id, price, store, bought_at)
                VALUES (?, ?, ?, ?)
                """,
                (product_id, payload.initial_price, clean_store, now_vn_str()),
            )

        conn.commit()
        row = conn.execute(
            "SELECT id, barcode, name, unit FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()
        return _build_product_detail(conn, row)
    finally:
        conn.close()


@app.post("/api/prices", status_code=status.HTTP_201_CREATED)
def add_price_log(payload: PriceCreate):
    """Append a new price log entry for an existing product."""
    clean_store = payload.store.strip()
    bought_at = now_vn_str()

    conn = get_connection()
    try:
        exists = conn.execute(
            "SELECT id FROM products WHERE id = ?",
            (payload.product_id,),
        ).fetchone()
        if exists is None:
            raise HTTPException(
                status_code=404, detail="Không tìm thấy sản phẩm để lưu giá."
            )

        cursor = conn.execute(
            """
            INSERT INTO price_logs (product_id, price, store, bought_at)
            VALUES (?, ?, ?, ?)
            """,
            (payload.product_id, payload.price, clean_store, bought_at),
        )
        conn.commit()
        return {
            "id": cursor.lastrowid,
            "product_id": payload.product_id,
            "price": payload.price,
            "store": clean_store,
            "bought_at": bought_at,
        }
    finally:
        conn.close()
