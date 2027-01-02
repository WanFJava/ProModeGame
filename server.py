import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    psycopg2 = None

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "gamemode.db"
STATIC_DIR = BASE_DIR / "static"
DOWNLOADS_DIR = BASE_DIR / "downloads"
DOWNLOADS_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_PG = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")
if USE_PG and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin").strip().lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
LICENSE_HMAC_SECRET = os.environ.get("LICENSE_HMAC_SECRET", "GM_COMMERCIAL_HMAC_SECRET_2026_V3_LOCKED")
ADMIN_TOKENS = set()
INCIDENT_RATE_LIMIT: Dict[str, List[float]] = {}
CHAT_RATE_LIMIT: Dict[str, List[float]] = {}
ORDER_RATE_LIMIT: Dict[str, List[float]] = {}
QR_IMAGE_CACHE: Dict[str, Tuple[float, bytes, str]] = {}

app = FastAPI(title="Game Mode Pro License & Store Server", version="3.0")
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


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000).hex()
    return f"{salt}${dk}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, dk = stored.split("$", 1)
        check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000).hex()
        return hmac.compare_digest(check, dk)
    except Exception:
        return False


class DBConn:
    """Unified thin wrapper supporting both PostgreSQL (Neon/Supabase) and SQLite."""

    def __init__(self):
        self.is_pg = USE_PG
        if self.is_pg:
            if psycopg2 is None:
                raise RuntimeError("psycopg2-binary chưa được cài đặt")
            self.conn = psycopg2.connect(DATABASE_URL)
        else:
            self.conn = sqlite3.connect(DB_PATH)
            self.conn.row_factory = sqlite3.Row

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_pg else sql

    def execute(self, sql: str, params: Tuple = ()):
        if self.is_pg:
            cur = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute(self._sql(sql), params)
            return cur
        return self.conn.execute(sql, params)

    def fetchone(self, sql: str, params: Tuple = ()) -> Optional[Dict[str, Any]]:
        cur = self.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self, sql: str, params: Tuple = ()) -> List[Dict[str, Any]]:
        cur = self.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def fetchval(self, sql: str, params: Tuple = ()) -> Any:
        if self.is_pg:
            cur = self.conn.cursor()
            cur.execute(self._sql(sql), params)
            row = cur.fetchone()
            return row[0] if row else None
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    def commit(self) -> None:
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def get_db() -> DBConn:
    return DBConn()


