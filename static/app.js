/* Game Mode Pro Storefront, RBAC Admin Workspace & 24/7 Hybrid Chatbot (v6.0) */
let userToken = localStorage.getItem("gm_user_token") || "";
let currentUser = null;
let pollTimer = null;
let countdownTimer = null;
let activeKeyCode = "";
let activeOrderCode = "";
let activeOrderBankAcc = "";
let activeQrUrl = "";

// Admin state cache for instant client-side search & filtering
let adminCache = {
  stats: null,
  orders: [],
  keys: [],
  plans: [],
  settings: {},
  webhookLogs: [],
  users: [],
  auditLogs: [],
  incidents: { total: 0, by_event: [], top_models: [], items: [] }
};
let activeAdminPanel = "overview";
let activeOrderFilter = "all";
let activeKeyFilter = "all";
let activeOtaPlatform = "android";

// Chatbot state
let chatOpen = false;
let chatHistory = [];
let chatBootstrapped = false;

const urlParams = new URLSearchParams(location.search);
if (urlParams.get("device")) {
  const devEl = document.getElementById("deviceId");
  const regEl = document.getElementById("regDevice");
  if (devEl) devEl.value = urlParams.get("device");
  if (regEl) regEl.value = urlParams.get("device");
}

function escHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}
function fmtVND(n) { return Number(n || 0).toLocaleString("vi-VN") + " đ"; }
function fmtTime(s) { return s ? new Date(s).toLocaleString("vi-VN") : "—"; }

function showToast(msg, isErr = false) {
  const t = document.getElementById("toast");
  if (!t) return;
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  t.style.display = "block";
  clearTimeout(t._tm);
  t._tm = setTimeout(() => { t.style.display = "none"; }, 3200);
}

function copyText(text, msg) {
  if (!text) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).catch(() => {});
  }
  showToast(msg || "Đã sao chép!");
}

function toggleFaq(btn) {
  const item = btn.closest(".faq-item");
  if (item) item.classList.toggle("open");
}

function openGuideModal() { document.getElementById("guideModal").classList.add("open"); }
function closeGuideModal() { document.getElementById("guideModal").classList.remove("open"); }

const BRAND_GUIDES = {
  samsung: "Vào <b>Cài đặt</b> → <b>Thông tin điện thoại</b> → <b>Thông tin phần mềm</b> → chạm nhanh <b>7 lần</b> vào <b>Số hiệu bản tạo</b>.",
  xiaomi: "Vào <b>Cài đặt</b> → <b>Giới thiệu điện thoại</b> → chạm <b>7 lần</b> vào <b>Phiên bản MIUI / HyperOS</b>. Sau đó bật thêm <i>Gỡ lỗi USB (Cài đặt bảo mật)</i> trong Tùy chọn nhà phát triển.",
  oppo: "Vào <b>Cài đặt</b> → <b>Giới thiệu về thiết bị</b> → <b>Phiên bản</b> → chạm <b>7 lần</b> vào <b>Số bản dựng</b>. Sau đó bật thêm <i>Tắt giám sát quyền</i> trong Tùy chọn nhà phát triển.",
  vivo: "Vào <b>Cài đặt</b> → <b>Giới thiệu về điện thoại</b> → <b>Thông tin phần mềm</b> → chạm <b>7 lần</b> vào <b>Số bản dựng</b>."
};
function pickBrand(b, btn) {
  document.querySelectorAll(".brand-tab").forEach(x => x.classList.remove("active"));
  btn.classList.add("active");
  document.getElementById("brandGuideText").innerHTML = BRAND_GUIDES[b] || BRAND_GUIDES.samsung;
}

/* ---------------- RBAC Helpers ---------------- */
function isAdmin() { return !!(currentUser && currentUser.role === "admin"); }
function isStaff() { return !!(currentUser && (currentUser.role === "admin" || currentUser.role === "support")); }

function statusPill(st) {
  const map = {
    approved: ["pill-green", "Đã duyệt"],
    active: ["pill-green", "Đang chạy"],
    pending: ["pill-amber", "Chờ duyệt"],
    unused: ["pill-blue", "Chưa kích hoạt"],
    expired: ["pill-red", "Hết hạn"],
    rejected: ["pill-red", "Đã hủy"],
    cancelled: ["pill-red", "Đã hủy"],
    revoked: ["pill-red", "Đã khóa"]
  };
  const pair = map[st] || ["pill-blue", st || "—"];
  return `<span class="pill ${pair[0]}">${escHtml(pair[1])}</span>`;
}

function rolePill(role) {
  if (role === "admin") return '<span class="pill pill-purple">ADMIN</span>';
  if (role === "support") return '<span class="pill pill-sky">SUPPORT</span>';
  return '<span class="pill pill-green">USER</span>';
}

/* ---------------- Page Navigation ---------------- */
function goPage(page) {
  if (page === "admin" && !isStaff()) {
    page = "account";
    showToast("Bạn cần đăng nhập tài khoản Quản trị hoặc Hỗ trợ!", true);
  }
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  const target = document.getElementById("page-" + page);
  if (target) target.classList.add("active");
  document.querySelectorAll("[data-page]").forEach(b => {
    b.classList.toggle("active", b.getAttribute("data-page") === page);
  });
  document.body.classList.toggle("is-admin-view", page === "admin");
  if (page === "admin" && chatOpen) toggleChat(false);
  window.scrollTo(0, 0);

  if (page === "account" && userToken) loadAccountData();
  if (page === "admin" && isStaff()) {
    applyAdminRbacUI();
    loadAdminData();
    if (!window._admTimer) {
      window._admTimer = setInterval(() => {
        if (isStaff() && document.getElementById("page-admin").classList.contains("active")) {
          loadAdminData();
        }
      }, 15000);
    }
  }
}

function switchAuthMode(mode) {
  document.getElementById("formLogin").style.display = mode === "login" ? "block" : "none";
  document.getElementById("formRegister").style.display = mode === "register" ? "block" : "none";
  document.getElementById("tabLoginBtn").classList.toggle("active", mode === "login");
  document.getElementById("tabRegBtn").classList.toggle("active", mode === "register");
}

function renderNavbarAuth() {
  const el = document.getElementById("navAuthArea");
  const hint = document.getElementById("pricingLoginHint");
  const admNav = document.getElementById("navAdminBtn");
  const mobAdm = document.getElementById("mobAdminBtn");
  const mobWrap = document.getElementById("mobileNav");
  const profStaffBtn = document.getElementById("profGoStaffBtn");

  const showStaff = isStaff();
  if (admNav) admNav.style.display = showStaff ? "inline-block" : "none";
  if (mobAdm) mobAdm.style.display = showStaff ? "flex" : "none";
  if (mobWrap) mobWrap.style.gridTemplateColumns = showStaff ? "repeat(5, 1fr)" : "repeat(4, 1fr)";
  if (profStaffBtn) profStaffBtn.style.display = showStaff ? "inline-flex" : "none";

  if (currentUser) {
    const display = currentUser.display_name || currentUser.username || "User";
    const ch = display[0].toUpperCase();
    const rTag = showStaff ? rolePill(currentUser.role) : "";
    el.innerHTML = `
      <div class="user-pill" onclick="goPage('${showStaff ? "admin" : "account"}')">
        <div class="user-avatar">${escHtml(ch)}</div>
        <span class="uname">${escHtml(display)}</span>
        <span class="hide-mob">${rTag}</span>
      </div>
      <button class="btn btn-danger btn-xs hide-mob" onclick="doLogout()">Thoát</button>
    `;
    if (hint) {
      hint.innerHTML = `Đã đăng nhập với <b>${escHtml(currentUser.username)}</b> — mọi đơn hàng &amp; Key sẽ tự động lưu trong mục <b>Tài khoản</b>.`;
    }
    if (!document.getElementById("custName").value) document.getElementById("custName").value = display;
    if (!document.getElementById("custContact").value && currentUser.contact) document.getElementById("custContact").value = currentUser.contact;
    if (!document.getElementById("deviceId").value && currentUser.default_device_id) document.getElementById("deviceId").value = currentUser.default_device_id;
  } else {
    el.innerHTML = `
      <button class="btn btn-ghost btn-sm" onclick="goPage('account');switchAuthMode('login')">Đăng nhập</button>
      <button class="btn btn-primary btn-sm hide-mob" onclick="goPage('account');switchAuthMode('register')">Đăng ký</button>
    `;
    if (hint) {
      hint.innerHTML = `Mẹo: <a href="#" style="color:var(--accent-bright);text-decoration:underline;" onclick="goPage('account');return false;">Đăng nhập tài khoản</a> để tự động lưu lại lịch sử tất cả Key đã mua.`;
    }
  }
}

