import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import string
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "gamemode.db"
STATIC_DIR = BASE_DIR / "static"
DOWNLOADS_DIR = BASE_DIR / "downloads"
DOWNLOADS_DIR.mkdir(exist_ok=True)

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
LICENSE_HMAC_SECRET = os.environ.get("LICENSE_HMAC_SECRET", "GM_COMMERCIAL_HMAC_SECRET_2026_V3_LOCKED")
ADMIN_TOKENS = set()

app = FastAPI(title="Game Mode License & Auto-Payment Server", version="2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return now_utc().isoformat()


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_db()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS plans (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            duration_hours INTEGER NOT NULL,
            price_vnd INTEGER NOT NULL,
            free_first_time INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS license_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key_code TEXT UNIQUE NOT NULL,
            plan_id TEXT NOT NULL,
            duration_hours INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'unused',
            device_id TEXT,
            is_free_trial INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            activated_at TEXT,
            expires_at TEXT,
            note TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS trial_claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL,
            plan_id TEXT NOT NULL,
            key_code TEXT NOT NULL,
            claimed_at TEXT NOT NULL,
            UNIQUE(device_id, plan_id)
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_code TEXT UNIQUE NOT NULL,
            plan_id TEXT NOT NULL,
            device_id TEXT DEFAULT '',
            customer_name TEXT DEFAULT '',
            customer_contact TEXT DEFAULT '',
            amount_vnd INTEGER NOT NULL,
            is_free_trial INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            key_code TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS settings (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS webhook_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            order_code TEXT DEFAULT '',
            amount_vnd INTEGER DEFAULT 0,
            content TEXT DEFAULT '',
            result TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    default_plans = [
        ("day", "Gói Ngày (24 giờ)", "Trải nghiệm tối ưu sâu Shizuku & Anti-Ban trong 24 giờ", 24, 15000, 1),
        ("month", "Gói Tháng (30 ngày)", "Phổ biến nhất • Tối ưu toàn diện suốt 30 ngày", 720, 99000, 1),
        ("year", "Gói Năm (365 ngày)", "Tiết kiệm tối đa • Toàn quyền sử dụng & cập nhật 1 năm", 8760, 599000, 0),
    ]
    for p in default_plans:
        cur.execute(
            "INSERT OR IGNORE INTO plans (id, name, description, duration_hours, price_vnd, free_first_time) VALUES (?, ?, ?, ?, ?, ?)",
            p,
        )

    default_settings = {
        "bank_id": "MB",
        "bank_account": "",
        "bank_owner": "",
        "webhook_secret": "GM_WEBHOOK_SECRET_2026",
        "android_version": "3.0 (Commercial)",
    }
    for k, v in default_settings.items():
        cur.execute("INSERT OR IGNORE INTO settings (k, v) VALUES (?, ?)", (k, v))

    conn.commit()
    conn.close()


init_db()


def get_settings(conn: sqlite3.Connection) -> Dict[str, str]:
    rows = conn.execute("SELECT k, v FROM settings").fetchall()
    return {r["k"]: r["v"] for r in rows}


def sign_license_response(key_code: str, device_id: str, expires_at: str, ts: int) -> str:
    payload = f"{key_code}|{device_id}|{expires_at}|{ts}".encode("utf-8")
    return hmac.new(LICENSE_HMAC_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def gen_key_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    parts = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return f"GMPRO-{'-'.join(parts)}"


def gen_order_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "ORD" + "".join(secrets.choice(alphabet) for _ in range(6))


def extract_order_code(text: str) -> Optional[str]:
    if not text:
        return None
    m = re.search(r"ORD[-_ ]?([A-Z0-9]{6})", text.upper())
    if not m:
        return None
    raw = m.group(1)
    return raw


def require_admin(x_admin_token: Optional[str] = Header(default=None)):
    if not x_admin_token or x_admin_token not in ADMIN_TOKENS:
        raise HTTPException(status_code=401, detail="Chưa đăng nhập Admin hoặc phiên đã hết hạn")


def approve_order_internal(conn: sqlite3.Connection, order: sqlite3.Row, source_note: str) -> str:
    if order["status"] == "approved" and order["key_code"]:
        return order["key_code"]
    plan = conn.execute("SELECT * FROM plans WHERE id=?", (order["plan_id"],)).fetchone()
    key_code = gen_key_code()
    now = iso_now()
    conn.execute(
        """
        INSERT INTO license_keys (key_code, plan_id, duration_hours, status, device_id, is_free_trial, created_at, note)
        VALUES (?, ?, ?, 'unused', ?, 0, ?, ?)
        """,
        (key_code, plan["id"], plan["duration_hours"], order["device_id"] or None, now, f"{source_note} | {order['order_code']} - {order['customer_name']}"),
    )
    conn.execute(
        "UPDATE orders SET status='approved', key_code=?, updated_at=? WHERE id=?",
        (key_code, now, order["id"]),
    )
    conn.commit()
    return key_code


# ---------------- Schemas ----------------

class VerifyReq(BaseModel):
    key: str
    device_id: str


class ClaimTrialReq(BaseModel):
    device_id: str
    plan_id: str
    customer_name: Optional[str] = "Khách dùng thử"


class CreateOrderReq(BaseModel):
    plan_id: str
    device_id: str
    customer_name: str
    customer_contact: Optional[str] = ""
    is_free_trial: bool = False


class AdminLoginReq(BaseModel):
    password: str


class GenerateKeyReq(BaseModel):
    plan_id: str
    quantity: int = 1
    note: Optional[str] = ""


class UpdatePlanReq(BaseModel):
    price_vnd: int
    free_first_time: bool


class UpdateSettingsReq(BaseModel):
    bank_id: str
    bank_account: str
    bank_owner: str
    webhook_secret: str


# ---------------- Public / App API ----------------

@app.get("/api/health")
def health():
    return {"ok": True, "time": iso_now()}


@app.get("/api/public-info")
def public_info():
    conn = get_db()
    st = get_settings(conn)
    conn.close()
    apk_path = DOWNLOADS_DIR / "GameMode-Android.apk"
    shizuku_path = DOWNLOADS_DIR / "Shizuku.apk"
    return {
        "bank_id": st.get("bank_id", ""),
        "bank_account": st.get("bank_account", ""),
        "bank_owner": st.get("bank_owner", ""),
        "android_version": st.get("android_version", "3.0"),
        "android_apk_ready": apk_path.exists(),
        "android_apk_size_kb": round(apk_path.stat().st_size / 1024, 1) if apk_path.exists() else 0,
        "shizuku_apk_ready": shizuku_path.exists(),
    }


@app.get("/download/android")
def download_android_apk():
    apk_path = DOWNLOADS_DIR / "GameMode-Android.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="Chưa có file APK Android trên server")
    return FileResponse(apk_path, media_type="application/vnd.android.package-archive", filename="GameMode-Pro-v3.0.apk")


@app.get("/download/shizuku")
def download_shizuku_apk():
    apk_path = DOWNLOADS_DIR / "Shizuku.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="Chưa có file Shizuku.apk trên server")
    return FileResponse(apk_path, media_type="application/vnd.android.package-archive", filename="Shizuku-v13.6.0.apk")


@app.get("/api/plans")
def list_plans():
    conn = get_db()
    rows = conn.execute("SELECT * FROM plans ORDER BY duration_hours ASC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/verify")
def verify_key(req: VerifyReq):
    key_code = req.key.strip().upper()
    device_id = req.device_id.strip()
    if not key_code or not device_id:
        raise HTTPException(status_code=400, detail="Thiếu Key hoặc Mã thiết bị (Device ID)")

    conn = get_db()
    row = conn.execute(
        """
        SELECT k.*, p.name AS plan_name
        FROM license_keys k
        LEFT JOIN plans p ON p.id = k.plan_id
        WHERE k.key_code = ?
        """,
        (key_code,),
    ).fetchone()

    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Key không tồn tại!")

    if row["status"] == "revoked":
        conn.close()
        raise HTTPException(status_code=403, detail="Key này đã bị Admin thu hồi / khóa!")

    now = now_utc()

    if row["status"] == "unused":
        if row["device_id"] and row["device_id"] != device_id:
            conn.close()
            raise HTTPException(status_code=403, detail="Key này được cấp riêng cho thiết bị khác!")
        expires = now + timedelta(hours=row["duration_hours"])
        exp_iso = expires.isoformat()
        conn.execute(
            "UPDATE license_keys SET status='active', device_id=?, activated_at=?, expires_at=? WHERE id=?",
            (device_id, now.isoformat(), exp_iso, row["id"]),
        )
        conn.commit()
        conn.close()
        ts = int(time.time())
        return {
            "valid": True,
            "key_code": key_code,
            "plan_id": row["plan_id"],
            "plan_name": row["plan_name"] or row["plan_id"],
            "is_free_trial": bool(row["is_free_trial"]),
            "expires_at": exp_iso,
            "remaining_seconds": int((expires - now).total_seconds()),
            "timestamp": ts,
            "sig": sign_license_response(key_code, device_id, exp_iso, ts),
        }

    if row["device_id"] and row["device_id"] != device_id:
        conn.close()
        raise HTTPException(status_code=403, detail="Key đã được kích hoạt trên thiết bị khác! (1 Key = 1 Máy)")

    exp_iso = row["expires_at"] or now.isoformat()
    expires = datetime.fromisoformat(exp_iso)
    if expires <= now or row["status"] == "expired":
        conn.execute("UPDATE license_keys SET status='expired' WHERE id=?", (row["id"],))
        conn.commit()
        conn.close()
        raise HTTPException(status_code=403, detail="Key đã hết hạn! Vui lòng mua gói mới trên web.")

    conn.close()
    ts = int(time.time())
    return {
        "valid": True,
        "key_code": key_code,
        "plan_id": row["plan_id"],
        "plan_name": row["plan_name"] or row["plan_id"],
        "is_free_trial": bool(row["is_free_trial"]),
        "expires_at": exp_iso,
        "remaining_seconds": int((expires - now).total_seconds()),
        "timestamp": ts,
        "sig": sign_license_response(key_code, device_id, exp_iso, ts),
    }


def _issue_free_trial(conn: sqlite3.Connection, device_id: str, plan: sqlite3.Row, customer_name: str, contact: str = ""):
    if not plan["free_first_time"]:
        raise HTTPException(status_code=400, detail=f"{plan['name']} không hỗ trợ miễn phí lần đầu!")

    existing = conn.execute(
        "SELECT key_code FROM trial_claims WHERE device_id=? AND plan_id=?",
        (device_id, plan["id"]),
    ).fetchone()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Thiết bị này đã nhận miễn phí lần đầu cho {plan['name']} rồi! (Key cũ: {existing['key_code']})",
        )

    now = now_utc()
    expires = now + timedelta(hours=plan["duration_hours"])
    exp_iso = expires.isoformat()
    key_code = gen_key_code()
    order_code = gen_order_code()

    conn.execute(
        """
        INSERT INTO license_keys (key_code, plan_id, duration_hours, status, device_id, is_free_trial, created_at, activated_at, expires_at, note)
        VALUES (?, ?, ?, 'active', ?, 1, ?, ?, ?, ?)
        """,
        (key_code, plan["id"], plan["duration_hours"], device_id, now.isoformat(), now.isoformat(), exp_iso, "Miễn phí lần đầu"),
    )
    conn.execute(
        "INSERT INTO trial_claims (device_id, plan_id, key_code, claimed_at) VALUES (?, ?, ?, ?)",
        (device_id, plan["id"], key_code, now.isoformat()),
    )
    conn.execute(
        """
        INSERT INTO orders (order_code, plan_id, device_id, customer_name, customer_contact, amount_vnd, is_free_trial, status, key_code, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 0, 1, 'approved', ?, ?, ?)
        """,
        (order_code, plan["id"], device_id, customer_name, contact, key_code, now.isoformat(), now.isoformat()),
    )
    conn.commit()
    ts = int(time.time())
    return {
        "order_code": order_code,
        "status": "approved",
        "key_code": key_code,
        "plan_id": plan["id"],
        "plan_name": plan["name"],
        "expires_at": exp_iso,
        "remaining_seconds": int((expires - now).total_seconds()),
        "is_free_trial": True,
        "timestamp": ts,
        "sig": sign_license_response(key_code, device_id, exp_iso, ts),
    }


@app.post("/api/claim-trial")
def claim_trial(req: ClaimTrialReq):
    device_id = req.device_id.strip()
    if not device_id or len(device_id) < 6:
        raise HTTPException(status_code=400, detail="Mã thiết bị (Device ID) không hợp lệ!")

    conn = get_db()
    plan = conn.execute("SELECT * FROM plans WHERE id=?", (req.plan_id,)).fetchone()
    if not plan:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy gói!")

    try:
        return _issue_free_trial(conn, device_id, plan, req.customer_name or "Khách dùng thử")
    finally:
        conn.close()


@app.post("/api/orders")
def create_order(req: CreateOrderReq):
    device_id = req.device_id.strip()
    if not device_id or len(device_id) < 6:
        raise HTTPException(status_code=400, detail="Vui lòng nhập đúng Mã thiết bị (copy từ app Game Mode)")

    conn = get_db()
    plan = conn.execute("SELECT * FROM plans WHERE id=?", (req.plan_id,)).fetchone()
    if not plan:
        conn.close()
        raise HTTPException(status_code=404, detail="Gói không tồn tại")

    try:
        if req.is_free_trial:
            return _issue_free_trial(conn, device_id, plan, req.customer_name or "Khách dùng thử", req.customer_contact or "")

        order_code = gen_order_code()
        now = iso_now()
        conn.execute(
            """
            INSERT INTO orders (order_code, plan_id, device_id, customer_name, customer_contact, amount_vnd, is_free_trial, status, key_code, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, 'pending', '', ?, ?)
            """,
            (order_code, plan["id"], device_id, req.customer_name or "Khách hàng", req.customer_contact or "", plan["price_vnd"], now, now),
        )
        conn.commit()
        st = get_settings(conn)
        return {
            "order_code": order_code,
            "status": "pending",
            "plan_id": plan["id"],
            "plan_name": plan["name"],
            "amount_vnd": plan["price_vnd"],
            "key_code": "",
            "is_free_trial": False,
            "bank_id": st.get("bank_id", ""),
            "bank_account": st.get("bank_account", ""),
            "bank_owner": st.get("bank_owner", ""),
        }
    finally:
        conn.close()


@app.get("/api/orders/{order_code}")
def check_order(order_code: str):
    code_clean = order_code.strip().upper().replace("-", "")
    conn = get_db()
    row = conn.execute(
        """
        SELECT o.*, p.name AS plan_name
        FROM orders o
        LEFT JOIN plans p ON p.id = o.plan_id
        WHERE REPLACE(UPPER(o.order_code), '-', '') = ?
        """,
        (code_clean,),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy mã đơn hàng này")
    return dict(row)


# ---------------- Automatic Bank Webhooks (SePay / Casso / PayOS) ----------------

def _process_incoming_transfer(conn: sqlite3.Connection, provider: str, amount_vnd: int, content: str) -> Dict[str, Any]:
    suffix = extract_order_code(content)
    if not suffix:
        conn.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, '', ?, ?, 'NO_ORDER_CODE', ?)",
            (provider, amount_vnd, content[:200], iso_now()),
        )
        conn.commit()
        return {"matched": False, "reason": "No order code found in transfer content"}

    order = conn.execute(
        "SELECT * FROM orders WHERE REPLACE(UPPER(order_code), '-', '') = ?",
        ("ORD" + suffix,),
    ).fetchone()

    if not order:
        conn.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, 'ORDER_NOT_FOUND', ?)",
            (provider, "ORD" + suffix, amount_vnd, content[:200], iso_now()),
        )
        conn.commit()
        return {"matched": False, "reason": "Order not found"}

    if order["status"] == "approved":
        return {"matched": True, "already_approved": True, "order_code": order["order_code"], "key_code": order["key_code"]}

    if amount_vnd < order["amount_vnd"]:
        conn.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (provider, order["order_code"], amount_vnd, content[:200], f"UNDERPAID ({amount_vnd} < {order['amount_vnd']})", iso_now()),
        )
        conn.commit()
        return {"matched": False, "reason": "Insufficient amount"}

    key_code = approve_order_internal(conn, order, f"Auto-{provider}")
    conn.execute(
        "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (provider, order["order_code"], amount_vnd, content[:200], f"APPROVED -> {key_code}", iso_now()),
    )
    conn.commit()
    return {"matched": True, "order_code": order["order_code"], "key_code": key_code}