def init_db() -> None:
    db = get_db()
    pk = "SERIAL PRIMARY KEY" if db.is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    statements = [
        """
        CREATE TABLE IF NOT EXISTS plans (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            duration_hours INTEGER NOT NULL,
            price_vnd INTEGER NOT NULL,
            free_first_time INTEGER NOT NULL DEFAULT 0
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS license_keys (
            id {pk},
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
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS trial_claims (
            id {pk},
            device_id TEXT NOT NULL,
            plan_id TEXT NOT NULL,
            key_code TEXT NOT NULL,
            claimed_at TEXT NOT NULL,
            UNIQUE(device_id, plan_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {pk},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            display_name TEXT NOT NULL,
            contact TEXT DEFAULT '',
            default_device_id TEXT DEFAULT '',
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS orders (
            id {pk},
            order_code TEXT UNIQUE NOT NULL,
            plan_id TEXT NOT NULL,
            device_id TEXT DEFAULT '',
            customer_name TEXT DEFAULT '',
            customer_contact TEXT DEFAULT '',
            amount_vnd INTEGER NOT NULL,
            is_free_trial INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            key_code TEXT DEFAULT '',
            user_id INTEGER DEFAULT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS settings (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS webhook_logs (
            id {pk},
            provider TEXT NOT NULL,
            order_code TEXT DEFAULT '',
            amount_vnd INTEGER DEFAULT 0,
            content TEXT DEFAULT '',
            result TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS incident_reports (
            id {pk},
            device_id TEXT DEFAULT '',
            app_version TEXT DEFAULT '',
            app_version_code INTEGER DEFAULT 0,
            abi TEXT DEFAULT '',
            manufacturer TEXT DEFAULT '',
            brand TEXT DEFAULT '',
            model TEXT DEFAULT '',
            oem TEXT DEFAULT '',
            soc TEXT DEFAULT '',
            android_sdk INTEGER DEFAULT 0,
            ram_total_mb INTEGER DEFAULT 0,
            device_tier INTEGER DEFAULT 0,
            engine TEXT DEFAULT '',
            event_type TEXT NOT NULL,
            summary TEXT DEFAULT '',
            detail TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id {pk},
            actor_username TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action TEXT NOT NULL,
            target TEXT DEFAULT '',
            detail TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
    ]
    for st in statements:
        db.execute(st)
    db.commit()

    # Safe migration for existing orders & users tables
    try:
        if db.is_pg:
            db.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS user_id INTEGER DEFAULT NULL")
            db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'")
            db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active INTEGER NOT NULL DEFAULT 1")
        else:
            cols = [r["name"] for r in db.fetchall("PRAGMA table_info(orders)")]
            if "user_id" not in cols:
                db.execute("ALTER TABLE orders ADD COLUMN user_id INTEGER DEFAULT NULL")
            ucols = [r["name"] for r in db.fetchall("PRAGMA table_info(users)")]
            if "role" not in ucols:
                db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
            if "is_active" not in ucols:
                db.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
        db.commit()
    except Exception:
        db.conn.rollback()

    # Ensure built-in Admin user exists and stays synced with ADMIN_PASSWORD env var
    adm = db.fetchone("SELECT id, password_hash, role FROM users WHERE username=?", (ADMIN_USERNAME,))
    if not adm:
        db.execute(
            "INSERT INTO users (username, password_hash, display_name, contact, default_device_id, role, created_at) VALUES (?, ?, ?, '', '', 'admin', ?)",
            (ADMIN_USERNAME, hash_password(ADMIN_PASSWORD), "Quản Trị Viên", iso_now()),
        )
    else:
        if adm.get("role") != "admin" or not verify_password(ADMIN_PASSWORD, adm["password_hash"]):
            db.execute(
                "UPDATE users SET role='admin', password_hash=? WHERE id=?",
                (hash_password(ADMIN_PASSWORD), adm["id"]),
            )

    default_plans = [
        ("day", "Gói Ngày (24 giờ)", "Trải nghiệm tối ưu toàn diện & ổn định FPS trong 24 giờ", 24, 5000, 1),
        ("week", "Gói Tuần (7 ngày)", "Chiến game mượt mà cả tuần • Tự động kích hoạt trong 3 giây", 168, 12000, 0),
        ("month", "Gói Tháng (30 ngày)", "Phổ biến nhất • Tối ưu toàn diện suốt 30 ngày", 720, 25000, 0),
        ("year", "Gói Năm (365 ngày)", "Tiết kiệm tối đa • Toàn quyền sử dụng & cập nhật 1 năm", 8760, 100000, 0),
    ]
    for p in default_plans:
        if db.is_pg:
            db.execute(
                "INSERT INTO plans (id, name, description, duration_hours, price_vnd, free_first_time) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
                p,
            )
        else:
            db.execute(
                "INSERT OR IGNORE INTO plans (id, name, description, duration_hours, price_vnd, free_first_time) VALUES (?, ?, ?, ?, ?, ?)",
                p,
            )

    default_settings = {
        "bank_id": "MB",
        "bank_account": "",
        "bank_owner": "",
        "webhook_secret": "GM_WEBHOOK_SECRET_2026",
        "android_version": "7.0",
        "android_version_code": "34",
        "android_changelog": "v7.0 PRO: Giao diện Sáng / Tối mới sắc nét, chọn Game mục tiêu & App giữ chạy ngầm tùy biến (tìm kiếm + icon thật), bảng Cài đặt mở/thu gọn tên ngắn gọn dễ hiểu, làm mới Thông báo hệ thống & đồng bộ bản vá ổn định ghép nối ADB cho cả 64-bit và 32-bit!",
        "android_force_update": "0",
        "android_32bit_version": "7.0 (32-bit)",
        "android_32bit_version_code": "34",
        "android_32bit_changelog": "v7.0 PRO (32-bit): Giao diện Sáng / Tối mới sắc nét, chọn Game mục tiêu & App giữ chạy ngầm tùy biến, bảng Cài đặt mở/thu gọn ngắn gọn, làm mới Thông báo ghép nối & giữ trọn bản vá ổn định ADB trên máy RAM thấp 32-bit!",
        "android_32bit_force_update": "0",
        "ios_version": "7.0 (TrollStore / JB)",
        "ios_version_code": "25",
        "ios_changelog": "v7.0 PRO (iOS): Giao diện Sáng / Tối mới sắc nét, chọn Game mục tiêu & App giữ chạy ngầm tùy biến (tìm kiếm + icon thật), bảng Cài đặt mở/thu gọn gọn gàng, nâng cấp ưu tiên bộ nhớ chống văng game, tùy chọn Ổn định ping Wi-Fi (tạm tắt quét nền AirDrop) & đầy đủ DNS Gaming (1.1.1.1 / 8.8.8.8 / AdGuard)!",
        "ios_force_update": "0",
        "support_contact": "",
        "gemini_api_key": "",
    }
    for k, v in default_settings.items():
        if db.is_pg:
            db.execute("INSERT INTO settings (k, v) VALUES (?, ?) ON CONFLICT (k) DO NOTHING", (k, v))
        else:
            db.execute("INSERT OR IGNORE INTO settings (k, v) VALUES (?, ?)", (k, v))

    cur_v = db.execute("SELECT v FROM settings WHERE k='android_version_code'").fetchone()
    try:
        cur_code = int(cur_v["v"]) if cur_v else 0
    except Exception:
        cur_code = 0
    if cur_code < 34:
        for k in ("android_version", "android_version_code", "android_changelog"):
            db.execute("UPDATE settings SET v=? WHERE k=?", (default_settings[k], k))

    cur_v32 = db.execute("SELECT v FROM settings WHERE k='android_32bit_version_code'").fetchone()
    try:
        cur_code32 = int(cur_v32["v"]) if cur_v32 else 0
    except Exception:
        cur_code32 = 0
    if cur_code32 < 34:
        for k in ("android_32bit_version", "android_32bit_version_code", "android_32bit_changelog"):
            db.execute("UPDATE settings SET v=? WHERE k=?", (default_settings[k], k))

    cur_ios = db.execute("SELECT v FROM settings WHERE k='ios_version_code'").fetchone()
    try:
        cur_ios_code = int(cur_ios["v"]) if cur_ios else 0
    except Exception:
        cur_ios_code = 0
    if cur_ios_code < 25:
        for k in ("ios_version", "ios_version_code", "ios_changelog"):
            db.execute("UPDATE settings SET v=? WHERE k=?", (default_settings[k], k))

    cur_and_log = db.fetchone("SELECT v FROM settings WHERE k='android_changelog'")
    if cur_and_log and any(x in (cur_and_log["v"] or "") for x in ("Galaxy A11", "PowerManager", "Binder")):
        db.execute("UPDATE settings SET v=? WHERE k='android_changelog'", (default_settings["android_changelog"],))

    cur_ios_log = db.fetchone("SELECT v FROM settings WHERE k='ios_changelog'")
    if cur_ios_log and any(x in (cur_ios_log["v"] or "") for x in ("fork()", "posix_spawn", "ThermalPressure", "gmroothelper")):
        db.execute("UPDATE settings SET v=? WHERE k='ios_changelog'", (default_settings["ios_changelog"],))

    cur_day_plan = db.fetchone("SELECT description FROM plans WHERE id='day'")
    if cur_day_plan and "Shizuku" in (cur_day_plan["description"] or ""):
        db.execute("UPDATE plans SET description=? WHERE id='day'", (default_plans[0][2],))

    db.commit()
    db.close()


init_db()


def get_settings(db: DBConn) -> Dict[str, str]:
    rows = db.fetchall("SELECT k, v FROM settings")
    return {r["k"]: r["v"] for r in rows}


def upsert_setting(db: DBConn, k: str, v: str) -> None:
    if db.is_pg:
        db.execute("INSERT INTO settings (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v", (k, v))
    else:
        db.execute("INSERT OR REPLACE INTO settings (k, v) VALUES (?, ?)", (k, v))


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
    return m.group(1) if m else None


def write_audit(db: DBConn, actor: Dict[str, Any], action: str, target: str = "", detail: str = "") -> None:
    try:
        db.execute(
            "INSERT INTO audit_logs (actor_username, actor_role, action, target, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                str((actor or {}).get("username") or "admin")[:48],
                str((actor or {}).get("role") or "admin")[:16],
                str(action)[:48],
                str(target)[:80],
                str(detail)[:240],
                iso_now(),
            ),
        )
        cnt = db.fetchval("SELECT COUNT(*) FROM audit_logs") or 0
        if cnt > 600:
            db.execute("DELETE FROM audit_logs WHERE id NOT IN (SELECT id FROM audit_logs ORDER BY id DESC LIMIT 500)")
    except Exception:
        pass


def require_staff(
    x_admin_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    if x_admin_token and x_admin_token in ADMIN_TOKENS:
        return {"id": 0, "username": ADMIN_USERNAME, "role": "admin"}
    if authorization and authorization.startswith("Bearer "):
        db = get_db()
        try:
            u = get_optional_user(db, authorization)
            if u and u.get("role") in ("admin", "support"):
                return u
        finally:
            db.close()
    raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập khu vực Quản trị / Hỗ trợ")


def require_admin(
    x_admin_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    if x_admin_token and x_admin_token in ADMIN_TOKENS:
        return {"id": 0, "username": ADMIN_USERNAME, "role": "admin"}
    if authorization and authorization.startswith("Bearer "):
        db = get_db()
        try:
            u = get_optional_user(db, authorization)
            if u and u.get("role") == "admin":
                return u
        finally:
            db.close()
    raise HTTPException(status_code=403, detail="Chức năng này chỉ dành cho Quản trị tối cao (Admin)")


def get_optional_user(db: DBConn, authorization: Optional[str]) -> Optional[Dict[str, Any]]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    tok = authorization[7:].strip()
    if not tok:
        return None
    u = db.fetchone(
        """
        SELECT u.id, u.username, u.display_name, u.contact, u.default_device_id, u.role, COALESCE(u.is_active, 1) AS is_active, u.created_at, s.created_at AS session_created_at
        FROM user_sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = ?
        """,
        (tok,),
    )
    if not u:
        return None
    if int(u.get("is_active", 1)) == 0:
        return None
    try:
        sc = u.get("session_created_at")
        if sc:
            age_h = (now_utc() - datetime.fromisoformat(sc)).total_seconds() / 3600.0
            max_h = 48.0 if u.get("role") in ("admin", "support") else 336.0
            if age_h > max_h:
                db.execute("DELETE FROM user_sessions WHERE token=?", (tok,))
                db.commit()
                return None
    except Exception:
        pass
    u.pop("session_created_at", None)
    return u


ORDER_TIMEOUT_SECONDS = 600  # Tự động hủy đơn chưa thanh toán sau 10 phút


AUTO_FALLBACK_WAIT_SECONDS = 45  # Chờ 45s cho SePay tự duyệt; quá 45s hoặc hết 50 lượt/tháng mới báo app điện thoại
SEPAY_FREE_MONTHLY_LIMIT = 50


def count_monthly_auto_approvals(db: DBConn) -> int:
    month_prefix = now_utc().strftime("%Y-%m")
    return db.fetchval(
        "SELECT COUNT(*) FROM webhook_logs WHERE result LIKE ? AND created_at LIKE ?",
        ("APPROVED%", month_prefix + "%"),
    ) or 0


def expire_stale_pending_orders(db: DBConn) -> None:
    cutoff = (now_utc() - timedelta(seconds=ORDER_TIMEOUT_SECONDS)).isoformat()
    db.execute(
        "UPDATE orders SET status='expired', updated_at=? WHERE status='pending' AND created_at < ?",
        (iso_now(), cutoff),
    )
    db.commit()


def approve_order_internal(db: DBConn, order: Dict[str, Any], source_note: str) -> str:
    if order["status"] == "approved" and order["key_code"]:
        return order["key_code"]
    plan = db.fetchone("SELECT * FROM plans WHERE id=?", (order["plan_id"],))
    key_code = gen_key_code()
    now = iso_now()
    db.execute(
        """
        INSERT INTO license_keys (key_code, plan_id, duration_hours, status, device_id, is_free_trial, created_at, note)
        VALUES (?, ?, ?, 'unused', ?, 0, ?, ?)
        """,
        (key_code, plan["id"], plan["duration_hours"], order["device_id"] or None, now, f"{source_note} | {order['order_code']} - {order['customer_name']}"),
    )
    db.execute(
        "UPDATE orders SET status='approved', key_code=?, updated_at=? WHERE id=?",
        (key_code, now, order["id"]),
    )
    db.commit()
    return key_code


# ---------------- Schemas ----------------

class RegisterReq(BaseModel):
    username: str
    password: str
    display_name: Optional[str] = ""
    contact: Optional[str] = ""
    default_device_id: Optional[str] = ""


class LoginReq(BaseModel):
    username: str
    password: str


class UpdateProfileReq(BaseModel):
    display_name: str
    contact: Optional[str] = ""
    default_device_id: Optional[str] = ""


class VerifyReq(BaseModel):
    key: str
    device_id: str


class RecoverKeyReq(BaseModel):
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
    replace_pending: bool = False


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
    support_contact: Optional[str] = ""
    gemini_api_key: Optional[str] = None


class UpdateUserRoleReq(BaseModel):
    role: str
    is_active: bool = True


class ChatReq(BaseModel):
    message: str
    device_hint: Optional[str] = ""
    history: Optional[List[Dict[str, str]]] = None


class UpdateAppReleaseReq(BaseModel):
    platform: str = "android"
    version_code: int
    version_name: str
    changelog: str
    force_update: bool = False


class ReportIncidentReq(BaseModel):
    device_id: Optional[str] = ""
    app_version: Optional[str] = ""
    app_version_code: Optional[int] = 0
    abi: Optional[str] = ""
    manufacturer: Optional[str] = ""
    brand: Optional[str] = ""
    model: Optional[str] = ""
    oem: Optional[str] = ""
    soc: Optional[str] = ""
    android_sdk: Optional[int] = 0
    ram_total_mb: Optional[int] = 0
    device_tier: Optional[int] = 0
    engine: Optional[str] = ""
    event_type: str
    summary: Optional[str] = ""
    detail: Optional[str] = ""
    client_ts: Optional[int] = 0


# ---------------- Customer Auth API ----------------

@app.post("/api/auth/register")
def auth_register(req: RegisterReq):
    uname = req.username.strip().lower()
    if len(uname) < 3 or not re.match(r"^[a-z0-9_.-]+$", uname):
        raise HTTPException(status_code=400, detail="Tên đăng nhập tối thiểu 3 ký tự (chỉ gồm chữ, số, _, ., -)")
    if len(req.password) < 4:
        raise HTTPException(status_code=400, detail="Mật khẩu phải từ 4 ký tự trở lên")

    db = get_db()
    try:
        exists = db.fetchone("SELECT id FROM users WHERE username=?", (uname,))
        if exists:
            raise HTTPException(status_code=409, detail="Tên đăng nhập này đã tồn tại!")

        display = (req.display_name or "").strip() or uname
        pw_hash = hash_password(req.password)
        now = iso_now()
        db.execute(
            "INSERT INTO users (username, password_hash, display_name, contact, default_device_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (uname, pw_hash, display, (req.contact or "").strip(), (req.default_device_id or "").strip(), now),
        )
        user = db.fetchone("SELECT id, username, display_name, contact, default_device_id, role, created_at FROM users WHERE username=?", (uname,))
        token = secrets.token_hex(24)
        db.execute("INSERT INTO user_sessions (token, user_id, created_at) VALUES (?, ?, ?)", (token, user["id"], now))
        db.commit()
        return {"token": token, "user": user}
    finally:
        db.close()


@app.post("/api/auth/login")
def auth_login(req: LoginReq):
    uname = req.username.strip().lower()
    db = get_db()
    try:
        row = db.fetchone("SELECT * FROM users WHERE username=?", (uname,))
        if not row or not verify_password(req.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu!")
        if int(row.get("is_active", 1) if row.get("is_active") is not None else 1) == 0:
            raise HTTPException(status_code=403, detail="Tài khoản này đang bị tạm khóa. Vui lòng liên hệ hỗ trợ!")
        token = secrets.token_hex(24)
        db.execute("INSERT INTO user_sessions (token, user_id, created_at) VALUES (?, ?, ?)", (token, row["id"], iso_now()))
        db.commit()
        user = {k: row.get(k) for k in ("id", "username", "display_name", "contact", "default_device_id", "role", "created_at")}
        user["is_active"] = int(row.get("is_active", 1) if row.get("is_active") is not None else 1)
        return {"token": token, "user": user}
    finally:
        db.close()


@app.post("/api/auth/logout")
def auth_logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        tok = authorization[7:].strip()
        db = get_db()
        db.execute("DELETE FROM user_sessions WHERE token=?", (tok,))
        db.commit()
        db.close()
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(authorization: Optional[str] = Header(default=None)):
    db = get_db()
    try:
        user = get_optional_user(db, authorization)
        if not user:
            raise HTTPException(status_code=401, detail="Chưa đăng nhập")
        expire_stale_pending_orders(db)

        dev = (user.get("default_device_id") or "").strip()
        if dev:
            orders = db.fetchall(
                """
                SELECT o.*, p.name AS plan_name
                FROM orders o LEFT JOIN plans p ON p.id = o.plan_id
                WHERE o.user_id = ? OR o.device_id = ?
                ORDER BY o.id DESC LIMIT 50
                """,
                (user["id"], dev),
            )
            keys = db.fetchall(
                """
                SELECT k.*, p.name AS plan_name
                FROM license_keys k LEFT JOIN plans p ON p.id = k.plan_id
                WHERE k.device_id = ? OR k.key_code IN (SELECT key_code FROM orders WHERE user_id = ? AND key_code <> '')
                ORDER BY k.id DESC LIMIT 50
                """,
                (dev, user["id"]),
            )
        else:
            orders = db.fetchall(
                """
                SELECT o.*, p.name AS plan_name
                FROM orders o LEFT JOIN plans p ON p.id = o.plan_id
                WHERE o.user_id = ?
                ORDER BY o.id DESC LIMIT 50
                """,
                (user["id"],),
            )
            keys = db.fetchall(
                """
                SELECT k.*, p.name AS plan_name
                FROM license_keys k LEFT JOIN plans p ON p.id = k.plan_id
                WHERE k.key_code IN (SELECT key_code FROM orders WHERE user_id = ? AND key_code <> '')
                ORDER BY k.id DESC LIMIT 50
                """,
                (user["id"],),
            )
        return {"user": user, "orders": orders, "keys": keys}
    finally:
        db.close()


@app.put("/api/auth/profile")
def auth_update_profile(req: UpdateProfileReq, authorization: Optional[str] = Header(default=None)):
    db = get_db()
    try:
        user = get_optional_user(db, authorization)
        if not user:
            raise HTTPException(status_code=401, detail="Chưa đăng nhập")
        expire_stale_pending_orders(db)
        db.execute(
            "UPDATE users SET display_name=?, contact=?, default_device_id=? WHERE id=?",
            (req.display_name.strip() or user["username"], (req.contact or "").strip(), (req.default_device_id or "").strip(), user["id"]),
        )
        db.commit()
        updated = db.fetchone("SELECT id, username, display_name, contact, default_device_id, role, created_at FROM users WHERE id=?", (user["id"],))
        return {"ok": True, "user": updated}
    finally:
        db.close()


# ---------------- Public / App API ----------------

@app.get("/api/health")
def health():
    return {"ok": True, "db": "postgresql" if USE_PG else "sqlite", "time": iso_now()}


@app.get("/api/public-info")
def public_info():
    db = get_db()
    st = get_settings(db)
    db.close()
    apk_path = DOWNLOADS_DIR / "GameMode-Android.apk"
    apk_32_path = DOWNLOADS_DIR / "GameMode-Android-32bit.apk"
    ios_tipa = DOWNLOADS_DIR / "GameMode-iOS-TrollStore.tipa"
    ios_ipa = DOWNLOADS_DIR / "GameMode-iOS-TrollStore.ipa"
    ios_pkg = ios_tipa if ios_tipa.exists() else ios_ipa
    shizuku_path = DOWNLOADS_DIR / "Shizuku.apk"
    return {
        "bank_id": st.get("bank_id", ""),
        "bank_account": st.get("bank_account", ""),
        "bank_owner": st.get("bank_owner", ""),
        "support_contact": st.get("support_contact", ""),
        "android_version": st.get("android_version", "7.0"),
        "android_version_code": st.get("android_version_code", "34"),
        "android_changelog": st.get("android_changelog", ""),
        "android_apk_ready": apk_path.exists(),
        "android_apk_size_kb": round(apk_path.stat().st_size / 1024, 1) if apk_path.exists() else 0,
        "android_32bit_version": st.get("android_32bit_version", st.get("android_version", "7.0 (32-bit)")),
        "android_32bit_version_code": st.get("android_32bit_version_code", "34"),
        "android_32bit_apk_ready": apk_32_path.exists(),
        "android_32bit_apk_size_kb": round(apk_32_path.stat().st_size / 1024, 1) if apk_32_path.exists() else 0,
        "ios_version": st.get("ios_version", "7.0 (TrollStore / JB)"),
        "ios_version_code": st.get("ios_version_code", "25"),
        "ios_changelog": st.get("ios_changelog", ""),
        "ios_tipa_ready": ios_pkg.exists(),
        "ios_tipa_size_kb": round(ios_pkg.stat().st_size / 1024, 1) if ios_pkg.exists() else 0,
        "shizuku_apk_ready": shizuku_path.exists(),
        "db_engine": "postgresql" if USE_PG else "sqlite",
    }


@app.get("/api/app-update")
def check_app_update(platform: str = "android", abi: str = "64bit"):
    db = get_db()
    st = get_settings(db)
    db.close()
    if platform == "ios":
        try:
            vcode = int(st.get("ios_version_code", "25"))
        except ValueError:
            vcode = 25
        print(f"[APP_UPDATE] platform=ios -> vcode={vcode}", flush=True)
        return {
            "platform": "ios",
            "abi": "arm64",
            "version_code": vcode,
            "version_name": st.get("ios_version", "7.0 (TrollStore / JB)"),
            "changelog": st.get("ios_changelog", "Cải thiện hiệu năng & sửa lỗi."),
            "force_update": st.get("ios_force_update", "0") == "1",
            "download_url": "/download/ios",
        }
    try:
        vcode = int(st.get("android_version_code", "5"))
    except ValueError:
        vcode = 5
    vname = st.get("android_version", "3.1")
    changelog = st.get("android_changelog", "Cải thiện hiệu năng & sửa lỗi.")
    force_upd = st.get("android_force_update", "0") == "1"
    if abi == "32bit":
        try:
            vcode32 = int(st.get("android_32bit_version_code", "0"))
        except ValueError:
            vcode32 = 0
        if vcode32 >= vcode:
            vcode = vcode32
            vname = st.get("android_32bit_version", vname)
            changelog = st.get("android_32bit_changelog", changelog)
            force_upd = st.get("android_32bit_force_update", st.get("android_force_update", "0")) == "1"
    dl_url = "/download/android-32bit" if abi == "32bit" else "/download/android"
    print(f"[APP_UPDATE] platform={platform} abi={abi} -> vcode={vcode}", flush=True)
    return {
        "platform": platform,
        "abi": abi,
        "version_code": vcode,
        "version_name": vname,
        "changelog": changelog,
        "force_update": force_upd,
        "download_url": dl_url,
    }


@app.get("/download/android")
def download_android_apk():
    apk_path = DOWNLOADS_DIR / "GameMode-Android.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="Chưa có file APK Android trên server")
    return FileResponse(apk_path, media_type="application/vnd.android.package-archive", filename="GameMode-Pro-latest.apk")


@app.get("/download/android-32bit")
def download_android_32bit_apk():
    apk_path = DOWNLOADS_DIR / "GameMode-Android-32bit.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="Chưa có file APK Android 32-bit trên server")
    return FileResponse(apk_path, media_type="application/vnd.android.package-archive", filename="GameMode-Pro-32bit-latest.apk")


@app.get("/download/ios")
def download_ios_tipa():
    tipa_path = DOWNLOADS_DIR / "GameMode-iOS-TrollStore.tipa"
    ipa_path = DOWNLOADS_DIR / "GameMode-iOS-TrollStore.ipa"
    pkg = tipa_path if tipa_path.exists() else ipa_path
    if not pkg.exists():
        raise HTTPException(status_code=404, detail="Chưa có file .tipa/.ipa iOS trên server (cần build bằng macOS/Xcode hoặc iPhone JB qua build_tipa.sh)")
    return FileResponse(pkg, media_type="application/octet-stream", filename=pkg.name)


@app.get("/download/shizuku")
def download_shizuku_apk():
    apk_path = DOWNLOADS_DIR / "Shizuku.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="Chưa có file Shizuku.apk trên server")
    return FileResponse(apk_path, media_type="application/vnd.android.package-archive", filename="Shizuku-v13.6.0.apk")


@app.get("/download/dns-cloudflare.mobileconfig")
def download_dns_cloudflare():
    cfg = DOWNLOADS_DIR / "dns-cloudflare.mobileconfig"
    if not cfg.exists():
        raise HTTPException(status_code=404, detail="Chưa có profile DNS Cloudflare")
    return FileResponse(cfg, media_type="application/x-apple-aspen-config", filename="GameMode-DNS-Cloudflare.mobileconfig")


@app.get("/download/dns-google.mobileconfig")
def download_dns_google():
    cfg = DOWNLOADS_DIR / "dns-google.mobileconfig"
    if not cfg.exists():
        raise HTTPException(status_code=404, detail="Chưa có profile DNS Google")
    return FileResponse(cfg, media_type="application/x-apple-aspen-config", filename="GameMode-DNS-Google.mobileconfig")


@app.get("/download/dns-adguard.mobileconfig")
def download_dns_adguard():
    cfg = DOWNLOADS_DIR / "dns-adguard.mobileconfig"
    if not cfg.exists():
        raise HTTPException(status_code=404, detail="Chưa có profile DNS AdGuard")
    return FileResponse(cfg, media_type="application/x-apple-aspen-config", filename="GameMode-DNS-AdGuard.mobileconfig")


@app.get("/api/plans")
def list_plans():
    db = get_db()
    rows = db.fetchall("SELECT * FROM plans ORDER BY duration_hours ASC")
    db.close()
    return rows


@app.post("/api/verify")
def verify_key(req: VerifyReq):
    key_code = req.key.strip().upper()
    device_id = req.device_id.strip()
    if not key_code or not device_id:
        raise HTTPException(status_code=400, detail="Thiếu Key hoặc Mã thiết bị (Device ID)")

    db = get_db()
    try:
        row = db.fetchone(
            """
            SELECT k.*, p.name AS plan_name
            FROM license_keys k
            LEFT JOIN plans p ON p.id = k.plan_id
            WHERE k.key_code = ?
            """,
            (key_code,),
        )
        if not row:
            raise HTTPException(status_code=404, detail="Key không tồn tại!")
        if row["status"] == "revoked":
            raise HTTPException(status_code=403, detail="Key này đã bị Admin thu hồi / khóa!")

        now = now_utc()

        if row["status"] == "unused":
            if row["device_id"] and row["device_id"] != device_id:
                raise HTTPException(status_code=403, detail="Key này được cấp riêng cho thiết bị khác!")
            expires = now + timedelta(hours=row["duration_hours"])
            exp_iso = expires.isoformat()
            db.execute(
                "UPDATE license_keys SET status='active', device_id=?, activated_at=?, expires_at=? WHERE id=?",
                (device_id, now.isoformat(), exp_iso, row["id"]),
            )
            db.commit()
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
            raise HTTPException(status_code=403, detail="Key đã được kích hoạt trên thiết bị khác! (1 Key = 1 Máy)")

        exp_iso = row["expires_at"] or now.isoformat()
        expires = datetime.fromisoformat(exp_iso)
        if expires <= now or row["status"] == "expired":
            db.execute("UPDATE license_keys SET status='expired' WHERE id=?", (row["id"],))
            db.commit()
            raise HTTPException(status_code=403, detail="Key đã hết hạn! Vui lòng mua gói mới trên web.")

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
    finally:
        db.close()


@app.post("/api/recover-key")
def recover_key(req: RecoverKeyReq):
    device_id = (req.device_id or "").strip()
    if len(device_id) < 8 or not (device_id.startswith("GMA-") or device_id.startswith("GM-")):
        raise HTTPException(status_code=400, detail="Mã thiết bị không hợp lệ")

    db = get_db()
    try:
        rows = db.fetchall(
            """
            SELECT k.*, p.name AS plan_name
            FROM license_keys k
            LEFT JOIN plans p ON p.id = k.plan_id
            WHERE k.device_id = ? AND k.status = 'active'
            ORDER BY k.id DESC LIMIT 10
            """,
            (device_id,),
        )
        now = now_utc()
        for row in rows:
            exp_iso = row["expires_at"] or ""
            if not exp_iso:
                continue
            try:
                expires = datetime.fromisoformat(exp_iso)
            except Exception:
                continue
            if expires <= now:
                db.execute("UPDATE license_keys SET status='expired' WHERE id=?", (row["id"],))
                continue
            db.commit()
            ts = int(time.time())
            return {
                "valid": True,
                "key_code": row["key_code"],
                "plan_id": row["plan_id"],
                "plan_name": row["plan_name"] or row["plan_id"],
                "is_free_trial": bool(row["is_free_trial"]),
                "expires_at": exp_iso,
                "remaining_seconds": int((expires - now).total_seconds()),
                "timestamp": ts,
                "sig": sign_license_response(row["key_code"], device_id, exp_iso, ts),
            }
        db.commit()
        raise HTTPException(status_code=404, detail="Không tìm thấy Key còn hạn cho thiết bị này")
    finally:
        db.close()


def _issue_free_trial(db: DBConn, device_id: str, plan: Dict[str, Any], customer_name: str, contact: str = "", user_id: Optional[int] = None):
    if not plan["free_first_time"]:
        raise HTTPException(status_code=400, detail=f"{plan['name']} không hỗ trợ miễn phí lần đầu!")

    existing = db.fetchone(
        "SELECT key_code FROM trial_claims WHERE device_id=? AND plan_id=?",
        (device_id, plan["id"]),
    )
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

    db.execute(
        """
        INSERT INTO license_keys (key_code, plan_id, duration_hours, status, device_id, is_free_trial, created_at, activated_at, expires_at, note)
        VALUES (?, ?, ?, 'active', ?, 1, ?, ?, ?, ?)
        """,
        (key_code, plan["id"], plan["duration_hours"], device_id, now.isoformat(), now.isoformat(), exp_iso, "Miễn phí lần đầu"),
    )
    db.execute(
        "INSERT INTO trial_claims (device_id, plan_id, key_code, claimed_at) VALUES (?, ?, ?, ?)",
        (device_id, plan["id"], key_code, now.isoformat()),
    )
    db.execute(
        """
        INSERT INTO orders (order_code, plan_id, device_id, customer_name, customer_contact, amount_vnd, is_free_trial, status, key_code, user_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 0, 1, 'approved', ?, ?, ?, ?)
        """,
        (order_code, plan["id"], device_id, customer_name, contact, key_code, user_id, now.isoformat(), now.isoformat()),
    )
    db.commit()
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
def claim_trial(req: ClaimTrialReq, authorization: Optional[str] = Header(default=None)):
    device_id = req.device_id.strip()
    if not device_id or len(device_id) < 6:
        raise HTTPException(status_code=400, detail="Mã thiết bị (Device ID) không hợp lệ!")

    db = get_db()
    try:
        user = get_optional_user(db, authorization)
        plan = db.fetchone("SELECT * FROM plans WHERE id=?", (req.plan_id,))
        if not plan:
            raise HTTPException(status_code=404, detail="Không tìm thấy gói!")
        return _issue_free_trial(db, device_id, plan, req.customer_name or (user["display_name"] if user else "Khách dùng thử"), user["contact"] if user else "", user["id"] if user else None)
    finally:
        db.close()


def _get_client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _calc_order_remaining_seconds(created_at: Optional[str]) -> int:
    if not created_at:
        return ORDER_TIMEOUT_SECONDS
    try:
        created_dt = datetime.fromisoformat(created_at)
        return max(0, int(ORDER_TIMEOUT_SECONDS - (now_utc() - created_dt).total_seconds()))
    except Exception:
        return ORDER_TIMEOUT_SECONDS


def _check_order_rate_limit(client_ip: str, device_id: str) -> None:
    now_ts = time.time()
    window = 120.0
    if len(ORDER_RATE_LIMIT) > 500:
        stale = [k for k, vals in ORDER_RATE_LIMIT.items() if not vals or vals[-1] < now_ts - window]
        for k in stale:
            ORDER_RATE_LIMIT.pop(k, None)

    ip_key = f"ip:{client_ip}"
    dev_key = f"dev:{device_id.upper()}"
    ip_hist = [t for t in ORDER_RATE_LIMIT.get(ip_key, []) if now_ts - t < window]
    dev_hist = [t for t in ORDER_RATE_LIMIT.get(dev_key, []) if now_ts - t < window]
    if len(ip_hist) >= 6 or len(dev_hist) >= 4:
        raise HTTPException(
            status_code=429,
            detail="Bạn thao tác quá nhanh! Vui lòng đợi vài giây rồi thử lại.",
        )
    ip_hist.append(now_ts)
    dev_hist.append(now_ts)
    ORDER_RATE_LIMIT[ip_key] = ip_hist
    ORDER_RATE_LIMIT[dev_key] = dev_hist


def _build_order_payload(order_row: Dict[str, Any], st: Dict[str, str], reused: bool = False) -> Dict[str, Any]:
    rem = _calc_order_remaining_seconds(order_row.get("created_at")) if order_row.get("status") == "pending" else 0
    return {
        "order_code": order_row["order_code"],
        "status": order_row["status"],
        "plan_id": order_row["plan_id"],
        "plan_name": order_row.get("plan_name") or order_row["plan_id"],
        "device_id": order_row.get("device_id") or "",
        "amount_vnd": order_row["amount_vnd"],
        "key_code": order_row.get("key_code") or "",
        "is_free_trial": bool(order_row.get("is_free_trial")),
        "bank_id": st.get("bank_id", ""),
        "bank_account": st.get("bank_account", ""),
        "bank_owner": st.get("bank_owner", ""),
        "qr_url": f"/api/orders/{urllib.parse.quote(order_row['order_code'])}/qr",
        "expires_in_seconds": rem,
        "reused": reused,
    }


def _fetch_qr_image_bytes(
    bank_id: str, bank_account: str, amount_vnd: int, order_code: str, bank_owner: str
) -> Tuple[bytes, str]:
    now_ts = time.time()
    cache_key = f"{bank_id}|{bank_account}|{int(amount_vnd)}|{order_code}"
    cached = QR_IMAGE_CACHE.get(cache_key)
    if cached and (now_ts - cached[0]) < 600:
        return cached[1], cached[2]

    if len(QR_IMAGE_CACHE) > 200:
        stale = [k for k, v in QR_IMAGE_CACHE.items() if (now_ts - v[0]) >= 600]
        for k in stale:
            QR_IMAGE_CACHE.pop(k, None)
        if len(QR_IMAGE_CACHE) > 200:
            for k in list(QR_IMAGE_CACHE.keys())[:50]:
                QR_IMAGE_CACHE.pop(k, None)

    headers = {"User-Agent": "Mozilla/5.0 (compatible; GameModePro/6.0)"}

    # Primary: SePay VietQR generator returns a real binary PNG (works natively with iOS Photos & Share Sheet!)
    sepay_qs = urllib.parse.urlencode({
        "acc": bank_account,
        "bank": bank_id,
        "amount": str(int(amount_vnd)),
        "des": order_code,
        "template": "compact",
    })
    sepay_url = f"https://qr.sepay.vn/img?{sepay_qs}"
    try:
        req = urllib.request.Request(sepay_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read()
        if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 500:
            QR_IMAGE_CACHE[cache_key] = (now_ts, data, "image/png")
            return data, "image/png"
        if data[:2] == b"\xff\xd8" and len(data) > 500:
            QR_IMAGE_CACHE[cache_key] = (now_ts, data, "image/jpeg")
            return data, "image/jpeg"
    except Exception:
        pass

    # Fallback: VietQR same-origin proxy (zero CORS errors; frontend rasterizes SVG -> PNG if needed)
    vietqr_qs = urllib.parse.urlencode({
        "amount": str(int(amount_vnd)),
        "addInfo": order_code,
        "accountName": bank_owner or "",
    })
    vietqr_url = (
        f"https://img.vietqr.io/image/"
        f"{urllib.parse.quote(bank_id)}-{urllib.parse.quote(bank_account)}-compact2.png?{vietqr_qs}"
    )
    try:
        req = urllib.request.Request(vietqr_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read()
        if len(data) > 200:
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                ctype = "image/png"
            elif data[:2] == b"\xff\xd8":
                ctype = "image/jpeg"
            else:
                ctype = "image/svg+xml"
            QR_IMAGE_CACHE[cache_key] = (now_ts, data, ctype)
            return data, ctype
    except Exception:
        pass

    raise HTTPException(status_code=502, detail="Không tải được ảnh mã VietQR lúc này, vui lòng thử lại!")


@app.post("/api/orders")
def create_order(req: CreateOrderReq, request: Request, authorization: Optional[str] = Header(default=None)):
    device_id = req.device_id.strip()
    if not device_id or len(device_id) < 6:
        raise HTTPException(status_code=400, detail="Vui lòng nhập đúng Mã thiết bị (copy từ app Game Mode)")

    db = get_db()
    try:
        expire_stale_pending_orders(db)
        user = get_optional_user(db, authorization)
        uid = user["id"] if user else None
        plan = db.fetchone("SELECT * FROM plans WHERE id=?", (req.plan_id,))
        if not plan:
            raise HTTPException(status_code=404, detail="Gói không tồn tại")

        if req.is_free_trial:
            return _issue_free_trial(db, device_id, plan, req.customer_name or "Khách dùng thử", req.customer_contact or "", uid)

        st = get_settings(db)
        existing = db.fetchone(
            """
            SELECT o.*, p.name AS plan_name
            FROM orders o
            LEFT JOIN plans p ON p.id = o.plan_id
            WHERE UPPER(o.device_id) = UPPER(?) AND o.status = 'pending' AND o.is_free_trial = 0
            ORDER BY o.id DESC LIMIT 1
            """,
            (device_id,),
        )
        if existing:
            rem = _calc_order_remaining_seconds(existing.get("created_at"))
            if rem > 30:
                if existing["plan_id"] == plan["id"]:
                    return _build_order_payload(existing, st, reused=True)
                if req.replace_pending:
                    db.execute("UPDATE orders SET status='cancelled', updated_at=? WHERE id=?", (iso_now(), existing["id"]))
                    db.commit()
                else:
                    return JSONResponse(
                        status_code=409,
                        content={
                            "detail": f"Thiết bị đang có đơn {existing['order_code']} ({existing.get('plan_name') or existing['plan_id']}) chờ thanh toán!",
                            "pending_order": _build_order_payload(existing, st, reused=True),
                        },
                    )

        _check_order_rate_limit(_get_client_ip(request), device_id)

        order_code = gen_order_code()
        now = iso_now()
        db.execute(
            """
            INSERT INTO orders (order_code, plan_id, device_id, customer_name, customer_contact, amount_vnd, is_free_trial, status, key_code, user_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, 'pending', '', ?, ?, ?)
            """,
            (order_code, plan["id"], device_id, req.customer_name or "Khách hàng", req.customer_contact or "", plan["price_vnd"], uid, now, now),
        )
        db.commit()
        return {
            "order_code": order_code,
            "status": "pending",
            "plan_id": plan["id"],
            "plan_name": plan["name"],
            "device_id": device_id,
            "amount_vnd": plan["price_vnd"],
            "key_code": "",
            "is_free_trial": False,
            "bank_id": st.get("bank_id", ""),
            "bank_account": st.get("bank_account", ""),
            "bank_owner": st.get("bank_owner", ""),
            "qr_url": f"/api/orders/{urllib.parse.quote(order_code)}/qr",
            "expires_in_seconds": ORDER_TIMEOUT_SECONDS,
            "reused": False,
        }
    finally:
        db.close()


@app.get("/api/lookup")
def lookup_orders_or_device(q: str):
    raw = (q or "").strip()
    if len(raw) < 4:
        raise HTTPException(status_code=400, detail="Vui lòng nhập Mã đơn hàng (ORD...) hoặc Mã thiết bị (GMA-... / GM-...)")
    clean_upper = raw.upper()
    clean_nodash = clean_upper.replace("-", "")
    db = get_db()
    expire_stale_pending_orders(db)
    rows = db.fetchall(
        """
        SELECT o.order_code, o.plan_id, p.name AS plan_name, o.device_id, o.customer_name,
               o.amount_vnd, o.is_free_trial, o.status, o.key_code, o.created_at,
               k.status AS key_status, k.expires_at AS key_expires_at
        FROM orders o
        LEFT JOIN plans p ON p.id = o.plan_id
        LEFT JOIN license_keys k ON k.key_code = o.key_code AND o.key_code <> ''
        WHERE REPLACE(UPPER(o.order_code), '-', '') = ?
           OR UPPER(o.device_id) = ?
           OR REPLACE(UPPER(o.device_id), '-', '') = ?
        ORDER BY o.id DESC LIMIT 20
        """,
        (clean_nodash, clean_upper, clean_nodash),
    )
    db.close()
    if not rows:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng hoặc Key nào cho mã này!")
    return {"query": raw, "results": rows}


@app.get("/api/orders/{order_code}")
def check_order(order_code: str):
    code_clean = order_code.strip().upper().replace("-", "")
    db = get_db()
    try:
        expire_stale_pending_orders(db)
        row = db.fetchone(
            """
            SELECT o.*, p.name AS plan_name
            FROM orders o
            LEFT JOIN plans p ON p.id = o.plan_id
            WHERE REPLACE(UPPER(o.order_code), '-', '') = ?
            """,
            (code_clean,),
        )
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy mã đơn hàng này")
        st = get_settings(db)
        row["bank_id"] = st.get("bank_id", "")
        row["bank_account"] = st.get("bank_account", "")
        row["bank_owner"] = st.get("bank_owner", "")
        row["qr_url"] = f"/api/orders/{urllib.parse.quote(row['order_code'])}/qr"
        if row["status"] == "pending":
            row["expires_in_seconds"] = _calc_order_remaining_seconds(row.get("created_at"))
        else:
            row["expires_in_seconds"] = 0
        return row
    finally:
        db.close()


@app.get("/api/orders/{order_code}/qr")
def get_order_qr_image(order_code: str, download: int = 0):
    code_clean = order_code.strip().upper().replace("-", "")
    db = get_db()
    try:
        row = db.fetchone(
            "SELECT order_code, amount_vnd, status FROM orders WHERE REPLACE(UPPER(order_code), '-', '') = ?",
            (code_clean,),
        )
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy mã đơn hàng này")
        st = get_settings(db)
    finally:
        db.close()

    bank_id = (st.get("bank_id") or "").strip()
    bank_account = (st.get("bank_account") or "").strip()
    bank_owner = (st.get("bank_owner") or "").strip()
    if not bank_id or not bank_account:
        raise HTTPException(status_code=400, detail="Hệ thống chưa cấu hình tài khoản ngân hàng VietQR!")

    img_bytes, content_type = _fetch_qr_image_bytes(
        bank_id, bank_account, int(row["amount_vnd"] or 0), row["order_code"], bank_owner
    )
    ext = ".png" if content_type == "image/png" else (".jpg" if content_type == "image/jpeg" else ".svg")
    disp = "attachment" if download else "inline"
    return Response(
        content=img_bytes,
        media_type=content_type,
        headers={
            "Content-Disposition": f'{disp}; filename="VietQR-{row["order_code"]}{ext}"',
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/api/orders/{order_code}/cancel")
def cancel_order(order_code: str):
    code_clean = order_code.strip().upper().replace("-", "")
    db = get_db()
    try:
        row = db.fetchone(
            "SELECT id, order_code, status FROM orders WHERE REPLACE(UPPER(order_code), '-', '') = ?",
            (code_clean,),
        )
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy mã đơn hàng này")
        if row["status"] == "pending":
            db.execute("UPDATE orders SET status='cancelled', updated_at=? WHERE id=?", (iso_now(), row["id"]))
            db.commit()
        return {"ok": True, "order_code": row["order_code"], "status": "cancelled" if row["status"] == "pending" else row["status"]}
    finally:
        db.close()


# ---------------- Automatic Bank Webhooks (SePay / Casso / PayOS) ----------------

def _process_incoming_transfer(db: DBConn, provider: str, amount_vnd: int, content: str) -> Dict[str, Any]:
    expire_stale_pending_orders(db)
    suffix = extract_order_code(content)
    if not suffix:
        db.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, '', ?, ?, 'NO_ORDER_CODE', ?)",
            (provider, amount_vnd, content[:200], iso_now()),
        )
        db.commit()
        return {"matched": False, "reason": "No order code found in transfer content"}

    order = db.fetchone(
        "SELECT * FROM orders WHERE REPLACE(UPPER(order_code), '-', '') = ?",
        ("ORD" + suffix,),
    )

    if not order:
        db.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, 'ORDER_NOT_FOUND', ?)",
            (provider, "ORD" + suffix, amount_vnd, content[:200], iso_now()),
        )
        db.commit()
        return {"matched": False, "reason": "Order not found"}

    if order["status"] == "approved":
        return {"matched": True, "already_approved": True, "order_code": order["order_code"], "key_code": order["key_code"]}

    if order["status"] in ("expired", "cancelled", "rejected"):
        db.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (provider, order["order_code"], amount_vnd, content[:200], f"IGNORED ({order['status'].upper()})", iso_now()),
        )
        db.commit()
        return {"matched": False, "reason": f"Order is {order['status']}"}

    if amount_vnd < order["amount_vnd"]:
        db.execute(
            "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (provider, order["order_code"], amount_vnd, content[:200], f"UNDERPAID ({amount_vnd} < {order['amount_vnd']})", iso_now()),
        )
        db.commit()
        return {"matched": False, "reason": "Insufficient amount"}

    key_code = approve_order_internal(db, order, f"Auto-{provider}")
    db.execute(
        "INSERT INTO webhook_logs (provider, order_code, amount_vnd, content, result, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (provider, order["order_code"], amount_vnd, content[:200], f"APPROVED -> {key_code}", iso_now()),
    )
    db.commit()
    return {"matched": True, "order_code": order["order_code"], "key_code": key_code}


@app.post("/api/webhook/sepay")
async def webhook_sepay(request: Request, authorization: Optional[str] = Header(default=None)):
    db = get_db()
    try:
        secret = get_settings(db).get("webhook_secret", "")
        if secret:
            expected = f"Apikey {secret}"
            if not authorization or authorization.strip() != expected:
                raise HTTPException(status_code=401, detail="Invalid SePay Apikey")
        payload = await request.json()
        if str(payload.get("transferType", "in")).lower() != "in":
            return {"success": True, "ignored": "outgoing"}
        amount = int(float(payload.get("transferAmount", 0)))
        content = str(payload.get("content") or payload.get("description") or "")
        res = _process_incoming_transfer(db, "SePay", amount, content)
        return {"success": True, **res}
    finally:
        db.close()


@app.post("/api/webhook/casso")
async def webhook_casso(request: Request, secure_token: Optional[str] = Header(default=None, alias="secure-token")):
    db = get_db()
    try:
        secret = get_settings(db).get("webhook_secret", "")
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
            results.append(_process_incoming_transfer(db, "Casso", amount, content))
        return {"success": True, "processed": results}
    finally:
        db.close()


@app.post("/api/webhook/payos")
async def webhook_payos(request: Request, x_webhook_secret: Optional[str] = Header(default=None)):
    db = get_db()
    try:
        secret = get_settings(db).get("webhook_secret", "")
        payload = await request.json()
        if payload.get("code") not in (None, "00", 0):
            return {"success": True, "ignored": "non-zero code"}
        if secret and x_webhook_secret and x_webhook_secret.strip() != secret:
            raise HTTPException(status_code=401, detail="Invalid PayOS secret")
        data = payload.get("data", payload)
        amount = int(float(data.get("amount", 0)))
        content = str(data.get("description") or data.get("orderCode") or "")
        res = _process_incoming_transfer(db, "PayOS", amount, content)
        return {"success": True, **res}
    finally:
        db.close()


# ---------------- Admin API ----------------

@app.post("/api/admin/login")
def admin_login(req: AdminLoginReq):
    if req.password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Sai mật khẩu Admin!")
    token = secrets.token_hex(24)
    ADMIN_TOKENS.add(token)
    return {"token": token}


@app.get("/api/admin/stats")
def admin_stats(actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    expire_stale_pending_orders(db)
    is_full_admin = actor.get("role") == "admin"
    rev = db.fetchval("SELECT COALESCE(SUM(amount_vnd), 0) FROM orders WHERE status='approved'") if is_full_admin else None
    pending = db.fetchval("SELECT COUNT(*) FROM orders WHERE status='pending'")
    active_keys = db.fetchval("SELECT COUNT(*) FROM license_keys WHERE status='active'")
    total_keys = db.fetchval("SELECT COUNT(*) FROM license_keys")
    trials = db.fetchval("SELECT COUNT(*) FROM trial_claims")
    users = db.fetchval("SELECT COUNT(*) FROM users")
    incidents = db.fetchval("SELECT COUNT(*) FROM incident_reports") or 0
    auto_used = count_monthly_auto_approvals(db)

    # 7-day rolling revenue & approved order count (UTC+7 Vietnam time, DB-agnostic)
    vn_tz = timezone(timedelta(hours=7))
    now_vn = datetime.now(vn_tz)
    day_keys = []
    buckets: Dict[str, Dict[str, Any]] = {}
    wd_map = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
    for offset in range(6, -1, -1):
        d = (now_vn - timedelta(days=offset)).date()
        dk = d.isoformat()
        day_keys.append(dk)
        buckets[dk] = {
            "date": dk,
            "label": wd_map[d.weekday()],
            "short_date": d.strftime("%d/%m"),
            "revenue_vnd": 0,
            "orders": 0,
        }

    cutoff_iso = (now_utc() - timedelta(days=8)).isoformat()
    recent_approved = db.fetchall(
        "SELECT amount_vnd, created_at FROM orders WHERE status='approved' AND created_at >= ?",
        (cutoff_iso,),
    )
    for r in recent_approved:
        try:
            dt = datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dk = dt.astimezone(vn_tz).date().isoformat()
            if dk in buckets:
                buckets[dk]["orders"] += 1
                if is_full_admin:
                    buckets[dk]["revenue_vnd"] += int(r["amount_vnd"] or 0)
        except Exception:
            pass
    daily_7d = [buckets[k] for k in day_keys]
    today_rev = daily_7d[-1]["revenue_vnd"] if is_full_admin else None
    today_orders = daily_7d[-1]["orders"]

    db.close()
    return {
        "role": actor.get("role"),
        "revenue_vnd": rev,
        "today_revenue_vnd": today_rev,
        "today_orders": today_orders,
        "daily_7d": daily_7d,
        "pending_orders": pending,
        "active_keys": active_keys,
        "total_keys": total_keys,
        "total_trials": trials,
        "total_users": users,
        "total_incidents": incidents,
        "sepay_auto_used": auto_used,
        "sepay_auto_limit": SEPAY_FREE_MONTHLY_LIMIT,
        "db_engine": "postgresql" if USE_PG else "sqlite",
    }


@app.get("/api/admin/orders")
def admin_list_orders(actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    expire_stale_pending_orders(db)
    auto_used = count_monthly_auto_approvals(db)
    quota_exhausted = auto_used >= SEPAY_FREE_MONTHLY_LIMIT
    rows = db.fetchall(
        """
        SELECT o.*, p.name AS plan_name
        FROM orders o
        LEFT JOIN plans p ON p.id = o.plan_id
        ORDER BY o.id DESC LIMIT 200
        """
    )
    now = now_utc()
    for r in rows:
        needs_manual = False
        if r.get("status") == "pending":
            if quota_exhausted:
                needs_manual = True
            elif r.get("created_at"):
                try:
                    age = (now - datetime.fromisoformat(r["created_at"])).total_seconds()
                    if age >= AUTO_FALLBACK_WAIT_SECONDS:
                        needs_manual = True
                except Exception:
                    needs_manual = True
        r["needs_manual_notify"] = needs_manual
    db.close()
    return rows


@app.post("/api/admin/orders/{order_id}/approve")
def admin_approve_order(order_id: int, actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    try:
        order = db.fetchone("SELECT * FROM orders WHERE id=?", (order_id,))
        if not order:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
        key_code = approve_order_internal(db, order, f"Staff:{actor.get('username')}")
        write_audit(db, actor, "APPROVE_ORDER", order.get("order_code", str(order_id)), f"Key={key_code}")
        db.commit()
        return {"ok": True, "key_code": key_code}
    finally:
        db.close()


@app.post("/api/admin/orders/{order_id}/simulate-webhook")
def admin_simulate_webhook(order_id: int, actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    try:
        order = db.fetchone("SELECT * FROM orders WHERE id=?", (order_id,))
        if not order:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
        res = _process_incoming_transfer(db, "SePay-Test", order["amount_vnd"], f"CHUYEN KHOAN {order['order_code']}")
        write_audit(db, actor, "SIMULATE_WEBHOOK", order.get("order_code", str(order_id)), str(res))
        db.commit()
        return {"ok": True, **res}
    finally:
        db.close()


@app.post("/api/admin/orders/{order_id}/reject")
def admin_reject_order(order_id: int, actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    order = db.fetchone("SELECT order_code FROM orders WHERE id=?", (order_id,))
    db.execute("UPDATE orders SET status='rejected', updated_at=? WHERE id=?", (iso_now(), order_id))
    write_audit(db, actor, "REJECT_ORDER", order["order_code"] if order else str(order_id), "")
    db.commit()
    db.close()
    return {"ok": True}


@app.get("/api/admin/keys")
def admin_list_keys(actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    rows = db.fetchall(
        """
        SELECT k.*, p.name AS plan_name
        FROM license_keys k
        LEFT JOIN plans p ON p.id = k.plan_id
        ORDER BY k.id DESC LIMIT 300
        """
    )
    db.close()
    return rows


@app.post("/api/admin/keys/generate")
def admin_generate_keys(req: GenerateKeyReq, actor: Dict[str, Any] = Depends(require_staff)):
    max_qty = 50 if actor.get("role") == "admin" else 5
    qty = max(1, min(max_qty, req.quantity))
    db = get_db()
    try:
        plan = db.fetchone("SELECT * FROM plans WHERE id=?", (req.plan_id,))
        if not plan:
            raise HTTPException(status_code=404, detail="Gói không tồn tại")

        now = iso_now()
        created = []
        for _ in range(qty):
            kc = gen_key_code()
            db.execute(
                """
                INSERT INTO license_keys (key_code, plan_id, duration_hours, status, is_free_trial, created_at, note)
                VALUES (?, ?, ?, 'unused', 0, ?, ?)
                """,
                (kc, plan["id"], plan["duration_hours"], now, req.note or f"Tạo bởi {actor.get('username')}"),
            )
            created.append(kc)
        write_audit(db, actor, "GENERATE_KEYS", f"{plan['id']} x{qty}", ", ".join(created[:3]))
        db.commit()
        return {"ok": True, "keys": created}
    finally:
        db.close()


@app.post("/api/admin/keys/{key_id}/revoke")
def admin_revoke_key(key_id: int, actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    row = db.fetchone("SELECT key_code FROM license_keys WHERE id=?", (key_id,))
    db.execute("UPDATE license_keys SET status='revoked' WHERE id=?", (key_id,))
    write_audit(db, actor, "REVOKE_KEY", row["key_code"] if row else str(key_id), "")
    db.commit()
    db.close()
    return {"ok": True}


@app.post("/api/admin/keys/{key_id}/reset-device")
def admin_reset_device(key_id: int, actor: Dict[str, Any] = Depends(require_staff)):
    db = get_db()
    row = db.fetchone("SELECT key_code, device_id FROM license_keys WHERE id=?", (key_id,))
    db.execute("UPDATE license_keys SET device_id=NULL WHERE id=?", (key_id,))
    write_audit(db, actor, "RESET_DEVICE", row["key_code"] if row else str(key_id), f"old={row.get('device_id') if row else ''}")
    db.commit()
    db.close()
    return {"ok": True}


@app.put("/api/admin/plans/{plan_id}")
def admin_update_plan(plan_id: str, req: UpdatePlanReq, actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    db.execute(
        "UPDATE plans SET price_vnd=?, free_first_time=? WHERE id=?",
        (max(0, req.price_vnd), 1 if req.free_first_time else 0, plan_id),
    )
    write_audit(db, actor, "UPDATE_PLAN", plan_id, f"price={req.price_vnd} free={req.free_first_time}")
    db.commit()
    db.close()
    return {"ok": True}


@app.get("/api/admin/settings")
def admin_get_settings(actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    st = get_settings(db)
    # Never leak raw Gemini key back in full; expose configured flag + masked preview
    raw_gk = (st.get("gemini_api_key") or "").strip()
    st["gemini_configured"] = "1" if raw_gk else "0"
    st["gemini_api_key"] = (raw_gk[:6] + "..." + raw_gk[-4:]) if len(raw_gk) > 12 else ("***" if raw_gk else "")
    logs = db.fetchall("SELECT * FROM webhook_logs ORDER BY id DESC LIMIT 30")
    db.close()
    return {"settings": st, "webhook_logs": logs}


@app.put("/api/admin/settings")
def admin_save_settings(req: UpdateSettingsReq, actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    updates = {
        "bank_id": req.bank_id.strip().upper(),
        "bank_account": req.bank_account.strip(),
        "bank_owner": req.bank_owner.strip().upper(),
        "webhook_secret": req.webhook_secret.strip(),
        "support_contact": (req.support_contact or "").strip()[:120],
    }
    if req.gemini_api_key is not None:
        gk = req.gemini_api_key.strip()
        if gk == "":
            updates["gemini_api_key"] = ""
        elif "..." not in gk and gk != "***":
            updates["gemini_api_key"] = gk
    for k, v in updates.items():
        upsert_setting(db, k, v)
    write_audit(db, actor, "UPDATE_SETTINGS", "payment/bot", f"bank={updates['bank_id']}")
    db.commit()
    db.close()
    return {"ok": True}


@app.put("/api/admin/app-update")
def admin_save_app_update(req: UpdateAppReleaseReq, actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    plat = (req.platform or "android").strip().lower()
    if plat == "ios":
        prefix = "ios_"
        fallback_name = "7.0 (TrollStore / JB)"
    elif plat in ("android_32bit", "android32", "32bit"):
        prefix = "android_32bit_"
        fallback_name = "7.0 (32-bit)"
    else:
        prefix = "android_"
        fallback_name = "7.0"
    for k, v in {
        prefix + "version_code": str(max(1, req.version_code)),
        prefix + "version": req.version_name.strip() or fallback_name,
        prefix + "changelog": req.changelog.strip() or "Cập nhật mới",
        prefix + "force_update": "1" if req.force_update else "0",
    }.items():
        upsert_setting(db, k, v)
    write_audit(db, actor, "UPDATE_OTA", f"{plat} v{req.version_name} ({req.version_code})", "")
    db.commit()
    db.close()
    return {"ok": True}


@app.get("/api/admin/users")
def admin_list_users(actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    rows = db.fetchall(
        "SELECT id, username, display_name, contact, default_device_id, role, COALESCE(is_active, 1) AS is_active, created_at FROM users ORDER BY id DESC LIMIT 200"
    )
    db.close()
    return rows


@app.put("/api/admin/users/{user_id}/role")
def admin_update_user_role(user_id: int, req: UpdateUserRoleReq, actor: Dict[str, Any] = Depends(require_admin)):
    role = (req.role or "").strip().lower()
    if role not in ("user", "support", "admin"):
        raise HTTPException(status_code=400, detail="Vai trò chỉ chấp nhận: user, support, admin")
    db = get_db()
    try:
        target = db.fetchone("SELECT id, username, role FROM users WHERE id=?", (user_id,))
        if not target:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
        if target["username"] == ADMIN_USERNAME and (role != "admin" or not req.is_active):
            raise HTTPException(status_code=400, detail="Không thể hạ quyền hoặc khóa tài khoản Quản trị gốc!")
        if actor.get("id") and int(actor["id"]) == int(user_id) and (role != "admin" or not req.is_active):
            raise HTTPException(status_code=400, detail="Không thể tự hạ quyền hoặc tự khóa chính mình!")
        db.execute(
            "UPDATE users SET role=?, is_active=? WHERE id=?",
            (role, 1 if req.is_active else 0, user_id),
        )
        if not req.is_active:
            db.execute("DELETE FROM user_sessions WHERE user_id=?", (user_id,))
        write_audit(db, actor, "UPDATE_USER_ROLE", target["username"], f"role={role} active={req.is_active}")
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/admin/audit-logs")
def admin_audit_logs(actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    rows = db.fetchall("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 120")
    db.close()
    return rows


# ---------------- Anonymous Incident Telemetry API ----------------

@app.post("/api/report-incident")
def report_incident(req: ReportIncidentReq, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    dev_id = (req.device_id or "").strip()[:48]
    rl_key = f"{client_ip}|{dev_id}"
    now_ts = time.time()
    # Prune stale keys occasionally to keep memory bounded
    if len(INCIDENT_RATE_LIMIT) > 500:
        cutoff = now_ts - 600
        stale = [k for k, vals in INCIDENT_RATE_LIMIT.items() if not vals or vals[-1] < cutoff]
        for k in stale:
            INCIDENT_RATE_LIMIT.pop(k, None)
    hist = [t for t in INCIDENT_RATE_LIMIT.get(rl_key, []) if now_ts - t < 600]
    if len(hist) >= 15:
        raise HTTPException(status_code=429, detail="Quá nhiều báo cáo trong thời gian ngắn")
    hist.append(now_ts)
    INCIDENT_RATE_LIMIT[rl_key] = hist

    allowed_types = {"APP_CRASH", "PAIRING_FAIL", "OPTIMIZE_FAIL", "RESTORE_VERIFY_FAIL", "MANUAL_FEEDBACK", "SESSION_SUMMARY"}
    ev = (req.event_type or "").strip().upper()[:32]
    if ev not in allowed_types:
        ev = "MANUAL_FEEDBACK"

    summary = (req.summary or "").strip()[:260]
    detail = (req.detail or "").strip()[:1800]

    db = get_db()
    try:
        db.execute(
            """
            INSERT INTO incident_reports (
                device_id, app_version, app_version_code, abi,
                manufacturer, brand, model, oem, soc,
                android_sdk, ram_total_mb, device_tier, engine,
                event_type, summary, detail, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dev_id,
                (req.app_version or "").strip()[:24],
                int(req.app_version_code or 0),
                (req.abi or "").strip()[:16],
                (req.manufacturer or "").strip()[:40],
                (req.brand or "").strip()[:40],
                (req.model or "").strip()[:60],
                (req.oem or "").strip()[:24],
                (req.soc or "").strip()[:60],
                int(req.android_sdk or 0),
                int(req.ram_total_mb or 0),
                int(req.device_tier or 0),
                (req.engine or "").strip()[:24],
                ev,
                summary,
                detail,
                iso_now(),
            ),
        )
        # Keep DB lightweight: prune > 30 days and cap at newest 2000 records
        cutoff_iso = (now_utc() - timedelta(days=30)).isoformat()
        db.execute("DELETE FROM incident_reports WHERE created_at < ?", (cutoff_iso,))
        total_cnt = db.fetchval("SELECT COUNT(*) FROM incident_reports") or 0
        if total_cnt > 2000:
            db.execute(
                "DELETE FROM incident_reports WHERE id NOT IN (SELECT id FROM incident_reports ORDER BY id DESC LIMIT 2000)"
            )
        db.commit()
    finally:
        db.close()
    return {"ok": True}