/* ---------------- Smart Device Detector ---------------- */
function detectVisitorDevice() {
  const ua = navigator.userAgent || "";
  const isIPad = /iPad/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const isIPhone = /iPhone|iPod/i.test(ua);
  const isAndroid = /Android/i.test(ua);

  const bar = document.getElementById("smartDeviceBar");
  const title = document.getElementById("smartDeviceTitle");
  const sub = document.getElementById("smartDeviceSub");
  const cta = document.getElementById("smartDeviceCta");
  const stack = document.getElementById("dlCardsStack");
  const hpHint = document.getElementById("hpDeviceHint");

  if (isIPhone || isIPad) {
    const devLbl = isIPad ? "iPad (iPadOS)" : "iPhone (iOS)";
    if (hpHint) hpHint.textContent = "Đang truy cập bằng " + devLbl;
    if (bar && title && sub && cta) {
      bar.style.display = "flex";
      title.textContent = "Nhận diện thiết bị: " + devLbl;
      sub.textContent = "Đã đưa các bản iOS (TrollStore/JB & iOS Zin No-JB) lên đầu trang để bạn tải nhanh.";
      cta.textContent = "Tải bản iOS Lite No-JB";
      cta.href = "/download/ios-stock";
    }
    if (stack) {
      const jb = document.getElementById("dlIosJbCard");
      const st = document.getElementById("dlIosStockCard");
      if (st) stack.prepend(st);
      if (jb) stack.prepend(jb);
    }
    return devLbl;
  }
  if (isAndroid) {
    if (hpHint) hpHint.textContent = "Đang truy cập bằng Android";
    if (bar && title && sub && cta) {
      bar.style.display = "flex";
      title.textContent = "Nhận diện thiết bị: Điện thoại Android";
      sub.textContent = "Gợi ý tải Game Mode Pro v6.0 Adaptive (bản 64-bit cho đa số máy, 32-bit cho máy RAM thấp).";
      cta.textContent = "Tải ngay Android 64-bit";
      cta.href = "/download/android";
    }
    return "Android";
  }
  if (hpHint) hpHint.textContent = "Tự thích ứng 4 cấp cấu hình Android & iOS";
  return "PC";
}

/* ---------------- Auth Flows ---------------- */
async function doLogin() {
  const username = document.getElementById("loginUser").value.trim();
  const password = document.getElementById("loginPass").value;
  if (!username || !password) return showToast("Nhập đầy đủ tên đăng nhập và mật khẩu!", true);
  const res = await fetch("/api/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password })
  });
  const d = await res.json();
  if (!res.ok) return showToast(d.detail || "Đăng nhập thất bại", true);
  userToken = d.token;
  currentUser = d.user;
  localStorage.setItem("gm_user_token", userToken);
  renderNavbarAuth();
  if (isStaff()) {
    showToast("Đăng nhập thành công (" + currentUser.role.toUpperCase() + ")!");
    goPage("admin");
  } else {
    await loadAccountData();
    showToast("Đăng nhập thành công!");
  }
}

async function doRegister() {
  const username = document.getElementById("regUser").value.trim();
  const password = document.getElementById("regPass").value;
  const display_name = document.getElementById("regName").value.trim();
  const default_device_id = document.getElementById("regDevice").value.trim();
  if (!username || !password) return showToast("Nhập tên đăng nhập và mật khẩu!", true);
  const res = await fetch("/api/auth/register", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password, display_name, default_device_id })
  });
  const d = await res.json();
  if (!res.ok) return showToast(d.detail || "Đăng ký thất bại", true);
  userToken = d.token;
  currentUser = d.user;
  localStorage.setItem("gm_user_token", userToken);
  renderNavbarAuth();
  await loadAccountData();
  showToast("Tạo tài khoản thành công!");
}

async function doLogout() {
  if (userToken) {
    fetch("/api/auth/logout", { method: "POST", headers: { "Authorization": "Bearer " + userToken } }).catch(() => {});
  }
  userToken = "";
  currentUser = null;
  localStorage.removeItem("gm_user_token");
  renderNavbarAuth();
  document.getElementById("authSection").style.display = "block";
  document.getElementById("profileSection").style.display = "none";
  if (document.getElementById("page-admin").classList.contains("active")) goPage("home");
  showToast("Đã đăng xuất!");
}

/* ---------------- Account Page ---------------- */
function renderKeyExpiry(k) {
  if (!k.expires_at) return k.status === "unused" ? "Chưa kích hoạt (tính giờ từ lúc dán vào app)" : "—";
  const expMs = new Date(k.expires_at).getTime();
  const nowMs = Date.now();
  const remMs = expMs - nowMs;
  if (remMs <= 0) return '<span style="color:#fca5a5;">Đã hết hạn</span>';
  const totalMs = Math.max(1, (Number(k.duration_hours) || 24) * 3600 * 1000);
  const pct = Math.max(4, Math.min(100, Math.round((remMs / totalMs) * 100)));
  const hrs = Math.floor(remMs / 3600000);
  const days = Math.floor(hrs / 24);
  const remH = hrs % 24;
  const txt = days > 0 ? `Còn ${days} ngày ${remH} giờ` : `Còn ${Math.max(1, hrs)} giờ`;
  return `
    <div style="min-width:130px;">
      <div class="num" style="font-size:12px;font-weight:700;color:var(--accent-bright);">${txt}</div>
      <div class="key-progress-wrap"><div class="key-progress-fill" style="width:${pct}%;"></div></div>
    </div>
  `;
}