@app.post("/api/webhook/sepay")
async def webhook_sepay(request: Request, authorization: Optional[str] = Header(default=None)):
    conn = get_db()
    try:
        secret = get_settings(conn).get("webhook_secret", "")
        if secret:
            expected = f"Apikey {secret}"
            if not authorization or authorization.strip() != expected:
                raise HTTPException(status_code=401, detail="Invalid SePay Apikey")
        payload = await request.json()
        if str(payload.get("transferType", "in")).lower() != "in":
            return {"success": True, "ignored": "outgoing"}
        amount = int(float(payload.get("transferAmount", 0)))
        content = str(payload.get("content") or payload.get("description") or "")
        res = _process_incoming_transfer(conn, "SePay", amount, content)
        return {"success": True, **res}
    finally:
        conn.close()


@app.post("/api/webhook/casso")
async def webhook_casso(request: Request, secure_token: Optional[str] = Header(default=None, alias="secure-token")):
    conn = get_db()
    try:
        secret = get_settings(conn).get("webhook_secret", "")
        if secret and (not secure_token or secure_token.strip() != secret):
            raise HTTPException(status_code=401, detail="Invalid Casso secure-token")
        payload = await request.json()
        txs = payload.get("data", [])
        if isinstance(txs, dict):
            txs = [txs]
        results = []
        for tx in txs:
            amount = int(float(tx.get("amount", 0)))
            if amount <= 0:
                continue
            content = str(tx.get("description") or "")
            results.append(_process_incoming_transfer(conn, "Casso", amount, content))
        return {"success": True, "processed": results}
    finally:
        conn.close()