@app.get("/api/admin/incidents")
def admin_list_incidents(
    event_type: Optional[str] = None,
    oem: Optional[str] = None,
    limit: int = 120,
    actor: Dict[str, Any] = Depends(require_staff),
):
    lim = max(1, min(300, int(limit)))
    db = get_db()
    try:
        where = []
        params: List[Any] = []
        if event_type and event_type.strip():
            where.append("event_type = ?")
            params.append(event_type.strip().upper())
        if oem and oem.strip():
            where.append("oem = ?")
            params.append(oem.strip().upper())
        w_sql = (" WHERE " + " AND ".join(where)) if where else ""
        items = db.fetchall(
            f"SELECT * FROM incident_reports{w_sql} ORDER BY id DESC LIMIT {lim}",
            tuple(params),
        )
        total = db.fetchval("SELECT COUNT(*) FROM incident_reports") or 0
        by_event = db.fetchall(
            "SELECT event_type, COUNT(*) AS cnt FROM incident_reports GROUP BY event_type ORDER BY cnt DESC"
        )
        top_models = db.fetchall(
            "SELECT manufacturer, model, oem, COUNT(*) AS cnt FROM incident_reports GROUP BY manufacturer, model, oem ORDER BY cnt DESC LIMIT 10"
        )
    finally:
        db.close()
    return {
        "total": total,
        "by_event": by_event,
        "top_models": top_models,
        "items": items,
    }