async function loadAccountData() {
  if (!userToken) {
    document.getElementById("authSection").style.display = "block";
    document.getElementById("profileSection").style.display = "none";
    return;
  }
  const res = await fetch("/api/auth/me", { headers: { "Authorization": "Bearer " + userToken } });
  if (!res.ok) { doLogout(); return; }
  const d = await res.json();
  currentUser = d.user;
  renderNavbarAuth();

  document.getElementById("authSection").style.display = "none";
  document.getElementById("profileSection").style.display = "block";
  document.getElementById("profWelcome").textContent = "Xin chào, " + (d.user.display_name || d.user.username);
  document.getElementById("profMeta").textContent = "@" + d.user.username + " • Tham gia: " + fmtTime(d.user.created_at);
  document.getElementById("profDisplay").value = d.user.display_name || "";
  document.getElementById("profContact").value = d.user.contact || "";
  document.getElementById("profDevice").value = d.user.default_device_id || "";

  document.getElementById("myKeysBody").innerHTML = (d.keys || []).map(k => `
    <tr>
      <td data-label="Key" class="mono" style="color:var(--accent-bright);font-weight:800;">${escHtml(k.key_code)}</td>
      <td data-label="Gói">${escHtml(k.plan_name || k.plan_id)}</td>
      <td data-label="Trạng thái">${statusPill(k.status)}</td>
      <td data-label="Thiết bị" class="mono" style="font-size:12px;">${escHtml(k.device_id || "Chưa gắn máy")}</td>
      <td data-label="Thời hạn">${renderKeyExpiry(k)}</td>
      <td data-label="Thao tác">
        <div class="row-actions">
          <button class="btn btn-ghost btn-xs" onclick="copyText('${escHtml(k.key_code)}','Đã copy Key!')">Copy Key</button>
          <button class="btn btn-sky btn-xs" onclick="goPage('pricing')">Gia hạn</button>
        </div>
      </td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Bạn chưa có Key nào — qua mục Gói &amp; Mua Key để nhận ưu đãi ngay!</td></tr>';

  document.getElementById("myOrdersBody").innerHTML = (d.orders || []).map(o => `
    <tr>
      <td data-label="Mã đơn" class="mono"><b>${escHtml(o.order_code)}</b></td>
      <td data-label="Gói">${escHtml(o.plan_name || o.plan_id)}</td>
      <td data-label="Số tiền" class="num">${fmtVND(o.amount_vnd)}</td>
      <td data-label="Trạng thái">${statusPill(o.status)}</td>
      <td data-label="Key" class="mono" style="color:var(--accent-bright);">${escHtml(o.key_code || "—")}</td>
      <td data-label="Thời gian" style="font-size:12px;">${fmtTime(o.created_at)}</td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Chưa có lịch sử đơn hàng.</td></tr>';
}

async function saveProfile() {
  const res = await fetch("/api/auth/profile", {
    method: "PUT",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer " + userToken },
    body: JSON.stringify({
      display_name: document.getElementById("profDisplay").value.trim(),
      contact: document.getElementById("profContact").value.trim(),
      default_device_id: document.getElementById("profDevice").value.trim()
    })
  });
  if (!res.ok) return showToast("Lỗi lưu thông tin!", true);
  const d = await res.json();
  currentUser = d.user;
  renderNavbarAuth();
  loadAccountData();
  showToast("Đã lưu thông tin tài khoản!");
}

/* ---------------- Clean RBAC Admin Workspace ---------------- */
const ADM_SECTION_META = {
  overview:  ["Tổng quan vận hành", "Tình trạng đơn hàng, kho Key và thiết bị theo thời gian thực"],
  orders:    ["Quản lý đơn hàng", "Tìm kiếm, lọc nhanh và duyệt đơn VietQR"],
  keys:      ["Kho Key bản quyền", "Tạo Key mới, reset thiết bị hoặc khóa Key vi phạm"],
  incidents: ["Sự cố & Phân tích thiết bị", "Báo cáo ẩn danh từ Android v6.0 giúp tối ưu bản tiếp theo"],
  plans:     ["Cấu hình Gói & Giá", "Điều chỉnh giá bán và bật/tắt ưu đãi Miễn phí lần đầu"],
  ota:       ["Phát hành cập nhật OTA", "Đẩy thông báo cập nhật mới cho App Android và iOS"],
  settings:  ["Thanh toán, Webhook & Chatbot", "Thiết lập VietQR, liên hệ hỗ trợ và API AI tùy chọn"],
  users:     ["Tài khoản & Phân quyền (RBAC)", "Quản lý vai trò User / Support / Admin và khóa tài khoản"],
  audit:     ["Nhật ký thao tác Quản trị", "Theo dõi lịch sử duyệt đơn, tạo Key và thay đổi cấu hình"]
};

function applyAdminRbacUI() {
  const full = isAdmin();
  document.querySelectorAll(".adm-admin-only").forEach(el => {
    el.style.display = full ? "" : "none";
  });
  const actorEl = document.getElementById("admActorName");
  const pillEl = document.getElementById("admActorRolePill");
  const hintEl = document.getElementById("admRoleHint");
  if (actorEl && currentUser) actorEl.textContent = currentUser.display_name || currentUser.username;
  if (pillEl && currentUser) {
    pillEl.className = "pill " + (full ? "pill-purple" : "pill-sky");
    pillEl.textContent = full ? "ADMIN" : "SUPPORT";
  }
  if (hintEl) {
    hintEl.textContent = full
      ? "Toàn quyền quản trị hệ thống"
      : "Quyền Hỗ trợ: duyệt đơn, reset Key & xem sự cố";
  }
  const genQty = document.getElementById("admGenQty");
  if (genQty) genQty.max = full ? "50" : "5";
}

function switchAdminPanel(panel) {
  const adminOnlyPanels = ["plans", "ota", "settings", "users", "audit"];
  if (adminOnlyPanels.includes(panel) && !isAdmin()) {
    return showToast("Mục này chỉ dành cho Quản trị tối cao (Admin)!", true);
  }
  activeAdminPanel = panel;
  document.querySelectorAll(".admin-panel").forEach(el => el.classList.remove("active"));
  const tgt = document.getElementById("adm-panel-" + panel);
  if (tgt) tgt.classList.add("active");
  document.querySelectorAll(".adm-nav-btn").forEach(b => {
    b.classList.toggle("active", b.getAttribute("data-admpanel") === panel);
  });
  const meta = ADM_SECTION_META[panel] || ["Quản trị", ""];
  document.getElementById("admSectionTitle").textContent = meta[0];
  document.getElementById("admSectionSub").textContent = meta[1];
  if (panel === "incidents") loadAdminIncidents();
  if (panel === "audit" && isAdmin()) loadAdminAuditLogs();
}

async function admApi(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", "Authorization": "Bearer " + userToken, ...(opts.headers || {}) }
  });
  if (res.status === 401 || res.status === 403) {
    const d = await res.json().catch(() => ({}));
    showToast(d.detail || "Không đủ quyền hoặc phiên đã hết hạn!", true);
  }
  return res;
}

async function loadAdminData() {
  if (!isStaff()) return;
  applyAdminRbacUI();

  const staffCalls = [
    admApi("/api/admin/stats"),
    admApi("/api/admin/orders"),
    admApi("/api/admin/keys"),
    admApi("/api/admin/incidents")
  ];
  const adminCalls = isAdmin()
    ? [fetch("/api/plans"), admApi("/api/admin/settings"), admApi("/api/admin/users"), admApi("/api/admin/audit-logs")]
    : [];

  const results = await Promise.all([...staffCalls, ...adminCalls]);
  if (results[0].ok) adminCache.stats = await results[0].json();
  if (results[1].ok) adminCache.orders = await results[1].json();
  if (results[2].ok) adminCache.keys = await results[2].json();
  if (results[3].ok) adminCache.incidents = await results[3].json();

  if (isAdmin() && results.length >= 8) {
    if (results[4].ok) adminCache.plans = await results[4].json();
    if (results[5].ok) {
      const sd = await results[5].json();
      adminCache.settings = sd.settings || {};
      adminCache.webhookLogs = sd.webhook_logs || [];
    }
    if (results[6].ok) adminCache.users = await results[6].json();
    if (results[7].ok) adminCache.auditLogs = await results[7].json();
  }

  renderAdminOverview();
  renderAdminOrders();
  renderAdminKeys();
  renderAdminIncidentsFromCache();
  if (isAdmin()) {
    renderAdminPlans();
    renderAdminOtaForm();
    renderAdminSettings();
    renderAdminUsers();
    renderAdminAudit();
  }
}

