import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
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
    ]
    for st in statements:
        db.execute(st)
    db.commit()

    # Safe migration for existing orders & users tables
    try:
        if db.is_pg:
            db.execute("ALTER TABLE orders ADD COLUMN IF NOT EXISTS user_id INTEGER DEFAULT NULL")
            db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'")
        else:
            cols = [r["name"] for r in db.fetchall("PRAGMA table_info(orders)")]
            if "user_id" not in cols:
                db.execute("ALTER TABLE orders ADD COLUMN user_id INTEGER DEFAULT NULL")
            ucols = [r["name"] for r in db.fetchall("PRAGMA table_info(users)")]
            if "role" not in ucols:
                db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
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
        "android_version": "6.0 (Adaptive Pro)",
        "android_version_code": "30",
        "android_changelog": "v6.0 ADAPTIVE PRO: Tự nhận diện 4 cấp cấu hình máy & tối ưu nhanh hơn 3–5×, hỗ trợ Game Mode Android 14–15, đóng băng ứng dụng nền, tùy chọn khóa tần số quét (90/120Hz), biên dịch tăng tốc sau update, thêm DNS AdGuard & khôi phục xác thực 100% an toàn!",
        "android_force_update": "0",
        "ios_version": "5.6 (TrollStore / JB)",
        "ios_version_code": "24",
        "ios_changelog": "v5.6 PRO (iOS): Cảnh báo quá nhiệt theo thời gian thực hiển thị ngay trong trận đấu, căn chỉnh lại khung Thông báo nền tảng gọn đẹp, bổ sung Gói 1 Tuần (7 ngày) & ổn định FPS xuyên suốt trận!",
        "ios_force_update": "0",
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
    if cur_code < 30:
        for k in ("android_version", "android_version_code", "android_changelog"):
            db.execute("UPDATE settings SET v=? WHERE k=?", (default_settings[k], k))

    cur_ios = db.execute("SELECT v FROM settings WHERE k='ios_version_code'").fetchone()
    try:
        cur_ios_code = int(cur_ios["v"]) if cur_ios else 0
    except Exception:
        cur_ios_code = 0
    if cur_ios_code < 24:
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


def require_admin(
    x_admin_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
):
    if x_admin_token and x_admin_token in ADMIN_TOKENS:
        return
    if authorization and authorization.startswith("Bearer "):
        db = get_db()
        try:
            u = get_optional_user(db, authorization)
            if u and u.get("role") == "admin":
                return
        finally:
            db.close()
    raise HTTPException(status_code=403, detail="Bạn không có quyền Quản trị (Admin) hoặc phiên đã hết hạn")