@app.delete("/api/admin/incidents/{incident_id}")
def admin_delete_incident(incident_id: int, actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    db.execute("DELETE FROM incident_reports WHERE id = ?", (incident_id,))
    write_audit(db, actor, "DELETE_INCIDENT", str(incident_id), "")
    db.commit()
    db.close()
    return {"ok": True}


@app.delete("/api/admin/incidents")
def admin_clear_incidents(actor: Dict[str, Any] = Depends(require_admin)):
    db = get_db()
    db.execute("DELETE FROM incident_reports")
    write_audit(db, actor, "CLEAR_INCIDENTS", "all", "")
    db.commit()
    db.close()
    return {"ok": True}


# ---------------- Hybrid 24/7 Support Chatbot API ----------------

def _try_gemini_reply(api_key: str, user_msg: str, context_facts: str, history: Optional[List[Dict[str, str]]]) -> Optional[str]:
    if not api_key or len(api_key) < 12:
        return None
    try:
        sys_prompt = (
            "Bạn là trợ lý hỗ trợ khách hàng 24/7 của nền tảng Game Mode Pro (tối ưu hiệu năng chơi game Android & iOS). "
            "Trả lời ngắn gọn, thân thiện, thực tế bằng tiếng Việt (tối đa 6 dòng), dùng đúng sự thật bên dưới và KHÔNG bịa giá hay tính năng.\n"
            f"{context_facts}"
        )
        contents = []
        if history:
            for turn in history[-4:]:
                role = "model" if turn.get("role") == "bot" else "user"
                txt = str(turn.get("text") or "").strip()[:300]
                if txt:
                    contents.append({"role": role, "parts": [{"text": txt}]})
        contents.append({"role": "user", "parts": [{"text": user_msg[:500]}]})
        body = json.dumps({
            "system_instruction": {"parts": [{"text": sys_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 320},
        }).encode("utf-8")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cands = data.get("candidates") or []
        if cands:
            parts = (cands[0].get("content") or {}).get("parts") or []
            if parts and parts[0].get("text"):
                return str(parts[0]["text"]).strip()
    except Exception:
        return None
    return None


@app.post("/api/chat")
def support_chat(req: ChatReq, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    now_ts = time.time()
    if len(CHAT_RATE_LIMIT) > 500:
        stale = [k for k, vals in CHAT_RATE_LIMIT.items() if not vals or vals[-1] < now_ts - 300]
        for k in stale:
            CHAT_RATE_LIMIT.pop(k, None)
    hist = [t for t in CHAT_RATE_LIMIT.get(client_ip, []) if now_ts - t < 300]
    if len(hist) >= 35:
        raise HTTPException(status_code=429, detail="Bạn gửi tin hơi nhanh, đợi vài giây rồi hỏi tiếp nhé!")
    hist.append(now_ts)
    CHAT_RATE_LIMIT[client_ip] = hist

    raw_msg = (req.message or "").strip()[:500]
    if not raw_msg:
        raise HTTPException(status_code=400, detail="Vui lòng nhập nội dung câu hỏi")
    low = raw_msg.lower()

    db = get_db()
    try:
        st = get_settings(db)
        plans = db.fetchall("SELECT * FROM plans ORDER BY duration_hours ASC")
        and_ver = st.get("android_version", "6.0 (Adaptive Pro)")
        ios_ver = st.get("ios_version", "7.0 (TrollStore / JB)")
        support_contact = (st.get("support_contact") or "").strip()
        gemini_key = (st.get("gemini_api_key") or "").strip()

        # 1. Direct live Order / Device ID lookup inside chat!
        ord_m = re.search(r"(ORD[A-Z0-9]{6})", raw_msg.upper())
        dev_m = re.search(r"(GM[AI]?-[A-Z0-9]{4}-[A-Z0-9]{4}(?:-[A-Z0-9]{4})?)", raw_msg.upper())
        if ord_m or dev_m:
            q_val = ord_m.group(1) if ord_m else dev_m.group(1)
            expire_stale_pending_orders(db)
            rows = db.fetchall(
                """
                SELECT o.*, p.name AS plan_name
                FROM orders o LEFT JOIN plans p ON p.id = o.plan_id
                WHERE UPPER(o.order_code) = ? OR UPPER(o.device_id) = ?
                ORDER BY o.id DESC LIMIT 3
                """,
                (q_val, q_val),
            )
            if rows:
                lines = [f"Kết quả tra cứu nhanh cho mã {q_val}:"]
                actions = []
                for r in rows:
                    st_lbl = {"approved": "Đã duyệt", "pending": "Chờ thanh toán", "expired": "Hết hạn 10p", "rejected": "Đã hủy", "cancelled": "Đã hủy"}.get(r["status"], r["status"])
                    kc = r.get("key_code") or "Chưa cấp"
                    lines.append(f"• {r['order_code']} ({r.get('plan_name') or r['plan_id']}): {st_lbl} — Key: {kc}")
                    if r.get("key_code") and len(actions) < 2:
                        actions.append({"label": f"Copy {r['key_code']}", "type": "copy", "value": r["key_code"]})
                actions.append({"label": "Mở mục Tra cứu", "type": "page", "value": "pricing"})
                return {"reply": "\n".join(lines), "source": "live-db", "actions": actions}
            return {
                "reply": f"Mình chưa tìm thấy đơn hàng hoặc Key nào khớp mã {q_val}. Bạn kiểm tra lại đúng ký tự (VD: ORDXXXXXX hoặc GMA-XXXX-XXXX-XXXX) hoặc vào mục Gói & Mua Key để tra cứu chi tiết nhé!",
                "source": "live-db",
                "actions": [{"label": "Mở mục Tra cứu", "type": "page", "value": "pricing"}],
            }

        # Build live pricing summary string
        plan_lines = []
        free_list = []
        for p in plans:
            price_fmt = f"{int(p['price_vnd']):,}".replace(",", ".") + "đ"
            tag = " (Miễn phí lần đầu 0đ)" if p.get("free_first_time") else ""
            if p.get("free_first_time"):
                free_list.append(p["name"])
            plan_lines.append(f"• {p['name']}: {price_fmt}{tag}")

        # 2. High-precision built-in intents (0đ, < 50ms)
        if any(k in low for k in ("giá", "gia ", "bao nhiêu", "bao nhieu", "gói", "goi ", "mua key", "miễn phí", "mien phi", "free", "dùng thử", "dung thu")):
            free_note = f"\nHiện đang ưu đãi 0đ lần đầu cho: {', '.join(free_list)}." if free_list else "\nHiện tất cả các gói áp dụng thanh toán VietQR tự động 3 giây."
            return {
                "reply": "Bảng giá Game Mode Pro hiện tại (cấp Key tự động 24/7 trong 3 giây):\n" + "\n".join(plan_lines) + free_note,
                "source": "assistant",
                "actions": [
                    {"label": "Xem Bảng giá & Mua Key", "type": "page", "value": "pricing"},
                    {"label": "Hướng dẫn thanh toán", "type": "prompt", "value": "Thanh toán VietQR như thế nào?"},
                ],
            }

        if any(k in low for k in ("iphone", "ipad", "ios", "trollstore", "jailbreak", "chưa jb", "chua jb")):
            return {
                "reply": (
                    f"Với iPhone / iPad, hiện Game Mode Pro hỗ trợ phiên bản iOS v{ios_ver} (.tipa) dành cho máy đã cài TrollStore hoặc Jailbreak (iOS 14+):\n"
                    f"• Tối ưu sâu tiến trình nền hệ thống, giữ nóng bộ nhớ đồ họa giúp vào trận mượt ngay.\n"
                    f"• Cảnh báo quá nhiệt theo thời gian thực ngay trong trận, DNS Gaming & khôi phục 1 chạm."
                ),
                "source": "assistant",
                "actions": [
                    {"label": "Tải GameMode-iOS (.tipa)", "type": "page", "value": "download"},
                    {"label": "Xem Bảng giá", "type": "page", "value": "pricing"},
                ],
            }

        if any(k in low for k in ("32bit", "32-bit", "không tương thích", "khong tuong thich", "a11", "ram yếu", "ram thap", "máy yếu", "may yeu", "tải bản nào", "tai ban nao", "android")):
            hint_extra = ""
            if any(k in low for k in ("xiaomi", "redmi", "poco")):
                hint_extra = "\n💡 Riêng Xiaomi/Redmi/POCO nhớ bật thêm 'Gỡ lỗi USB (Cài đặt bảo mật)' trong Tùy chọn nhà phát triển."
            elif any(k in low for k in ("oppo", "realme", "oneplus")):
                hint_extra = "\n💡 Riêng OPPO/Realme/OnePlus nhớ bật 'Tắt giám sát quyền' trong Tùy chọn nhà phát triển."
            return {
                "reply": (
                    f"Trên Android 11+ hiện đã có bản v{and_ver} với giao diện Sáng/Tối mới, chọn Game mục tiêu & App giữ chạy ngầm tùy biến, và tự nhận diện 4 cấp cấu hình máy:\n"
                    f"• Đa số máy hiện nay (Samsung, Xiaomi, OPPO, Vivo 4–16GB RAM): tải bản 64-bit.\n"
                    f"• Máy cấu hình thấp / RAM ≤ 3GB hoặc báo 'Ứng dụng không tương thích' (như Galaxy A11): tải bản 32-bit.{hint_extra}"
                ),
                "source": "assistant",
                "actions": [
                    {"label": f"Tải App Android v{and_ver}", "type": "page", "value": "download"},
                    {"label": "Xem Hướng dẫn 3 bước", "type": "guide", "value": "open"},
                ],
            }

        if any(k in low for k in ("6 số", "6 so", "ghép nối", "ghep noi", "gỡ lỗi", "go loi", "thông báo", "thong bao", "không thấy nút", "khong thay nut", "shizuku", "4g", "5g")):
            return {
                "reply": (
                    "Mẹo ghép nối 6 số thành công 100%:\n"
                    "1. Giữ nguyên màn hình đang hiện mã 6 số (KHÔNG bấm thoát hay chia màn hình sang app khác trước).\n"
                    "2. Vuốt thanh thông báo xuống → bấm '⌨ NHẬP MÃ 6 SỐ' (nếu đang chia sẻ màn hình Samsung sẽ ẩn nút trả lời nhanh — hãy tắt share màn hình hoặc gõ trực tiếp trong app).\n"
                    "3. Xiaomi/Redmi: đổi Kiểu thông báo sang 'Android'. Nếu hay chơi bằng 4G/5G không bật Wi-Fi, bạn có thể cài thêm Shizuku!"
                ),
                "source": "assistant",
                "actions": [
                    {"label": "Mở Hướng dẫn theo hãng máy", "type": "guide", "value": "open"},
                    {"label": "Mở trang Tải App", "type": "page", "value": "download"},
                ],
            }

        if any(k in low for k in ("ban", "khóa nick", "khoa nick", "an toàn", "an toan", "hack", "mod", "khôi phục", "khoi phuc")):
            return {
                "reply": (
                    "Game Mode Pro an toàn 100% (Anti-Ban):\n"
                    "• KHÔNG sửa file game, KHÔNG chèn mã (inject) vào tiến trình game — chỉ tối ưu tài nguyên hệ điều hành (RAM, app nền, chế độ hiệu năng, mạng, nhiệt độ).\n"
                    "• Chơi xong bấm 'Khôi phục bình thường' là app tự trả toàn bộ cài đặt về gốc và kiểm chứng lại 100%."
                ),
                "source": "assistant",
                "actions": [
                    {"label": "Tải App ngay", "type": "page", "value": "download"},
                    {"label": "Xem Bảng giá", "type": "page", "value": "pricing"},
                ],
            }

        if any(k in low for k in ("vietqr", "chuyển khoản", "chuyen khoan", "thanh toán", "thanh toan", "chưa nhận", "chua nhan", "tra cứu", "tra cuu", "lấy lại key", "lay lai key")):
            sup_line = f"\nCần hỗ trợ trực tiếp: {support_contact}" if support_contact else ""
            return {
                "reply": (
                    "Thanh toán VietQR tự động 24/7:\n"
                    "• Nhập đúng Nội dung CK (mã ORD...) và đúng số tiền → hệ thống tự duyệt & hiện Key sau ~3 giây.\n"
                    "• Bạn có thể dán trực tiếp mã ORD... hoặc mã thiết bị GMA-... ngay vào ô chat này để mình kiểm tra ngay!{sup_line}"
                ).replace("{sup_line}", sup_line),
                "source": "assistant",
                "actions": [{"label": "Mở mục Tra cứu / Mua Key", "type": "page", "value": "pricing"}],
            }

        if any(k in low for k in ("admin", "liên hệ", "lien he", "hỗ trợ", "ho tro", "zalo", "nhân viên", "nhan vien")):
            contact_txt = support_contact if support_contact else "bạn có thể gửi báo lỗi ngay trong app Game Mode Pro (nút Báo lỗi nhanh) hoặc tra cứu đơn hàng tại mục Gói & Mua Key."
            return {
                "reply": f"Thông tin liên hệ hỗ trợ kỹ thuật Game Mode Pro:\n• {contact_txt}\n• Mẹo nhanh: Nếu cần kiểm tra đơn hàng, bạn cứ gõ thẳng mã đơn (VD: ORD123456) vào khung chat này nhé!",
                "source": "assistant",
                "actions": [{"label": "Tra cứu đơn hàng", "type": "page", "value": "pricing"}],
            }

        # 3. Optional Layer 2: Gemini AI if Admin configured API key
        if gemini_key:
            ctx_facts = (
                f"Phiên bản Android mới nhất: v{and_ver} (64-bit & 32-bit, Android 11+).\n"
                f"Phiên bản iOS TrollStore/Jailbreak: v{ios_ver} (.tipa, iOS 14+).\n"
                f"Bảng giá hiện tại:\n" + "\n".join(plan_lines) + "\n"
                f"An toàn 100% Anti-Ban (không sửa file game). Thanh toán VietQR tự động 3 giây. Liên hệ hỗ trợ: {support_contact or 'qua mục Báo lỗi trong app'}."
            )
            ai_reply = _try_gemini_reply(gemini_key, raw_msg, ctx_facts, req.history)
            if ai_reply:
                return {
                    "reply": ai_reply,
                    "source": "ai",
                    "actions": [
                        {"label": "Tải App", "type": "page", "value": "download"},
                        {"label": "Bảng giá & Mua Key", "type": "page", "value": "pricing"},
                    ],
                }

        # 4. Smart fallback menu
        return {
            "reply": (
                "Mình là Trợ lý Game Mode Pro 24/7! Mình có thể giúp bạn ngay:\n"
                "• Tư vấn chọn đúng bản cho điện thoại của bạn (Android 64/32-bit hoặc iOS TrollStore/JB)\n"
                "• Xem bảng giá & gói đang Miễn phí lần đầu\n"
                "• Sửa lỗi ghép nối 6 số, Shizuku, chống nóng/lag\n"
                "• Tra cứu đơn hàng & Key (chỉ cần gõ mã ORD... hoặc GMA-... vào đây)"
            ),
            "source": "assistant",
            "actions": [
                {"label": "Tải bản nào cho máy mình?", "type": "prompt", "value": "Máy mình nên tải bản nào?"},
                {"label": "Xem bảng giá & Free", "type": "prompt", "value": "Bảng giá các gói và gói miễn phí"},
                {"label": "Lỗi ghép nối 6 số", "type": "prompt", "value": "Hướng dẫn ghép nối 6 số không lỗi"},
            ],
        }
    finally:
        db.close()


# ---------------- Web UI Routes ----------------

@app.get("/")
def serve_store():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin")
def serve_admin():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8765"))
    uvicorn.run(app, host="0.0.0.0", port=port)