@app.post("/api/webhook/payos")
async def webhook_payos(request: Request, x_webhook_secret: Optional[str] = Header(default=None)):
    conn = get_db()
    try:
        secret = get_settings(conn).get("webhook_secret", "")
        payload = await request.json()
        if payload.get("code") not in (None, "00", 0):
            return {"success": True, "ignored": "non-zero code"}
        if secret and x_webhook_secret and x_webhook_secret.strip() != secret:
            raise HTTPException(status_code=401, detail="Invalid PayOS secret")
        data = payload.get("data", payload)
        amount = int(float(data.get("amount", 0)))
        content = str(data.get("description") or data.get("orderCode") or "")
        res = _process_incoming_transfer(conn, "PayOS", amount, content)
        return {"success": True, **res}
    finally:
        conn.close()


# ---------------- Admin API ----------------

@app.post("/api/admin/login")
def admin_login(req: AdminLoginReq):
    if req.password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Sai mật khẩu Admin!")
    token = secrets.token_hex(24)
    ADMIN_TOKENS.add(token)
    return {"token": token}


@app.get("/api/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats():
    conn = get_db()
    rev = conn.execute("SELECT COALESCE(SUM(amount_vnd), 0) FROM orders WHERE status='approved'").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM orders WHERE status='pending'").fetchone()[0]
    active_keys = conn.execute("SELECT COUNT(*) FROM license_keys WHERE status='active'").fetchone()[0]
    total_keys = conn.execute("SELECT COUNT(*) FROM license_keys").fetchone()[0]
    trials = conn.execute("SELECT COUNT(*) FROM trial_claims").fetchone()[0]
    conn.close()
    return {
        "revenue_vnd": rev,
        "pending_orders": pending,
        "active_keys": active_keys,
        "total_keys": total_keys,
        "total_trials": trials,
    }


@app.get("/api/admin/orders", dependencies=[Depends(require_admin)])
def admin_list_orders():
    conn = get_db()
    rows = conn.execute(
        """
        SELECT o.*, p.name AS plan_name
        FROM orders o
        LEFT JOIN plans p ON p.id = o.plan_id
        ORDER BY o.id DESC LIMIT 200
        """
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/admin/orders/{order_id}/approve", dependencies=[Depends(require_admin)])
def admin_approve_order(order_id: int):
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not order:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
    key_code = approve_order_internal(conn, order, "Admin")
    conn.close()
    return {"ok": True, "key_code": key_code}


@app.post("/api/admin/orders/{order_id}/simulate-webhook", dependencies=[Depends(require_admin)])
def admin_simulate_webhook(order_id: int):
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not order:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
    res = _process_incoming_transfer(conn, "SePay-Test", order["amount_vnd"], f"CHUYEN KHOAN {order['order_code']}")
    conn.close()
    return {"ok": True, **res}


@app.post("/api/admin/orders/{order_id}/reject", dependencies=[Depends(require_admin)])
def admin_reject_order(order_id: int):
    conn = get_db()
    conn.execute("UPDATE orders SET status='rejected', updated_at=? WHERE id=?", (iso_now(), order_id))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/admin/keys", dependencies=[Depends(require_admin)])
def admin_list_keys():
    conn = get_db()
    rows = conn.execute(
        """
        SELECT k.*, p.name AS plan_name
        FROM license_keys k
        LEFT JOIN plans p ON p.id = k.plan_id
        ORDER BY k.id DESC LIMIT 300
        """
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/admin/keys/generate", dependencies=[Depends(require_admin)])
def admin_generate_keys(req: GenerateKeyReq):
    qty = max(1, min(50, req.quantity))
    conn = get_db()
    plan = conn.execute("SELECT * FROM plans WHERE id=?", (req.plan_id,)).fetchone()
    if not plan:
        conn.close()
        raise HTTPException(status_code=404, detail="Gói không tồn tại")

    now = iso_now()
    created = []
    for _ in range(qty):
        kc = gen_key_code()
        conn.execute(
            """
            INSERT INTO license_keys (key_code, plan_id, duration_hours, status, is_free_trial, created_at, note)
            VALUES (?, ?, ?, 'unused', 0, ?, ?)
            """,
            (kc, plan["id"], plan["duration_hours"], now, req.note or "Tạo thủ công bởi Admin"),
        )
        created.append(kc)
    conn.commit()
    conn.close()
    return {"ok": True, "keys": created}


@app.post("/api/admin/keys/{key_id}/revoke", dependencies=[Depends(require_admin)])
def admin_revoke_key(key_id: int):
    conn = get_db()
    conn.execute("UPDATE license_keys SET status='revoked' WHERE id=?", (key_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/admin/keys/{key_id}/reset-device", dependencies=[Depends(require_admin)])
def admin_reset_device(key_id: int):
    conn = get_db()
    conn.execute("UPDATE license_keys SET device_id=NULL WHERE id=?", (key_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.put("/api/admin/plans/{plan_id}", dependencies=[Depends(require_admin)])
def admin_update_plan(plan_id: str, req: UpdatePlanReq):
    conn = get_db()
    conn.execute(
        "UPDATE plans SET price_vnd=?, free_first_time=? WHERE id=?",
        (max(0, req.price_vnd), 1 if req.free_first_time else 0, plan_id),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/admin/settings", dependencies=[Depends(require_admin)])
def admin_get_settings():
    conn = get_db()
    st = get_settings(conn)
    logs = [dict(r) for r in conn.execute("SELECT * FROM webhook_logs ORDER BY id DESC LIMIT 30").fetchall()]
    conn.close()
    return {"settings": st, "webhook_logs": logs}


@app.put("/api/admin/settings", dependencies=[Depends(require_admin)])
def admin_save_settings(req: UpdateSettingsReq):
    conn = get_db()
    for k, v in {
        "bank_id": req.bank_id.strip().upper(),
        "bank_account": req.bank_account.strip(),
        "bank_owner": req.bank_owner.strip().upper(),
        "webhook_secret": req.webhook_secret.strip(),
    }.items():
        conn.execute("INSERT OR REPLACE INTO settings (k, v) VALUES (?, ?)", (k, v))
    conn.commit()
    conn.close()
    return {"ok": True}


# ---------------- Web UI Routes ----------------

@app.get("/")
def serve_store():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin")
def serve_admin():
    return FileResponse(STATIC_DIR / "admin.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8765"))
    uvicorn.run(app, host="0.0.0.0", port=port)