function renderAdminOverview() {
  const s = adminCache.stats || {};
  const dbBadge = document.getElementById("admDbBadge");
  if (dbBadge) dbBadge.textContent = (s.db_engine || "db").toUpperCase();

  const pBadge = document.getElementById("badgePendingOrders");
  if (pBadge) {
    pBadge.textContent = s.pending_orders || 0;
    pBadge.classList.toggle("zero", !(s.pending_orders > 0));
  }
  const iBadge = document.getElementById("badgeIncidents");
  if (iBadge) {
    iBadge.textContent = s.total_incidents || 0;
    iBadge.classList.toggle("zero", !(s.total_incidents > 0));
  }

  const revCard = isAdmin()
    ? `<div class="kpi-card"><div class="kpi-lbl">Doanh thu đã duyệt</div><div class="kpi-val num" style="color:var(--accent-bright);">${fmtVND(s.revenue_vnd)}</div><div class="kpi-sub">SePay tháng: ${s.sepay_auto_used || 0}/${s.sepay_auto_limit || 50}</div></div>`
    : `<div class="kpi-card"><div class="kpi-lbl">Tài khoản đăng ký</div><div class="kpi-val num" style="color:var(--sky);">${s.total_users || 0}</div><div class="kpi-sub">Chế độ nhân viên hỗ trợ</div></div>`;

  document.getElementById("adminStatsGrid").innerHTML = `
    ${revCard}
    <div class="kpi-card"><div class="kpi-lbl">Đơn chờ xử lý</div><div class="kpi-val num" style="color:#fbbf24;">${s.pending_orders || 0}</div><div class="kpi-sub">Tự hủy sau 10 phút nếu chưa CK</div></div>
    <div class="kpi-card"><div class="kpi-lbl">Key đang hoạt động</div><div class="kpi-val num">${s.active_keys || 0} <span style="font-size:14px;color:var(--muted);">/ ${s.total_keys || 0}</span></div><div class="kpi-sub">Dùng thử đã nhận: ${s.total_trials || 0}</div></div>
    <div class="kpi-card"><div class="kpi-lbl">Sự cố thiết bị</div><div class="kpi-val num" style="color:${(s.total_incidents || 0) > 0 ? "#fca5a5" : "var(--accent-bright)"};">${s.total_incidents || 0}</div><div class="kpi-sub">Báo cáo ẩn danh 30 ngày gần nhất</div></div>
  `;

  const pendingList = (adminCache.orders || []).filter(o => o.status === "pending").slice(0, 5);
  document.getElementById("admOverviewPending").innerHTML = pendingList.length
    ? pendingList.map(o => `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid var(--border);flex-wrap:wrap;">
          <div>
            <b class="mono">${escHtml(o.order_code)}</b> • ${fmtVND(o.amount_vnd)}
            <div style="font-size:12px;color:var(--muted);">${escHtml(o.customer_name)} • ${escHtml(o.plan_name || o.plan_id)}</div>
          </div>
          <div class="row-actions">
            <button class="btn btn-primary btn-xs" onclick="admApproveOrder(${o.id})">Duyệt</button>
            <button class="btn btn-danger btn-xs" onclick="admRejectOrder(${o.id})">Hủy</button>
          </div>
        </div>
      `).join("")
    : '<div style="color:var(--muted);font-size:13px;padding:10px 0;">Không có đơn nào đang chờ duyệt.</div>';

  const topDevs = (adminCache.incidents && adminCache.incidents.top_models) || [];
  document.getElementById("admOverviewTopDevices").innerHTML = topDevs.length
    ? topDevs.slice(0, 6).map(d => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:9px 0;border-bottom:1px solid var(--border);font-size:13px;">
          <span><b>${escHtml(d.manufacturer)} ${escHtml(d.model)}</b> <span class="muted">(${escHtml(d.oem)})</span></span>
          <span class="pill pill-red">${d.cnt} lỗi</span>
        </div>
      `).join("")
    : '<div style="color:var(--muted);font-size:13px;padding:10px 0;">Chưa có sự cố nào được báo về máy chủ.</div>';
}

function setOrderFilter(val, btn) {
  activeOrderFilter = val;
  document.querySelectorAll("#admOrderFilters .filter-pill").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  renderAdminOrders();
}

function renderAdminOrders() {
  const q = (document.getElementById("admOrderSearch")?.value || "").trim().toLowerCase();
  const list = (adminCache.orders || []).filter(o => {
    if (activeOrderFilter === "pending" && o.status !== "pending") return false;
    if (activeOrderFilter === "approved" && o.status !== "approved") return false;
    if (activeOrderFilter === "closed" && (o.status === "pending" || o.status === "approved")) return false;
    if (q) {
      const hay = `${o.order_code} ${o.customer_name} ${o.customer_contact} ${o.device_id} ${o.key_code}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  document.getElementById("admOrdersBody").innerHTML = list.map(o => `
    <tr>
      <td data-label="Mã đơn"><b class="mono">${escHtml(o.order_code)}</b><br/><span style="font-size:11.5px;color:var(--muted);">${fmtTime(o.created_at)}</span></td>
      <td data-label="Khách / Máy">${escHtml(o.customer_name)}${o.customer_contact ? " (" + escHtml(o.customer_contact) + ")" : ""}<br/><span class="mono" style="font-size:11.5px;color:#93c5fd;">${escHtml(o.device_id)}</span></td>
      <td data-label="Gói & Giá">${escHtml(o.plan_name || o.plan_id)}<br/><b class="num">${fmtVND(o.amount_vnd)}</b> ${o.is_free_trial ? '<span class="pill pill-green">Free</span>' : ''}</td>
      <td data-label="Trạng thái">${statusPill(o.status)}</td>
      <td data-label="Key" class="mono" style="color:var(--accent-bright);font-weight:700;">${escHtml(o.key_code || "—")}</td>
      <td data-label="Thao tác">
        <div class="row-actions">
          ${o.status === "pending"
            ? `<button class="btn btn-primary btn-xs" onclick="admApproveOrder(${o.id})">Duyệt</button>
               ${isAdmin() ? `<button class="btn btn-ghost btn-xs" onclick="admSimWebhook(${o.id})">Test</button>` : ""}
               <button class="btn btn-danger btn-xs" onclick="admRejectOrder(${o.id})">Hủy</button>`
            : (o.key_code ? `<button class="btn btn-ghost btn-xs" onclick="copyText('${escHtml(o.key_code)}','Đã copy Key!')">Copy</button>` : "—")}
        </div>
      </td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Không có đơn hàng khớp bộ lọc.</td></tr>';
}

function setKeyFilter(val, btn) {
  activeKeyFilter = val;
  document.querySelectorAll("#admKeyFilters .filter-pill").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  renderAdminKeys();
}

function renderAdminKeys() {
  const q = (document.getElementById("admKeySearch")?.value || "").trim().toLowerCase();
  const list = (adminCache.keys || []).filter(k => {
    if (activeKeyFilter !== "all" && k.status !== activeKeyFilter) return false;
    if (q) {
      const hay = `${k.key_code} ${k.device_id || ""} ${k.note || ""} ${k.plan_name || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  document.getElementById("admKeysBody").innerHTML = list.map(k => `
    <tr>
      <td data-label="Key" class="mono" style="color:var(--accent-bright);font-weight:800;">${escHtml(k.key_code)}<br/><span style="font-size:11px;color:var(--muted);font-family:var(--font-sans);">${escHtml(k.note || "")}</span></td>
      <td data-label="Gói">${escHtml(k.plan_name || k.plan_id)}</td>
      <td data-label="Trạng thái">${statusPill(k.status)}</td>
      <td data-label="Thiết bị" class="mono" style="font-size:12px;">${escHtml(k.device_id || "—")}</td>
      <td data-label="Hết hạn" style="font-size:12px;">${fmtTime(k.expires_at)}</td>
      <td data-label="Thao tác">
        <div class="row-actions">
          <button class="btn btn-ghost btn-xs" onclick="copyText('${escHtml(k.key_code)}','Đã copy Key!')">Copy</button>
          <button class="btn btn-sky btn-xs" onclick="admResetDevice(${k.id})">Reset máy</button>
          ${k.status !== "revoked" ? `<button class="btn btn-danger btn-xs" onclick="admRevokeKey(${k.id})">Khóa</button>` : ""}
        </div>
      </td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Không có Key nào khớp bộ lọc.</td></tr>';
}

async function loadAdminIncidents() {
  if (!isStaff()) return;
  const ev = document.getElementById("admIncType")?.value || "";
  const oem = document.getElementById("admIncOem")?.value || "";
  const qs = new URLSearchParams();
  if (ev) qs.set("event_type", ev);
  if (oem) qs.set("oem", oem);
  const res = await admApi("/api/admin/incidents?" + qs.toString());
  if (!res.ok) return;
  adminCache.incidents = await res.json();
  renderAdminIncidentsFromCache();
}

function renderAdminIncidentsFromCache() {
  const d = adminCache.incidents || { total: 0, by_event: [], top_models: [], items: [] };
  const evChips = (d.by_event || []).map(x => `<span class="pill pill-blue" style="margin:0 6px 4px 0;">${escHtml(x.event_type)}: ${x.cnt}</span>`).join("");
  const topDev = (d.top_models || []).map(x => `${escHtml(x.manufacturer)} ${escHtml(x.model)} (${x.cnt})`).join(" • ");
  document.getElementById("admIncSummary").innerHTML = `
    <div><b>Tổng sự cố:</b> ${d.total || 0} &nbsp; ${evChips}</div>
    ${topDev ? `<div style="margin-top:4px;color:var(--muted);"><b>Thiết bị gặp lỗi nhiều:</b> ${topDev}</div>` : ""}
  `;
  const incCls = t => (t === "APP_CRASH" || t === "RESTORE_VERIFY_FAIL") ? "pill-red" : (t === "MANUAL_FEEDBACK" ? "pill-sky" : "pill-amber");
  document.getElementById("admIncidentsBody").innerHTML = (d.items || []).map(it => `
    <tr>
      <td data-label="Thời gian" style="font-size:11.5px;white-space:nowrap;">${fmtTime(it.created_at)}</td>
      <td data-label="Loại"><span class="pill ${incCls(it.event_type)}">${escHtml(it.event_type)}</span></td>
      <td data-label="Thiết bị" style="font-size:12px;"><b>${escHtml(it.manufacturer)} ${escHtml(it.model)}</b><br/><span class="muted">API ${it.android_sdk} • ${Math.round((it.ram_total_mb || 0) / 1024 * 10) / 10}GB • Tier ${it.device_tier} • ${escHtml(it.soc)}</span></td>
      <td data-label="Phiên bản" style="font-size:12px;">v${escHtml(it.app_version)} (${escHtml(it.abi)})<br/><span class="mono" style="color:#93c5fd;">${escHtml(it.engine)}</span></td>
      <td data-label="Chi tiết" class="cell-block" style="font-size:12px;max-width:340px;"><b>${escHtml(it.summary)}</b>${it.detail ? `<pre style="white-space:pre-wrap;font-size:11px;color:var(--muted);margin:5px 0 0;max-height:110px;overflow:auto;background:var(--inset);padding:7px;border-radius:8px;border:1px solid var(--border);">${escHtml(it.detail)}</pre>` : ""}</td>
      <td data-label="Thao tác">${isAdmin() ? `<button class="btn btn-danger btn-xs" onclick="admDeleteIncident(${it.id})">Xóa</button>` : '<span class="muted">Chỉ xem</span>'}</td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Chưa có sự cố nào được ghi nhận.</td></tr>';
}

function renderAdminPlans() {
  document.getElementById("admPlansBody").innerHTML = (adminCache.plans || []).map(p => `
    <tr>
      <td data-label="Tên gói"><b>${escHtml(p.name)}</b></td>
      <td data-label="Thời hạn" class="num">${p.duration_hours} giờ</td>
      <td data-label="Giá bán"><input id="admPrice-${escHtml(p.id)}" class="input num" type="number" value="${p.price_vnd}" style="max-width:140px;" /></td>
      <td data-label="Miễn phí lần đầu"><input id="admFree-${escHtml(p.id)}" type="checkbox" style="width:18px;height:18px;" ${p.free_first_time ? "checked" : ""} /></td>
      <td data-label="Lưu"><button class="btn btn-primary btn-xs" onclick="admSavePlan('${escHtml(p.id)}')">Lưu</button></td>
    </tr>
  `).join("");
}

function switchOtaPlatform(plat) {
  activeOtaPlatform = plat === "ios" ? "ios" : "android";
  document.getElementById("otaTabAndroid").classList.toggle("active", activeOtaPlatform === "android");
  document.getElementById("otaTabIos").classList.toggle("active", activeOtaPlatform === "ios");
  renderAdminOtaForm();
}

function renderAdminOtaForm() {
  const s = adminCache.settings || {};
  const pre = activeOtaPlatform === "ios" ? "ios_" : "android_";
  document.getElementById("admUpdCode").value = s[pre + "version_code"] || (activeOtaPlatform === "ios" ? "24" : "30");
  document.getElementById("admUpdVer").value = s[pre + "version"] || "";
  document.getElementById("admUpdLog").value = s[pre + "changelog"] || "";
  document.getElementById("admUpdForce").checked = (s[pre + "force_update"] === "1");
}

function renderAdminSettings() {
  const s = adminCache.settings || {};
  document.getElementById("admBankId").value = s.bank_id || "";
  document.getElementById("admBankAcc").value = s.bank_account || "";
  document.getElementById("admBankOwner").value = s.bank_owner || "";
  document.getElementById("admWebhookSecret").value = s.webhook_secret || "";
  document.getElementById("admSupportContact").value = s.support_contact || "";
  document.getElementById("admGeminiKey").value = s.gemini_api_key || "";
  const gSt = document.getElementById("admGeminiStatus");
  if (gSt) {
    gSt.textContent = s.gemini_configured === "1"
      ? "Trạng thái: Đã kích hoạt Gemini AI kết hợp bot nội bộ."
      : "Trạng thái: Đang chạy bot nội bộ 0đ (ổn định, không tốn chi phí API).";
  }
  const origin = location.origin;
  document.getElementById("admWebhookUrls").innerHTML = `
    <div><b>SePay:</b> ${escHtml(origin)}/api/webhook/sepay</div>
    <div><b>Casso:</b> ${escHtml(origin)}/api/webhook/casso</div>
    <div><b>PayOS:</b> ${escHtml(origin)}/api/webhook/payos</div>
  `;
  document.getElementById("admWebhookLogsBody").innerHTML = (adminCache.webhookLogs || []).map(l => `
    <tr>
      <td data-label="Thời gian" style="font-size:12px;">${fmtTime(l.created_at)}</td>
      <td data-label="Cổng"><b>${escHtml(l.provider)}</b></td>
      <td data-label="Mã đơn" class="mono">${escHtml(l.order_code || "—")}</td>
      <td data-label="Số tiền" class="num">${fmtVND(l.amount_vnd)}</td>
      <td data-label="Nội dung" style="font-size:12px;color:var(--muted);">${escHtml(l.content)}</td>
      <td data-label="Kết quả" style="font-size:12px;color:var(--accent-bright);">${escHtml(l.result)}</td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Chưa có lịch sử webhook.</td></tr>';
}

function renderAdminUsers() {
  const q = (document.getElementById("admUserSearch")?.value || "").trim().toLowerCase();
  const list = (adminCache.users || []).filter(u => {
    if (!q) return true;
    return `${u.username} ${u.display_name} ${u.contact || ""} ${u.default_device_id || ""} ${u.role}`.toLowerCase().includes(q);
  });
  document.getElementById("admUsersBody").innerHTML = list.map(u => {
    const active = Number(u.is_active ?? 1) === 1;
    const isSelf = currentUser && Number(currentUser.id) === Number(u.id);
    return `
      <tr>
        <td data-label="Tài khoản"><b>@${escHtml(u.username)}</b><br/><span style="font-size:12px;color:var(--muted);">${escHtml(u.display_name)}</span></td>
        <td data-label="Liên hệ / Máy" style="font-size:12px;">${escHtml(u.contact || "—")}<br/><span class="mono" style="color:#93c5fd;">${escHtml(u.default_device_id || "—")}</span></td>
        <td data-label="Vai trò">
          <select id="roleSel-${u.id}" class="input" style="min-height:34px;padding:4px 8px;width:auto;font-size:12.5px;" ${isSelf ? "disabled" : ""}>
            <option value="user" ${u.role === "user" ? "selected" : ""}>user (Khách)</option>
            <option value="support" ${u.role === "support" ? "selected" : ""}>support (Hỗ trợ)</option>
            <option value="admin" ${u.role === "admin" ? "selected" : ""}>admin (Toàn quyền)</option>
          </select>
        </td>
        <td data-label="Trạng thái">${active ? '<span class="pill pill-green">Hoạt động</span>' : '<span class="pill pill-red">Đã khóa</span>'}</td>
        <td data-label="Ngày tạo" style="font-size:12px;">${fmtTime(u.created_at)}</td>
        <td data-label="Thao tác">
          <div class="row-actions">
            ${isSelf ? '<span class="muted" style="font-size:12px;">Bạn</span>' : `
              <button class="btn btn-primary btn-xs" onclick="admSaveUserRole(${u.id}, ${active})">Lưu quyền</button>
              <button class="btn ${active ? "btn-danger" : "btn-sky"} btn-xs" onclick="admSaveUserRole(${u.id}, ${!active})">${active ? "Khóa" : "Mở khóa"}</button>
            `}
          </div>
        </td>
      </tr>
    `;
  }).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="6" style="color:var(--muted);">Không tìm thấy tài khoản.</td></tr>';
}

async function loadAdminAuditLogs() {
  if (!isAdmin()) return;
  const res = await admApi("/api/admin/audit-logs");
  if (!res.ok) return;
  adminCache.auditLogs = await res.json();
  renderAdminAudit();
}

function renderAdminAudit() {
  document.getElementById("admAuditBody").innerHTML = (adminCache.auditLogs || []).map(a => `
    <tr>
      <td data-label="Thời gian" style="font-size:12px;white-space:nowrap;">${fmtTime(a.created_at)}</td>
      <td data-label="Người thao tác"><b>@${escHtml(a.actor_username)}</b> ${rolePill(a.actor_role)}</td>
      <td data-label="Hành động"><span class="mono" style="font-size:12px;color:var(--sky);">${escHtml(a.action)}</span></td>
      <td data-label="Đối tượng" class="mono" style="font-size:12px;">${escHtml(a.target || "—")}</td>
      <td data-label="Chi tiết" style="font-size:12px;color:var(--muted);">${escHtml(a.detail || "—")}</td>
    </tr>
  `).join("") || '<tr class="empty-row"><td class="cell-empty" colspan="5" style="color:var(--muted);">Chưa có nhật ký thao tác nào.</td></tr>';
}

async function admApproveOrder(id) { const r = await admApi(`/api/admin/orders/${id}/approve`, { method: "POST" }); if (r.ok) { showToast("Đã duyệt đơn & cấp Key!"); loadAdminData(); } }
async function admSimWebhook(id) { const r = await admApi(`/api/admin/orders/${id}/simulate-webhook`, { method: "POST" }); if (r.ok) { showToast("Đã giả lập Webhook!"); loadAdminData(); } }
async function admRejectOrder(id) { const r = await admApi(`/api/admin/orders/${id}/reject`, { method: "POST" }); if (r.ok) { showToast("Đã hủy đơn!"); loadAdminData(); } }
async function admRevokeKey(id) { if (!confirm("Khóa vĩnh viễn Key này?")) return; const r = await admApi(`/api/admin/keys/${id}/revoke`, { method: "POST" }); if (r.ok) { showToast("Đã khóa Key!"); loadAdminData(); } }
async function admResetDevice(id) { const r = await admApi(`/api/admin/keys/${id}/reset-device`, { method: "POST" }); if (r.ok) { showToast("Đã reset thiết bị!"); loadAdminData(); } }
async function admDeleteIncident(id) { const r = await admApi(`/api/admin/incidents/${id}`, { method: "DELETE" }); if (r.ok) loadAdminIncidents(); }
async function admClearIncidents() { if (!confirm("Xóa toàn bộ log sự cố?")) return; const r = await admApi("/api/admin/incidents", { method: "DELETE" }); if (r.ok) { showToast("Đã xóa toàn bộ log sự cố!"); loadAdminData(); } }

async function admGenerateKeys() {
  const plan_id = document.getElementById("admGenPlan").value;
  const quantity = parseInt(document.getElementById("admGenQty").value, 10) || 1;
  const note = document.getElementById("admGenNote").value.trim();
  const res = await admApi("/api/admin/keys/generate", { method: "POST", body: JSON.stringify({ plan_id, quantity, note }) });
  if (!res.ok) return;
  const d = await res.json();
  document.getElementById("admGenResult").innerHTML = "Đã tạo Key: <b class='mono'>" + escHtml((d.keys || []).join(", ")) + "</b>";
  showToast("Đã tạo " + (d.keys || []).length + " Key mới!");
  loadAdminData();
}

async function admSavePlan(id) {
  const price_vnd = parseInt(document.getElementById("admPrice-" + id).value, 10) || 0;
  const free_first_time = document.getElementById("admFree-" + id).checked;
  const r = await admApi("/api/admin/plans/" + encodeURIComponent(id), { method: "PUT", body: JSON.stringify({ price_vnd, free_first_time }) });
  if (r.ok) { showToast("Đã lưu cấu hình gói!"); loadAdminData(); loadInit(); }
}

async function admSaveAppUpdate() {
  const r = await admApi("/api/admin/app-update", {
    method: "PUT",
    body: JSON.stringify({
      platform: activeOtaPlatform,
      version_code: parseInt(document.getElementById("admUpdCode").value, 10) || 1,
      version_name: document.getElementById("admUpdVer").value.trim(),
      changelog: document.getElementById("admUpdLog").value.trim(),
      force_update: document.getElementById("admUpdForce").checked
    })
  });
  if (r.ok) {
    showToast("Đã phát hành OTA cho " + activeOtaPlatform.toUpperCase() + "!");
    loadAdminData();
    loadInit();
  }
}

async function admSaveSettings() {
  const r = await admApi("/api/admin/settings", {
    method: "PUT",
    body: JSON.stringify({
      bank_id: document.getElementById("admBankId").value,
      bank_account: document.getElementById("admBankAcc").value,
      bank_owner: document.getElementById("admBankOwner").value,
      webhook_secret: document.getElementById("admWebhookSecret").value,
      support_contact: document.getElementById("admSupportContact").value,
      gemini_api_key: document.getElementById("admGeminiKey").value
    })
  });
  if (r.ok) { showToast("Đã lưu cấu hình hệ thống & Chatbot!"); loadAdminData(); }
}

async function admSaveUserRole(userId, nextActive) {
  const role = document.getElementById("roleSel-" + userId)?.value || "user";
  const r = await admApi(`/api/admin/users/${userId}/role`, {
    method: "PUT",
    body: JSON.stringify({ role, is_active: !!nextActive })
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) return showToast(d.detail || "Lỗi cập nhật quyền!", true);
  showToast("Đã cập nhật phân quyền tài khoản!");
  loadAdminData();
}

/* ---------------- Hybrid 24/7 Chatbot Widget ---------------- */
function toggleChat(forceState) {
  chatOpen = typeof forceState === "boolean" ? forceState : !chatOpen;
  const panel = document.getElementById("chatPanel");
  if (!panel) return;
  panel.classList.toggle("open", chatOpen);
  if (chatOpen && !chatBootstrapped) {
    chatBootstrapped = true;
    appendChatBubble("bot",
      "Chào bạn! Mình là Trợ lý Game Mode Pro 24/7.\nBạn cần tư vấn chọn bản cho máy, xem bảng giá, sửa lỗi mã 6 số hay tra cứu đơn hàng (dán mã ORD... / GMA-...)?",
      [
        { label: "Máy mình dùng bản nào?", type: "prompt", value: "Máy mình nên tải bản nào?" },
        { label: "Xem bảng giá & Free", type: "prompt", value: "Xem bảng giá và gói miễn phí" },
        { label: "Hướng dẫn cài đặt", type: "guide", value: "open" }
      ]
    );
  }
  if (chatOpen) setTimeout(() => document.getElementById("chatInput")?.focus(), 120);
}

function appendChatBubble(role, text, actions = []) {
  const box = document.getElementById("chatMsgs");
  if (!box) return;
  const div = document.createElement("div");
  div.className = "chat-bubble " + role;
  div.textContent = text;

  if (role === "bot" && Array.isArray(actions) && actions.length > 0) {
    const row = document.createElement("div");
    row.className = "chat-actions-row";
    actions.forEach(a => {
      const b = document.createElement("button");
      b.className = "chat-chip";
      b.textContent = a.label;
      b.onclick = () => handleChatAction(a);
      row.appendChild(b);
    });
    div.appendChild(row);
  }
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

function handleChatAction(a) {
  if (!a) return;
  if (a.type === "page") { toggleChat(false); goPage(a.value); }
  else if (a.type === "guide") { toggleChat(false); openGuideModal(); }
  else if (a.type === "copy") { copyText(a.value, "Đã copy: " + a.value); }
  else if (a.type === "prompt") { sendChatPrompt(a.value); }
}

function sendChatPrompt(txt) {
  const inp = document.getElementById("chatInput");
  if (inp) inp.value = txt;
  sendChatMessage();
}

async function sendChatMessage() {
  const inp = document.getElementById("chatInput");
  const btn = document.getElementById("chatSendBtn");
  if (!inp) return;
  const msg = inp.value.trim();
  if (!msg) return;
  inp.value = "";
  appendChatBubble("user", msg);
  chatHistory.push({ role: "user", text: msg });

  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: msg, device_hint: navigator.userAgent.slice(0, 120), history: chatHistory.slice(-6) })
    });
    const d = await res.json();
    if (!res.ok) {
      appendChatBubble("bot", d.detail || "Trợ lý đang bận một chút, bạn thử lại sau vài giây nhé.");
    } else {
      appendChatBubble("bot", d.reply || "Mình đã nhận câu hỏi của bạn.", d.actions || []);
      chatHistory.push({ role: "bot", text: d.reply || "" });
    }
  } catch (e) {
    appendChatBubble("bot", "Không kết nối được máy chủ chat. Kiểm tra lại mạng giúp mình nhé!");
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ---------------- Storefront Init, Checkout & Lookup ---------------- */
async function loadInit() {
  detectVisitorDevice();
  const [infoRes, plansRes] = await Promise.all([fetch("/api/public-info"), fetch("/api/plans")]);
  const info = await infoRes.json();
  const plans = await plansRes.json();

  const heroBadge = document.getElementById("heroVersionBadge");
  if (heroBadge && info.android_version) {
    const shortAnd = String(info.android_version).split(" ")[0];
    const shortIos = String(info.ios_version || "5.6").split(" ")[0];
    heroBadge.textContent = `Android v${shortAnd} • iOS v${shortIos} JB & Lite No-JB`;
  }

  if (info.android_version) {
    const titleEl = document.getElementById("dlAndroidTitle");
    if (titleEl) titleEl.textContent = "Game Mode Pro v" + info.android_version;
  }
  if (info.android_changelog) {
    const banner = document.getElementById("webUpdateBanner");
    const verEl = document.getElementById("webUpdateBadgeVer");
    const logEl = document.getElementById("webUpdateChangelog");
    if (banner && verEl && logEl) {
      verEl.textContent = "v" + (info.android_version || "6.0") + " (Code " + (info.android_version_code || "30") + ")";
      logEl.textContent = info.android_changelog;
      banner.style.display = "block";
    }
  }
  if (info.android_apk_ready) {
    const mb = (info.android_apk_size_kb / 1024).toFixed(2);
    document.getElementById("btnDlAndroid").innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Tải 64-bit v${escHtml(info.android_version)} (${mb} MB)`;
  }
  if (info.android_32bit_apk_ready) {
    const mb32 = (info.android_32bit_apk_size_kb / 1024).toFixed(2);
    document.getElementById("btnDlAndroid32").innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Tải 32-bit v${escHtml(info.android_version)} (${mb32} MB)`;
  }

  if (info.ios_version) {
    const iosTitle = document.getElementById("dlIosTitle");
    if (iosTitle) iosTitle.textContent = "Game Mode Pro v" + info.ios_version;
  }
  const btnIos = document.getElementById("btnDlIos");
  const iosNote = document.getElementById("dlIosNote");
  const iosPill = document.getElementById("iosStatusPill");
  if (info.ios_tipa_ready && btnIos) {
    const mbIos = (info.ios_tipa_size_kb / 1024).toFixed(2);
    btnIos.className = "btn btn-sky";
    btnIos.innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Tải GameMode-iOS v${escHtml(info.ios_version)} (${mbIos} MB)`;
    if (iosNote && info.ios_changelog) iosNote.textContent = info.ios_changelog;
  } else if (btnIos && iosPill) {
    iosPill.className = "pill pill-amber";
    iosPill.textContent = "Đang cập nhật .tipa";
    btnIos.removeAttribute("href");
    btnIos.style.opacity = "0.6";
  }

  const btnIosStock = document.getElementById("btnDlIosStock");
  if (info.ios_stock_ipa_ready && btnIosStock) {
    const kb = Math.round(info.ios_stock_ipa_size_kb);
    btnIosStock.innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg> Tải iOS Lite No-JB v2.0 (${kb} KB .ipa)`;
  }

  const freeNames = plans.filter(p => p.free_first_time).map(p => p.name.replace(/\s*\(.*?\)/g, ""));
  const statFreeLbl = document.getElementById("statFreeLbl");
  if (statFreeLbl) {
    statFreeLbl.textContent = freeNames.length > 0 ? ("Miễn phí lần đầu: " + freeNames.join(", ")) : "Gói linh hoạt từ 1 ngày đến 1 năm";
  }

  document.getElementById("plansGrid").innerHTML = plans.map(p => {
    const isPop = p.id === "month";
    const badge = isPop
      ? (p.free_first_time ? "Phổ biến • Miễn phí lần đầu" : "Phổ biến nhất")
      : (p.free_first_time ? "Miễn phí lần đầu" : (p.id === "year" ? "Tiết kiệm nhất" : (p.id === "week" ? "Linh hoạt 7 ngày" : "Trải nghiệm nhanh")));
    return `
      <div class="card plan-card ${isPop ? "popular" : ""}">
        <div>
          <span class="pill ${p.free_first_time ? "pill-green" : (isPop ? "pill-sky" : "pill-amber")}">${badge}</span>
          <div style="font-size:18px;font-weight:800;margin-top:8px;">${escHtml(p.name)}</div>
          <div class="plan-price num">${fmtVND(p.price_vnd)}</div>
          <div style="color:var(--muted);font-size:13px;line-height:1.5;">${escHtml(p.description)}</div>
          <ul class="plan-list">
            <li>Tối ưu chuyên sâu &amp; Khôi phục xác thực 100%</li>
            <li>Cảnh báo quá nhiệt &amp; DNS Gaming</li>
            <li>Cấp Key tự động 3 giây • Hỗ trợ 24/7</li>
          </ul>
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;">
          ${p.free_first_time ? `<button class="btn btn-primary btn-block" onclick="submitOrder('${escHtml(p.id)}', true)">Nhận Miễn phí lần đầu (0đ)</button>` : ""}
          <button class="btn ${p.free_first_time ? "btn-ghost" : "btn-amber"} btn-block" onclick="submitOrder('${escHtml(p.id)}', false)">Mua qua VietQR</button>
        </div>
      </div>
    `;
  }).join("");

  if (userToken) {
    await loadAccountData();
  } else {
    renderNavbarAuth();
  }

  if (location.pathname === "/admin" && isStaff()) {
    goPage("admin");
  } else if (urlParams.get("device")) {
    goPage("pricing");
  }
}

function openModal(title, bodyHtml, qrData, keyCode) {
  document.getElementById("modalTitle").textContent = title;
  document.getElementById("modalBody").innerHTML = bodyHtml;
  const qrArea = document.getElementById("modalQrArea");
  const keyArea = document.getElementById("modalKeyArea");

  if (qrData && qrData.bank_account) {
    activeOrderCode = qrData.order_code;
    activeOrderBankAcc = qrData.bank_account;
    activeQrUrl = `https://img.vietqr.io/image/${encodeURIComponent(qrData.bank_id)}-${encodeURIComponent(qrData.bank_account)}-compact2.png?amount=${qrData.amount_vnd}&addInfo=${encodeURIComponent(qrData.order_code)}&accountName=${encodeURIComponent(qrData.bank_owner || "")}`;
    document.getElementById("modalQrImg").src = activeQrUrl;
    document.getElementById("modalQrInfo").innerHTML = `
      <div>Ngân hàng: <b>${escHtml(qrData.bank_id)}</b></div>
      <div>Số tài khoản: <b class="mono">${escHtml(qrData.bank_account)}</b></div>
      <div>Chủ tài khoản: <b>${escHtml(qrData.bank_owner || "—")}</b></div>
      <div>Số tiền: <b class="num" style="color:var(--accent-bright);">${fmtVND(qrData.amount_vnd)}</b></div>
      <div>Nội dung CK (bắt buộc đúng): <b class="mono" style="color:#fbbf24;font-size:15px;">${escHtml(qrData.order_code)}</b></div>
    `;
    qrArea.style.display = "block";
    startCountdown(qrData.expires_in_seconds || 600);
  } else {
    qrArea.style.display = "none";
  }

  if (keyCode) {
    activeKeyCode = keyCode;
    document.getElementById("modalKeyCode").textContent = keyCode;
    keyArea.style.display = "block";
  } else {
    keyArea.style.display = "none";
  }

  document.getElementById("payModal").classList.add("open");
}

function saveActiveQrImage() {
  if (!activeQrUrl) return;
  fetch(activeQrUrl).then(r => r.blob()).then(blob => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `VietQR-${activeOrderCode || "GameModePro"}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast("Đã tải ảnh QR! Mở app ngân hàng chọn quét từ ảnh.");
  }).catch(() => {
    window.open(activeQrUrl, "_blank");
  });
}

function closeModal() {
  document.getElementById("payModal").classList.remove("open");
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
}

function startCountdown(seconds) {
  if (countdownTimer) clearInterval(countdownTimer);
  let rem = Math.max(0, Number(seconds) || 600);
  const clock = document.getElementById("countdownClock");
  const tick = () => {
    const m = String(Math.floor(rem / 60)).padStart(2, "0");
    const s = String(rem % 60).padStart(2, "0");
    if (clock) clock.textContent = `${m}:${s}`;
    if (rem <= 0) { clearInterval(countdownTimer); countdownTimer = null; }
    rem--;
  };
  tick();
  countdownTimer = setInterval(tick, 1000);
}

async function cancelCurrentOrder() {
  if (!activeOrderCode) return closeModal();
  await fetch("/api/orders/" + encodeURIComponent(activeOrderCode) + "/cancel", { method: "POST" });
  closeModal();
  showToast("Đã hủy đơn " + activeOrderCode);
  if (userToken) loadAccountData();
}

async function submitOrder(planId, isFree) {
  const device_id = document.getElementById("deviceId").value.trim();
  const customer_name = document.getElementById("custName").value.trim() || "Khách hàng";
  const customer_contact = document.getElementById("custContact").value.trim();
  if (!device_id || device_id.length < 6) {
    showToast("Vui lòng nhập Mã thiết bị (copy từ App Game Mode)!", true);
    document.getElementById("deviceId").focus();
    return;
  }

  const headers = { "Content-Type": "application/json" };
  if (userToken) headers["Authorization"] = "Bearer " + userToken;
  const res = await fetch("/api/orders", {
    method: "POST", headers,
    body: JSON.stringify({ plan_id: planId, device_id, customer_name, customer_contact, is_free_trial: isFree })
  });
  const data = await res.json();
  if (!res.ok) return showToast(data.detail || "Có lỗi xảy ra!", true);

  if (data.status === "approved" && data.key_code) {
    openModal(
      "Nhận Key miễn phí thành công",
      `Gói: <b>${escHtml(data.plan_name)}</b> • Thiết bị: <b class="mono">${escHtml(device_id)}</b><br/>Sao chép Key bên dưới và dán vào App Game Mode Pro:`,
      null, data.key_code
    );
  } else {
    document.getElementById("lookupCode").value = data.order_code;
    openModal(
      "Quét mã VietQR để thanh toán",
      `Đơn hàng <b class="mono">${escHtml(data.order_code)}</b> • Gói: <b>${escHtml(data.plan_name)}</b>`,
      data, ""
    );
    startPolling(data.order_code);
  }
}

function startPolling(code) {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    const res = await fetch("/api/orders/" + encodeURIComponent(code));
    if (!res.ok) return;
    const d = await res.json();
    if (d.status === "approved" && d.key_code) {
      clearInterval(pollTimer);
      openModal(
        "Thanh toán thành công — Đã cấp Key",
        `Mã đơn: <b class="mono">${escHtml(d.order_code)}</b> • Gói: <b>${escHtml(d.plan_name)}</b><br/>Sao chép Key bên dưới dán vào app để kích hoạt:`,
        null, d.key_code
      );
      if (userToken) loadAccountData();
    } else if (d.status === "expired") {
      clearInterval(pollTimer);
      if (countdownTimer) clearInterval(countdownTimer);
      openModal("Đơn hàng đã tự động hủy", `Đơn <b class="mono">${escHtml(d.order_code)}</b> đã quá 10 phút chưa thanh toán.`, null, "");
      if (userToken) loadAccountData();
    } else if (d.status === "cancelled" || d.status === "rejected") {
      clearInterval(pollTimer);
      if (countdownTimer) clearInterval(countdownTimer);
      openModal("Đơn hàng đã hủy", `Mã đơn <b class="mono">${escHtml(d.order_code)}</b> đã bị hủy.`, null, "");
      if (userToken) loadAccountData();
    }
  }, 2000);
}

async function lookupOrder() {
  const q = document.getElementById("lookupCode").value.trim();
  const box = document.getElementById("lookupResults");
  if (!q) return showToast("Vui lòng nhập Mã thiết bị hoặc Mã đơn hàng!", true);
  const res = await fetch("/api/lookup?q=" + encodeURIComponent(q));
  const d = await res.json();
  if (!res.ok) {
    box.style.display = "none";
    return showToast(d.detail || "Không tìm thấy kết quả!", true);
  }
  const list = d.results || [];
  box.style.display = "block";
  box.innerHTML = `
    <div class="tbl-wrap" style="background:var(--inset);border:1px solid var(--border);border-radius:12px;padding:6px 10px;">
      <table class="resp-table">
        <thead><tr><th>Mã đơn</th><th>Gói / Thiết bị</th><th>Trạng thái</th><th>Key bản quyền</th><th>Hạn dùng</th><th>Thao tác</th></tr></thead>
        <tbody>
          ${list.map(o => `
            <tr>
              <td data-label="Mã đơn" class="mono"><b>${escHtml(o.order_code)}</b><br/><span style="font-size:11px;color:var(--muted);">${fmtTime(o.created_at)}</span></td>
              <td data-label="Gói / Máy">${escHtml(o.plan_name || o.plan_id)}<br/><span class="mono" style="font-size:11px;color:#93c5fd;">${escHtml(o.device_id)}</span></td>
              <td data-label="Trạng thái">${statusPill(o.status)}</td>
              <td data-label="Key" class="mono" style="color:var(--accent-bright);font-weight:800;">${escHtml(o.key_code || "—")}</td>
              <td data-label="Hạn dùng" style="font-size:12px;">${o.key_expires_at ? fmtTime(o.key_expires_at) : (o.key_code ? "Chưa kích hoạt" : "—")}</td>
              <td data-label="Thao tác">
                ${o.key_code
                  ? `<button class="btn btn-primary btn-xs" onclick="copyText('${escHtml(o.key_code)}','Đã copy Key!')">Copy Key</button>`
                  : (o.status === "pending" ? `<button class="btn btn-ghost btn-xs" onclick="startPolling('${escHtml(o.order_code)}');openModal('Đang theo dõi đơn','Mã đơn <b class=mono>${escHtml(o.order_code)}</b> • Số tiền: <b>${fmtVND(o.amount_vnd)}</b>',null,'')">Theo dõi</button>` : "—")}
              </td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    </div>
  `;
  showToast("Tìm thấy " + list.length + " kết quả!");
}

loadInit();