def get_optional_user(db: DBConn, authorization: Optional[str]) -> Optional[Dict[str, Any]]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    tok = authorization[7:].strip()
    if not tok:
        return None
    return db.fetchone(
        """
        SELECT u.id, u.username, u.display_name, u.contact, u.default_device_id, u.role, u.created_at
        FROM user_sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = ?
        """,
        (tok,),
    )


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
        token = secrets.token_hex(24)
        db.execute("INSERT INTO user_sessions (token, user_id, created_at) VALUES (?, ?, ?)", (token, row["id"], iso_now()))
        db.commit()
        user = {k: row[k] for k in ("id", "username", "display_name", "contact", "default_device_id", "role", "created_at")}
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
        "android_version": st.get("android_version", "3.0"),
        "android_version_code": st.get("android_version_code", "14"),
        "android_changelog": st.get("android_changelog", ""),
        "android_apk_ready": apk_path.exists(),
        "android_apk_size_kb": round(apk_path.stat().st_size / 1024, 1) if apk_path.exists() else 0,
        "android_32bit_apk_ready": apk_32_path.exists(),
        "android_32bit_apk_size_kb": round(apk_32_path.stat().st_size / 1024, 1) if apk_32_path.exists() else 0,
        "ios_version": st.get("ios_version", "5.0 (TrollStore / JB)"),
        "ios_version_code": st.get("ios_version_code", "20"),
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
            vcode = int(st.get("ios_version_code", "20"))
        except ValueError:
            vcode = 20
        print(f"[APP_UPDATE] platform=ios -> vcode={vcode}", flush=True)
        return {
            "platform": "ios",
            "abi": "arm64",
            "version_code": vcode,
            "version_name": st.get("ios_version", "5.0 (TrollStore / JB)"),
            "changelog": st.get("ios_changelog", "Cải thiện hiệu năng & sửa lỗi."),
            "force_update": st.get("ios_force_update", "0") == "1",
            "download_url": "/download/ios",
        }
    try:
        vcode = int(st.get("android_version_code", "5"))
    except ValueError:
        vcode = 5
    dl_url = "/download/android-32bit" if abi == "32bit" else "/download/android"
    print(f"[APP_UPDATE] platform={platform} abi={abi} -> vcode={vcode}", flush=True)
    return {
        "platform": platform,
        "abi": abi,
        "version_code": vcode,
        "version_name": st.get("android_version", "3.1"),
        "changelog": st.get("android_changelog", "Cải thiện hiệu năng & sửa lỗi."),
        "force_update": st.get("android_force_update", "0") == "1",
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


@app.post("/api/orders")
def create_order(req: CreateOrderReq, authorization: Optional[str] = Header(default=None)):
    device_id = req.device_id.strip()
    if not device_id or len(device_id) < 6:
        raise HTTPException(status_code=400, detail="Vui lòng nhập đúng Mã thiết bị (copy từ app Game Mode)")

    db = get_db()
    try:
        user = get_optional_user(db, authorization)
        uid = user["id"] if user else None
        plan = db.fetchone("SELECT * FROM plans WHERE id=?", (req.plan_id,))
        if not plan:
            raise HTTPException(status_code=404, detail="Gói không tồn tại")

        if req.is_free_trial:
            return _issue_free_trial(db, device_id, plan, req.customer_name or "Khách dùng thử", req.customer_contact or "", uid)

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
        st = get_settings(db)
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
            "expires_in_seconds": ORDER_TIMEOUT_SECONDS,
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
    db.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy mã đơn hàng này")
    if row["status"] == "pending" and row.get("created_at"):
        try:
            created_dt = datetime.fromisoformat(row["created_at"])
            rem = int(ORDER_TIMEOUT_SECONDS - (now_utc() - created_dt).total_seconds())
            row["expires_in_seconds"] = max(0, rem)
        except Exception:
            row["expires_in_seconds"] = ORDER_TIMEOUT_SECONDS
    else:
        row["expires_in_seconds"] = 0
    return row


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


@app.get("/api/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats():
    db = get_db()
    expire_stale_pending_orders(db)
    rev = db.fetchval("SELECT COALESCE(SUM(amount_vnd), 0) FROM orders WHERE status='approved'")
    pending = db.fetchval("SELECT COUNT(*) FROM orders WHERE status='pending'")
    active_keys = db.fetchval("SELECT COUNT(*) FROM license_keys WHERE status='active'")
    total_keys = db.fetchval("SELECT COUNT(*) FROM license_keys")
    trials = db.fetchval("SELECT COUNT(*) FROM trial_claims")
    users = db.fetchval("SELECT COUNT(*) FROM users")
    auto_used = count_monthly_auto_approvals(db)
    db.close()
    return {
        "revenue_vnd": rev,
        "pending_orders": pending,
        "active_keys": active_keys,
        "total_keys": total_keys,
        "total_trials": trials,
        "total_users": users,
        "sepay_auto_used": auto_used,
        "sepay_auto_limit": SEPAY_FREE_MONTHLY_LIMIT,
        "db_engine": "postgresql" if USE_PG else "sqlite",
    }


@app.get("/api/admin/orders", dependencies=[Depends(require_admin)])
def admin_list_orders():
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


@app.post("/api/admin/orders/{order_id}/approve", dependencies=[Depends(require_admin)])
def admin_approve_order(order_id: int):
    db = get_db()
    try:
        order = db.fetchone("SELECT * FROM orders WHERE id=?", (order_id,))
        if not order:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
        key_code = approve_order_internal(db, order, "Admin")
        return {"ok": True, "key_code": key_code}
    finally:
        db.close()


@app.post("/api/admin/orders/{order_id}/simulate-webhook", dependencies=[Depends(require_admin)])
def admin_simulate_webhook(order_id: int):
    db = get_db()
    try:
        order = db.fetchone("SELECT * FROM orders WHERE id=?", (order_id,))
        if not order:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
        res = _process_incoming_transfer(db, "SePay-Test", order["amount_vnd"], f"CHUYEN KHOAN {order['order_code']}")
        return {"ok": True, **res}
    finally:
        db.close()


@app.post("/api/admin/orders/{order_id}/reject", dependencies=[Depends(require_admin)])
def admin_reject_order(order_id: int):
    db = get_db()
    db.execute("UPDATE orders SET status='rejected', updated_at=? WHERE id=?", (iso_now(), order_id))
    db.commit()
    db.close()
    return {"ok": True}


@app.get("/api/admin/keys", dependencies=[Depends(require_admin)])
def admin_list_keys():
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


@app.post("/api/admin/keys/generate", dependencies=[Depends(require_admin)])
def admin_generate_keys(req: GenerateKeyReq):
    qty = max(1, min(50, req.quantity))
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
                (kc, plan["id"], plan["duration_hours"], now, req.note or "Tạo thủ công bởi Admin"),
            )
            created.append(kc)
        db.commit()
        return {"ok": True, "keys": created}
    finally:
        db.close()


@app.post("/api/admin/keys/{key_id}/revoke", dependencies=[Depends(require_admin)])
def admin_revoke_key(key_id: int):
    db = get_db()
    db.execute("UPDATE license_keys SET status='revoked' WHERE id=?", (key_id,))
    db.commit()
    db.close()
    return {"ok": True}


@app.post("/api/admin/keys/{key_id}/reset-device", dependencies=[Depends(require_admin)])
def admin_reset_device(key_id: int):
    db = get_db()
    db.execute("UPDATE license_keys SET device_id=NULL WHERE id=?", (key_id,))
    db.commit()
    db.close()
    return {"ok": True}


@app.put("/api/admin/plans/{plan_id}", dependencies=[Depends(require_admin)])
def admin_update_plan(plan_id: str, req: UpdatePlanReq):
    db = get_db()
    db.execute(
        "UPDATE plans SET price_vnd=?, free_first_time=? WHERE id=?",
        (max(0, req.price_vnd), 1 if req.free_first_time else 0, plan_id),
    )
    db.commit()
    db.close()
    return {"ok": True}


@app.get("/api/admin/settings", dependencies=[Depends(require_admin)])
def admin_get_settings():
    db = get_db()
    st = get_settings(db)
    logs = db.fetchall("SELECT * FROM webhook_logs ORDER BY id DESC LIMIT 30")
    db.close()
    return {"settings": st, "webhook_logs": logs}


@app.put("/api/admin/settings", dependencies=[Depends(require_admin)])
def admin_save_settings(req: UpdateSettingsReq):
    db = get_db()
    for k, v in {
        "bank_id": req.bank_id.strip().upper(),
        "bank_account": req.bank_account.strip(),
        "bank_owner": req.bank_owner.strip().upper(),
        "webhook_secret": req.webhook_secret.strip(),
    }.items():
        upsert_setting(db, k, v)
    db.commit()
    db.close()
    return {"ok": True}


@app.put("/api/admin/app-update", dependencies=[Depends(require_admin)])
def admin_save_app_update(req: UpdateAppReleaseReq):
    db = get_db()
    prefix = "ios_" if req.platform == "ios" else "android_"
    for k, v in {
        prefix + "version_code": str(max(1, req.version_code)),
        prefix + "version": req.version_name.strip() or ("5.0" if req.platform == "ios" else "3.1"),
        prefix + "changelog": req.changelog.strip() or "Cập nhật mới",
        prefix + "force_update": "1" if req.force_update else "0",
    }.items():
        upsert_setting(db, k, v)
    db.commit()
    db.close()
    return {"ok": True}


@app.get("/api/admin/users", dependencies=[Depends(require_admin)])
def admin_list_users():
    db = get_db()
    rows = db.fetchall("SELECT id, username, display_name, contact, default_device_id, role, created_at FROM users ORDER BY id DESC LIMIT 200")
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


@app.get("/api/admin/incidents", dependencies=[Depends(require_admin)])
def admin_list_incidents(
    event_type: Optional[str] = None,
    oem: Optional[str] = None,
    limit: int = 120,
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


@app.delete("/api/admin/incidents/{incident_id}", dependencies=[Depends(require_admin)])
def admin_delete_incident(incident_id: int):
    db = get_db()
    db.execute("DELETE FROM incident_reports WHERE id = ?", (incident_id,))
    db.commit()
    db.close()
    return {"ok": True}


@app.delete("/api/admin/incidents", dependencies=[Depends(require_admin)])
def admin_clear_incidents():
    db = get_db()
    db.execute("DELETE FROM incident_reports")
    db.commit()
    db.close()
    return {"ok": True}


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
