/* Game Mode Pro v7.0 Storefront, RBAC Admin Workspace & 24/7 Hybrid Chatbot */
let userToken = localStorage.getItem("gm_user_token") || "";
let currentUser = null;
let pollTimer = null;
let countdownTimer = null;
let activeKeyCode = "";
let activeOrderCode = "";
let activeOrderBankAcc = "";
let activeQrUrl = "";
let activeQrPngBlob = null;
let activeQrPngCode = "";
let pendingOrder = null;
let isSubmittingOrder = false;
let isSavingQr = false;
let lastOrderSubmitAt = 0;
let pendingCheckoutReq = null;
const PENDING_ORDER_STORAGE_KEY = "gm_pending_order_v1";
const WEB_THEME_STORAGE_KEY = "gm_web_theme";

const ICON_SUN = '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>';
const ICON_MOON = '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';

function getWebTheme() {
  return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
}

function applyWebThemeUI(theme) {
  const isLight = theme === "light";
  if (isLight) document.documentElement.setAttribute("data-theme", "light");
  else document.documentElement.removeAttribute("data-theme");
  const btn = document.getElementById("themeToggleBtn");
  if (btn) {
    btn.innerHTML = isLight ? ICON_MOON : ICON_SUN;
    btn.title = isLight ? "Chuyển sang Chế độ Tối" : "Chuyển sang Chế độ Sáng";
  }
  const pf = document.getElementById("heroPhoneFrame");
  const pfTxt = document.getElementById("pfToggleTxt");
  if (pf) {
    pf.classList.toggle("preview-light", isLight);
    if (pfTxt) pfTxt.textContent = isLight ? "Xem thử Chế độ Tối trên App" : "Xem thử Chế độ Sáng trên App";
  }
}

function toggleWebTheme() {
  const next = getWebTheme() === "light" ? "dark" : "light";
  try { localStorage.setItem(WEB_THEME_STORAGE_KEY, next); } catch (e) {}
  applyWebThemeUI(next);
}

function toggleHeroPhonePreview() {
  const pf = document.getElementById("heroPhoneFrame");
  const pfTxt = document.getElementById("pfToggleTxt");
  if (!pf) return;
  const nowLight = pf.classList.toggle("preview-light");
  if (pfTxt) pfTxt.textContent = nowLight ? "Xem thử Chế độ Tối trên App" : "Xem thử Chế độ Sáng trên App";
}

async function pasteIntoField(inputId) {
  const el = document.getElementById(inputId);
  if (!el) return;
  try {
    if (navigator.clipboard && navigator.clipboard.readText) {
      const txt = (await navigator.clipboard.readText()).trim();
      if (txt) {
        el.value = txt.toUpperCase();
        el.focus();
        showToast("Đã dán: " + el.value);
        return;
      }
    }
    el.focus();
    showToast("Nhấn giữ vào ô nhập để dán từ bộ nhớ tạm!");
  } catch (e) {
    el.focus();
    showToast("Nhấn giữ vào ô nhập để dán từ bộ nhớ tạm!");
  }
}

function openLookupModal() {
  const m = document.getElementById("lookupModal");
  if (!m) return;
  const inp = document.getElementById("lookupCode");
  const devVal = document.getElementById("deviceId")?.value.trim() || "";
  if (inp && !inp.value && devVal) inp.value = devVal;
  m.classList.add("open");
  setTimeout(() => inp?.focus(), 80);
}
function closeLookupModal() {
  document.getElementById("lookupModal")?.classList.remove("open");
}

function openDevicePromptModal(planId, isFree, triggerBtn) {
  pendingCheckoutReq = { planId, isFree, triggerBtn };
  const m = document.getElementById("devicePromptModal");
  if (!m) return;
  const inp = document.getElementById("promptDeviceId");
  const nameInp = document.getElementById("promptCustName");
  const titleEl = document.getElementById("dpTitle");
  const btnEl = document.getElementById("dpConfirmBtn");
  if (inp) inp.value = document.getElementById("deviceId")?.value.trim() || "";
  if (nameInp) nameInp.value = document.getElementById("custName")?.value.trim() || "";
  if (titleEl) titleEl.textContent = isFree ? "Nhập Mã thiết bị nhận Key 0đ" : "Nhập Mã thiết bị để mở VietQR";
  if (btnEl) btnEl.textContent = isFree ? "Nhận Key miễn phí ngay" : "Tiếp tục mở mã VietQR";
  m.classList.add("open");
  setTimeout(() => inp?.focus(), 80);
}
function closeDevicePromptModal() {
  document.getElementById("devicePromptModal")?.classList.remove("open");
}
function confirmDevicePrompt() {
  const dev = (document.getElementById("promptDeviceId")?.value || "").trim();
  const nm = (document.getElementById("promptCustName")?.value || "").trim();
  if (!dev || dev.length < 6) {
    showToast("Vui lòng nhập hoặc dán đúng Mã thiết bị (VD: GMA-...)", true);
    document.getElementById("promptDeviceId")?.focus();
    return;
  }
  const mainDev = document.getElementById("deviceId");
  const mainName = document.getElementById("custName");
  if (mainDev) mainDev.value = dev;
  if (mainName && nm) mainName.value = nm;
  closeDevicePromptModal();
  if (pendingCheckoutReq) {
    const req = pendingCheckoutReq;
    pendingCheckoutReq = null;
    submitOrder(req.planId, req.isFree, req.triggerBtn, false);
  }
}

function toggleExtraCustomerFields(btn) {
  const box = document.getElementById("deviceExtraFields");
  if (!box) return;
  const open = box.classList.toggle("open");
  if (btn) btn.textContent = open ? "− Ẩn tên / Zalo" : "+ Tên / Zalo (tùy chọn)";
}

function renewDeviceFromAccount(devId) {
  if (devId) {
    const el = document.getElementById("deviceId");
    if (el) el.value = devId;
  }
  goPage("pricing");
  if (devId) showToast("Đã điền sẵn Mã thiết bị " + devId + " — chọn gói muốn gia hạn!");
}

function isIosDevice() {
  const ua = navigator.userAgent || "";
  return /iPad|iPhone|iPod/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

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
  document.querySelectorAll("#guideModal .brand-tab").forEach(x => x.classList.remove("active"));
  btn.classList.add("active");
  document.getElementById("brandGuideText").innerHTML = BRAND_GUIDES[b] || BRAND_GUIDES.samsung;
}
function pickInlineBrand(b, btn) {
  const wrap = btn.closest(".card");
  if (wrap) wrap.querySelectorAll(".brand-tab").forEach(x => x.classList.remove("active"));
  btn.classList.add("active");
  const names = { samsung: "Samsung", xiaomi: "Xiaomi / Redmi", oppo: "OPPO / Realme", vivo: "Vivo / Pixel" };
  const el = document.getElementById("inlineBrandText");
  if (el) el.innerHTML = `<b>${names[b] || "Android"}:</b> ${BRAND_GUIDES[b] || BRAND_GUIDES.samsung}`;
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
    if (hpHint) hpHint.textContent = devLbl;
    if (bar && title && sub && cta) {
      bar.style.display = "flex";
      title.textContent = "Nhận diện thiết bị: " + devLbl;
      sub.textContent = "Đã đưa bản iOS (TrollStore / Jailbreak) lên đầu trang để bạn tải nhanh.";
      cta.textContent = "Tải GameMode-iOS (.tipa)";
      cta.href = "/download/ios";
    }
    const jb = document.getElementById("dlIosJbCard");
    if (jb) jb.classList.add("is-recommended");
    return devLbl;
  }
  if (isAndroid) {
    if (hpHint) hpHint.textContent = "Android";
    if (bar && title && sub && cta) {
      bar.style.display = "flex";
      title.textContent = "Nhận diện thiết bị: Điện thoại Android";
      sub.textContent = "Gợi ý tải Game Mode Pro v7.1 (bản 64-bit cho đa số máy, 32-bit cho máy RAM ≤ 3GB).";
      cta.textContent = "Tải Android 64-bit";
      cta.href = "/download/android";
    }
    const andCard = document.getElementById("dlAndroidCard");
    if (andCard) andCard.classList.add("is-recommended");
    return "Android";
  }
  if (hpHint) hpHint.textContent = "Anti-Ban 100%";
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
          <button class="btn btn-sky btn-xs" onclick="renewDeviceFromAccount('${escHtml(k.device_id || "")}')">Gia hạn nhanh</button>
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
      <td data-label="Key" class="mono" style="color:var(--accent-bright);">
        ${o.key_code ? escHtml(o.key_code) : (o.status === "pending" ? `<button class="btn btn-amber btn-xs" onclick="reopenOrderByCode('${escHtml(o.order_code)}')">Mở lại QR</button>` : "—")}
      </td>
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
  incidents: ["Sự cố & Phân tích thiết bị", "Báo cáo ẩn danh từ Android v7.0 giúp tối ưu bản tiếp theo"],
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
    ? `<div class="kpi-card"><div class="kpi-lbl">Doanh thu đã duyệt</div><div class="kpi-val num" style="color:var(--accent-bright);">${fmtVND(s.revenue_vnd)}</div><div class="kpi-sub">Hôm nay: <b>${fmtVND(s.today_revenue_vnd || 0)}</b> • SePay: ${s.sepay_auto_used || 0}/${s.sepay_auto_limit || 50}</div></div>`
    : `<div class="kpi-card"><div class="kpi-lbl">Đơn duyệt hôm nay</div><div class="kpi-val num" style="color:var(--sky);">${s.today_orders || 0}</div><div class="kpi-sub">Tài khoản đăng ký: ${s.total_users || 0}</div></div>`;

  document.getElementById("adminStatsGrid").innerHTML = `
    ${revCard}
    <div class="kpi-card"><div class="kpi-lbl">Đơn chờ xử lý</div><div class="kpi-val num" style="color:var(--amber);">${s.pending_orders || 0}</div><div class="kpi-sub">Tự hủy sau 10 phút nếu chưa CK</div></div>
    <div class="kpi-card"><div class="kpi-lbl">Key đang hoạt động</div><div class="kpi-val num">${s.active_keys || 0} <span style="font-size:14px;color:var(--muted);">/ ${s.total_keys || 0}</span></div><div class="kpi-sub">Dùng thử đã nhận: ${s.total_trials || 0}</div></div>
    <div class="kpi-card"><div class="kpi-lbl">Sự cố thiết bị</div><div class="kpi-val num" style="color:${(s.total_incidents || 0) > 0 ? "var(--danger-text)" : "var(--accent-bright)"};">${s.total_incidents || 0}</div><div class="kpi-sub">Báo cáo ẩn danh gần đây</div></div>
  `;

  renderAdmin7dChart(s.daily_7d || []);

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

function fmtShortK(n) {
  const v = Number(n || 0);
  if (v >= 1000000) return (v / 1000000).toFixed(1).replace(".0", "") + "tr";
  if (v >= 1000) return Math.round(v / 1000) + "k";
  return String(v);
}

function renderAdmin7dChart(days) {
  const wrap = document.getElementById("admChart7d");
  const pill = document.getElementById("admChartTotalPill");
  const sub = document.getElementById("admChartSub");
  if (!wrap) return;
  if (!days.length) {
    wrap.innerHTML = '<div style="color:var(--muted);font-size:13px;padding:16px 0;">Chưa có dữ liệu 7 ngày gần nhất.</div>';
    return;
  }
  const showMoney = isAdmin();
  const totalRev = days.reduce((a, x) => a + Number(x.revenue_vnd || 0), 0);
  const totalOrd = days.reduce((a, x) => a + Number(x.orders || 0), 0);
  const maxVal = Math.max(1, ...days.map(x => showMoney ? Number(x.revenue_vnd || 0) : Number(x.orders || 0)));

  if (pill) pill.textContent = showMoney ? `${fmtVND(totalRev)} (${totalOrd} đơn)` : `${totalOrd} đơn duyệt`;
  if (sub) sub.textContent = showMoney ? "Tổng doanh thu & đơn đã duyệt trong 7 ngày qua (UTC+7)" : "Số đơn đã duyệt trong 7 ngày qua (UTC+7)";

  wrap.innerHTML = `
    <div class="chart-bars">
      ${days.map(d => {
        const val = showMoney ? Number(d.revenue_vnd || 0) : Number(d.orders || 0);
        const pct = val > 0 ? Math.max(10, Math.round((val / maxVal) * 100)) : 5;
        const lbl = val > 0 ? (showMoney ? fmtShortK(val) : (val + "đơn")) : "0";
        const tip = `${d.label} (${d.short_date}): ${d.orders} đơn${showMoney ? " • " + fmtVND(d.revenue_vnd) : ""}`;
        return `
          <div class="chart-col" title="${escHtml(tip)}">
            <div class="chart-val num">${escHtml(lbl)}</div>
            <div class="chart-bar-track">
              <div class="chart-bar ${val === 0 ? "empty" : ""}" style="height:${pct}%;"></div>
            </div>
          </div>
        `;
      }).join("")}
    </div>
    <div class="chart-lbl-row">
      ${days.map(d => `<div><div class="chart-day">${escHtml(d.label)}</div><div class="chart-date num">${escHtml(d.short_date)}</div></div>`).join("")}
    </div>
  `;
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
  if (plat === "ios") activeOtaPlatform = "ios";
  else if (plat === "android_32bit") activeOtaPlatform = "android_32bit";
  else activeOtaPlatform = "android";
  document.getElementById("otaTabAndroid")?.classList.toggle("active", activeOtaPlatform === "android");
  document.getElementById("otaTabAndroid32")?.classList.toggle("active", activeOtaPlatform === "android_32bit");
  document.getElementById("otaTabIos")?.classList.toggle("active", activeOtaPlatform === "ios");
  renderAdminOtaForm();
}

function renderAdminOtaForm() {
  const s = adminCache.settings || {};
  const pre = activeOtaPlatform === "ios" ? "ios_" : (activeOtaPlatform === "android_32bit" ? "android_32bit_" : "android_");
  const fallbackCode = activeOtaPlatform === "ios" ? "25" : "35";
  document.getElementById("admUpdCode").value = s[pre + "version_code"] || fallbackCode;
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
  applyWebThemeUI(getWebTheme());
  detectVisitorDevice();
  const [infoRes, plansRes] = await Promise.all([fetch("/api/public-info"), fetch("/api/plans")]);
  const info = await infoRes.json();
  const plans = await plansRes.json();

  const shortAndVer = String(info.android_version || "7.1").split(" ")[0];
  const shortAnd32Ver = String(info.android_32bit_version || shortAndVer).split(" ")[0];
  const shortIosVer = String(info.ios_version || "7.0").split(" ")[0];

  const navVer = document.getElementById("navVerBadge");
  if (navVer) navVer.textContent = "v" + shortAndVer;
  const cmpAnd = document.getElementById("cmpAndVer");
  if (cmpAnd) cmpAnd.textContent = "Android v" + shortAndVer + " Pro";
  const cmpIos = document.getElementById("cmpIosVer");
  if (cmpIos) cmpIos.textContent = "iOS Pro v" + shortIosVer;

  const heroBadge = document.getElementById("heroVersionBadge");
  if (heroBadge && info.android_version) {
    heroBadge.textContent = `Android v${shortAndVer} • iOS v${shortIosVer} (TrollStore / JB)`;
  }

  if (info.android_version) {
    const titleEl = document.getElementById("dlAndroidTitle");
    if (titleEl) titleEl.textContent = "Game Mode Pro Android v" + shortAndVer;
  }
  const shizRow = document.getElementById("shizukuRow");
  if (shizRow) shizRow.style.display = info.shizuku_apk_ready ? "flex" : "none";

  if (info.android_changelog) {
    const banner = document.getElementById("webUpdateBanner");
    const verEl = document.getElementById("webUpdateBadgeVer");
    const logEl = document.getElementById("webUpdateChangelog");
    if (banner && verEl && logEl) {
      verEl.textContent = "v" + shortAndVer + " (Code " + (info.android_version_code || "35") + ")";
      logEl.textContent = info.android_changelog;
      banner.style.display = "block";
    }
  }
  if (info.android_apk_ready) {
    const mb = (info.android_apk_size_kb / 1024).toFixed(2);
    document.getElementById("btnDlAndroid").innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg><span>Tải Android 64-bit v${escHtml(shortAndVer)} (${mb} MB)</span>`;
  }
  if (info.android_32bit_apk_ready) {
    const mb32 = (info.android_32bit_apk_size_kb / 1024).toFixed(2);
    document.getElementById("btnDlAndroid32").innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg><span>Tải Android 32-bit v${escHtml(shortAnd32Ver)} (${mb32} MB)</span>`;
  }

  if (info.ios_version) {
    const iosTitle = document.getElementById("dlIosTitle");
    if (iosTitle) iosTitle.textContent = "Game Mode Pro iOS v" + shortIosVer;
  }
  const btnIos = document.getElementById("btnDlIos");
  const iosNote = document.getElementById("dlIosNote");
  const iosPill = document.getElementById("iosStatusPill");
  if (info.ios_tipa_ready && btnIos) {
    const sizeStr = info.ios_tipa_size_kb >= 1024
      ? (info.ios_tipa_size_kb / 1024).toFixed(2) + " MB"
      : Math.round(info.ios_tipa_size_kb) + " KB";
    btnIos.className = "btn btn-sky";
    btnIos.innerHTML = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg><span>Tải iOS v${escHtml(shortIosVer)} (.tipa • ${sizeStr})</span>`;
    if (iosNote && info.ios_changelog) iosNote.textContent = "Cài vĩnh viễn qua TrollStore hoặc máy Jailbreak (iOS 14+). " + info.ios_changelog;
  } else if (btnIos && iosPill) {
    iosPill.className = "pill pill-amber";
    iosPill.textContent = "Đang cập nhật .tipa";
    btnIos.removeAttribute("href");
    btnIos.style.opacity = "0.6";
  }

  const freePlans = plans.filter(p => p.free_first_time);
  const freeNames = freePlans.map(p => p.name.replace(/\s*\(.*?\)/g, ""));
  const statFreeLbl = document.getElementById("statFreeLbl");
  if (statFreeLbl) {
    statFreeLbl.textContent = freeNames.length > 0 ? ("Miễn phí lần đầu: " + freeNames.join(", ")) : "Gói linh hoạt từ 1 ngày đến 1 năm";
  }

  const promoStrip = document.getElementById("freePromoStrip");
  if (promoStrip) {
    if (freePlans.length > 0) {
      const fp = freePlans[0];
      document.getElementById("freePromoTitle").textContent = `Miễn phí lần đầu — ${fp.name} (0đ)`;
      document.getElementById("freePromoSub").textContent = fp.description || "Trải nghiệm trọn vẹn tính năng tối ưu sâu — kích hoạt ngay trong 3 giây";
      const fpBtn = document.getElementById("freePromoBtn");
      fpBtn.onclick = () => submitOrder(fp.id, true, fpBtn);
      promoStrip.style.display = "flex";
    } else {
      promoStrip.style.display = "none";
    }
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
          ${p.free_first_time ? `<button class="btn btn-primary btn-block plan-buy-btn" onclick="submitOrder('${escHtml(p.id)}', true, this)">Nhận Miễn phí lần đầu (0đ)</button>` : ""}
          <button class="btn ${p.free_first_time ? "btn-ghost" : "btn-amber"} btn-block plan-buy-btn" onclick="submitOrder('${escHtml(p.id)}', false, this)">Mua qua VietQR</button>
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

  restorePendingOrderOnBoot();
}

/* ---------------- Persistent Pending Order + iOS QR Save + Anti-Spam Checkout ---------------- */

function getPendingRemainingSeconds() {
  if (!pendingOrder || !pendingOrder.expires_at_ms) return 0;
  return Math.max(0, Math.floor((pendingOrder.expires_at_ms - Date.now()) / 1000));
}

function fmtMMSS(sec) {
  const s = Math.max(0, Number(sec) || 0);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function savePendingOrder(data) {
  if (!data || !data.order_code) return;
  const remSec = Math.max(0, Number(data.expires_in_seconds ?? 600));
  pendingOrder = {
    order_code: data.order_code,
    plan_id: data.plan_id || "",
    plan_name: data.plan_name || data.plan_id || "Gói bản quyền",
    device_id: data.device_id || (document.getElementById("deviceId")?.value.trim() || ""),
    amount_vnd: Number(data.amount_vnd || 0),
    bank_id: data.bank_id || "",
    bank_account: data.bank_account || "",
    bank_owner: data.bank_owner || "",
    qr_url: data.qr_url || `/api/orders/${encodeURIComponent(data.order_code)}/qr`,
    expires_at_ms: Date.now() + remSec * 1000
  };
  try {
    localStorage.setItem(PENDING_ORDER_STORAGE_KEY, JSON.stringify(pendingOrder));
  } catch (e) {}
  updatePendingBarUI();
  startCountdownLoop();
  startPolling(pendingOrder.order_code);
}

function clearPendingOrder() {
  pendingOrder = null;
  activeOrderCode = "";
  activeQrUrl = "";
  try { localStorage.removeItem(PENDING_ORDER_STORAGE_KEY); } catch (e) {}
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
  updatePendingBarUI();
}

function updatePendingBarUI() {
  const bar = document.getElementById("pendingOrderBar");
  if (!bar) return;
  const modalOpen = document.getElementById("payModal")?.classList.contains("open");
  const rem = getPendingRemainingSeconds();
  if (!pendingOrder || rem <= 0 || modalOpen) {
    bar.classList.remove("visible");
    return;
  }
  const codeEl = document.getElementById("pendingBarCode");
  const clockEl = document.getElementById("pendingBarClock");
  const subEl = document.getElementById("pendingBarSub");
  if (codeEl) codeEl.textContent = pendingOrder.order_code;
  if (clockEl) clockEl.textContent = fmtMMSS(rem);
  if (subEl) subEl.textContent = `${pendingOrder.plan_name} • ${fmtVND(pendingOrder.amount_vnd)} — Chạm "Mở lại mã QR" để quét tiếp`;
  bar.classList.add("visible");
}

function startCountdownLoop() {
  if (countdownTimer) clearInterval(countdownTimer);
  const tick = () => {
    if (!pendingOrder) {
      clearInterval(countdownTimer);
      countdownTimer = null;
      return;
    }
    const rem = getPendingRemainingSeconds();
    const formatted = fmtMMSS(rem);
    const modalClock = document.getElementById("countdownClock");
    const barClock = document.getElementById("pendingBarClock");
    if (modalClock) modalClock.textContent = formatted;
    if (barClock) barClock.textContent = formatted;
    if (rem <= 0) {
      clearInterval(countdownTimer);
      countdownTimer = null;
      pollOrderOnce(pendingOrder.order_code);
    }
  };
  tick();
  countdownTimer = setInterval(tick, 1000);
}

function isPayModalShowingQr() {
  const modal = document.getElementById("payModal");
  const qrArea = document.getElementById("modalQrArea");
  return !!(modal && modal.classList.contains("open") && qrArea && qrArea.style.display !== "none" && pendingOrder);
}

function onPayBackdropClick() {
  if (isPayModalShowingQr()) {
    const box = document.getElementById("payModalBox");
    if (box) {
      box.classList.remove("nudge");
      void box.offsetWidth;
      box.classList.add("nudge");
    }
    showToast("Bấm nút ✕ hoặc 'Thu gọn' để ẩn cửa sổ — đơn vẫn được giữ nguyên!");
    return;
  }
  closeModal();
}

function openModal(title, bodyHtml, qrData, keyCode, conflictHtml = "") {
  document.getElementById("modalTitle").textContent = title;
  document.getElementById("modalBody").innerHTML = bodyHtml;
  const qrArea = document.getElementById("modalQrArea");
  const keyArea = document.getElementById("modalKeyArea");
  const conflictArea = document.getElementById("modalConflictArea");

  if (conflictArea) {
    if (conflictHtml) {
      conflictArea.innerHTML = conflictHtml;
      conflictArea.style.display = "block";
    } else {
      conflictArea.innerHTML = "";
      conflictArea.style.display = "none";
    }
  }

  if (qrData && qrData.bank_account) {
    activeOrderCode = qrData.order_code;
    activeOrderBankAcc = qrData.bank_account;
    activeQrUrl = qrData.qr_url || `/api/orders/${encodeURIComponent(qrData.order_code)}/qr`;

    const qrWrap = document.getElementById("modalQrWrap");
    const qrImg = document.getElementById("modalQrImg");
    const qrLoader = document.getElementById("modalQrLoader");
    if (qrWrap && qrImg) {
      qrWrap.classList.add("loading");
      if (qrLoader) qrLoader.innerHTML = '<span class="qr-spinner"></span><span>Đang tải mã VietQR...</span>';
      qrImg.onload = () => {
        qrWrap.classList.remove("loading");
        prefetchActiveQrPng(activeOrderCode, activeQrUrl);
      };
      qrImg.onerror = () => {
        if (qrLoader) {
          qrLoader.innerHTML = `<span style="color:#dc2626;">Không tải được ảnh QR</span><button class="btn btn-amber btn-xs" onclick="reloadModalQrImg()">Tải lại ảnh</button>`;
        }
      };
      qrImg.src = activeQrUrl;
      if (qrImg.complete && qrImg.naturalWidth > 0) {
        qrWrap.classList.remove("loading");
        prefetchActiveQrPng(activeOrderCode, activeQrUrl);
      }
    }

    document.getElementById("modalQrInfo").innerHTML = `
      <div>Ngân hàng: <b>${escHtml(qrData.bank_id)}</b></div>
      <div>Số tài khoản: <b class="mono">${escHtml(qrData.bank_account)}</b></div>
      <div>Chủ tài khoản: <b>${escHtml(qrData.bank_owner || "—")}</b></div>
      <div>Số tiền: <b class="num" style="color:var(--accent-bright);">${fmtVND(qrData.amount_vnd)}</b></div>
      <div>Nội dung CK (bắt buộc đúng): <b class="mono" style="color:#fbbf24;font-size:15px;">${escHtml(qrData.order_code)}</b></div>
    `;

    const saveBtn = document.getElementById("btnSaveQr");
    const hintEl = document.getElementById("iosQrHint");
    if (isIosDevice()) {
      if (saveBtn) saveBtn.textContent = "Lưu ảnh mã QR vào Thư viện ảnh";
      if (hintEl) hintEl.innerHTML = "<b>Mẹo iPhone:</b> Bấm nút trên rồi chọn <b>Lưu hình ảnh</b>, hoặc <b>nhấn giữ trực tiếp</b> lên mã QR phía trên để lưu vào Thư viện ảnh.";
    } else {
      if (saveBtn) saveBtn.textContent = "Tải ảnh mã QR (.PNG) về máy";
      if (hintEl) hintEl.innerHTML = "Mở App Ngân hàng → chọn <b>Quét mã QR</b> → chọn <b>ảnh từ thư viện</b> để thanh toán nhanh.";
    }

    qrArea.style.display = "block";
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
  updatePendingBarUI();
}

function reloadModalQrImg() {
  const qrWrap = document.getElementById("modalQrWrap");
  const qrImg = document.getElementById("modalQrImg");
  const qrLoader = document.getElementById("modalQrLoader");
  if (!qrImg || !activeQrUrl) return;
  if (qrWrap) qrWrap.classList.add("loading");
  if (qrLoader) qrLoader.innerHTML = '<span class="qr-spinner"></span><span>Đang tải lại mã QR...</span>';
  qrImg.src = activeQrUrl + (activeQrUrl.includes("?") ? "&" : "?") + "t=" + Date.now();
}

function rasterizeSvgBlobToPng(svgBlob) {
  return new Promise((resolve, reject) => {
    const objUrl = URL.createObjectURL(svgBlob);
    const img = new Image();
    img.onload = () => {
      try {
        const w = Math.max(img.naturalWidth || 540, 540) * 2;
        const h = Math.max(img.naturalHeight || 640, 640) * 2;
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, w, h);
        ctx.drawImage(img, 0, 0, w, h);
        URL.revokeObjectURL(objUrl);
        canvas.toBlob(pngBlob => {
          if (pngBlob) resolve(pngBlob);
          else reject(new Error("Canvas export failed"));
        }, "image/png");
      } catch (err) {
        URL.revokeObjectURL(objUrl);
        reject(err);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(objUrl);
      reject(new Error("SVG load failed"));
    };
    img.src = objUrl;
  });
}

async function prefetchActiveQrPng(orderCode, qrUrl) {
  if (!orderCode || !qrUrl) return;
  if (activeQrPngCode === orderCode && activeQrPngBlob) return;
  try {
    const res = await fetch(qrUrl);
    if (!res.ok) return;
    let blob = await res.blob();
    if (!blob.type || blob.type.includes("svg")) {
      blob = await rasterizeSvgBlobToPng(blob);
    }
    if (activeOrderCode === orderCode) {
      activeQrPngBlob = blob;
      activeQrPngCode = orderCode;
    }
  } catch (e) {}
}

async function saveActiveQrImage() {
  if (!activeQrUrl || isSavingQr) return;

  // Fast-path for iOS Safari: invoke navigator.share() synchronously inside user gesture using pre-cached PNG!
  if (isIosDevice() && navigator.share && activeQrPngBlob && activeQrPngCode === activeOrderCode) {
    const ext = activeQrPngBlob.type.includes("jpeg") ? "jpg" : "png";
    const file = new File([activeQrPngBlob], `VietQR-${activeOrderCode || "GameModePro"}.${ext}`, {
      type: activeQrPngBlob.type || "image/png"
    });
    const canShareFiles = !navigator.canShare || navigator.canShare({ files: [file] });
    if (canShareFiles) {
      isSavingQr = true;
      try {
        await navigator.share({
          files: [file],
          title: `Mã VietQR ${activeOrderCode || ""}`.trim()
        });
        showToast("Chọn 'Lưu hình ảnh' để lưu mã QR vào Thư viện ảnh!");
        return;
      } catch (shareErr) {
        if (shareErr && shareErr.name === "AbortError") return;
      } finally {
        isSavingQr = false;
      }
    }
  }

  isSavingQr = true;
  const btn = document.getElementById("btnSaveQr");
  const oldHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="btn-spin"></span><span>Đang chuẩn bị ảnh PNG...</span>';
  }

  try {
    let blob = (activeQrPngBlob && activeQrPngCode === activeOrderCode) ? activeQrPngBlob : null;
    if (!blob) {
      const res = await fetch(activeQrUrl);
      if (!res.ok) throw new Error("HTTP " + res.status);
      blob = await res.blob();
      // Ensure 100% real raster PNG (never SVG, so iOS Photos & banking apps always accept it!)
      if (!blob.type || blob.type.includes("svg")) {
        blob = await rasterizeSvgBlobToPng(blob);
      }
      activeQrPngBlob = blob;
      activeQrPngCode = activeOrderCode;
    }

    const ext = blob.type.includes("jpeg") ? "jpg" : "png";
    const fileName = `VietQR-${activeOrderCode || "GameModePro"}.${ext}`;
    const file = new File([blob], fileName, { type: blob.type || "image/png" });

    // iOS Safari / Mobile: open native Share Sheet so 1 tap on "Lưu hình ảnh" saves straight into Photos!
    if (isIosDevice() && navigator.share) {
      const canShareFiles = !navigator.canShare || navigator.canShare({ files: [file] });
      if (canShareFiles) {
        try {
          await navigator.share({
            files: [file],
            title: `Mã VietQR ${activeOrderCode || ""}`.trim()
          });
          showToast("Chọn 'Lưu hình ảnh' trong bảng chia sẻ để lưu vào Thư viện ảnh!");
          return;
        } catch (shareErr) {
          if (shareErr && shareErr.name === "AbortError") return;
        }
      }
      // Fallback on older iOS in-app webviews (NEVER redirect away to img.vietqr.io!)
      showToast("Nhấn giữ trực tiếp vào ảnh QR phía trên → chọn 'Lưu vào Ảnh'!");
      return;
    }

    // Desktop & Android Chrome: clean same-origin PNG blob download
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = fileName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 10000);
    showToast("Đã tải ảnh mã QR! Mở app ngân hàng chọn quét từ ảnh.");
  } catch (e) {
    if (isIosDevice()) {
      showToast("Nhấn giữ trực tiếp vào ảnh mã QR phía trên → chọn 'Lưu vào Ảnh'!", true);
    } else {
      window.location.href = activeQrUrl + (activeQrUrl.includes("?") ? "&" : "?") + "download=1";
    }
  } finally {
    isSavingQr = false;
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = oldHtml || (isIosDevice() ? "Lưu ảnh mã QR vào Thư viện ảnh" : "Tải ảnh mã QR (.PNG) về máy");
    }
  }
}

function closeModal() {
  const wasQr = isPayModalShowingQr();
  document.getElementById("payModal").classList.remove("open");
  if (pendingOrder && getPendingRemainingSeconds() > 0) {
    updatePendingBarUI();
    if (wasQr) {
      showToast(`Đã thu gọn đơn ${pendingOrder.order_code} — bấm "Mở lại mã QR" trên thanh vàng bất cứ lúc nào!`);
    }
  } else {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
    updatePendingBarUI();
  }
}

function reopenPendingOrderModal(showReuseToast = false) {
  if (!pendingOrder || getPendingRemainingSeconds() <= 0) {
    clearPendingOrder();
    return showToast("Đơn thanh toán trước đã hết hạn, vui lòng tạo đơn mới!", true);
  }
  const rem = getPendingRemainingSeconds();
  const data = { ...pendingOrder, expires_in_seconds: rem };
  const lookupEl = document.getElementById("lookupCode");
  if (lookupEl) lookupEl.value = data.order_code;
  openModal(
    "Quét mã VietQR để thanh toán",
    `Đơn hàng <b class="mono">${escHtml(data.order_code)}</b> • Gói: <b>${escHtml(data.plan_name)}</b>`,
    data, ""
  );
  startCountdownLoop();
  startPolling(data.order_code);
  if (showReuseToast) {
    showToast(`Đã mở lại đơn ${data.order_code} đang chờ thanh toán!`);
  }
}

async function reopenOrderByCode(orderCode) {
  if (!orderCode) return;
  try {
    const res = await fetch("/api/orders/" + encodeURIComponent(orderCode));
    const d = await res.json();
    if (!res.ok) return showToast(d.detail || "Không tìm thấy đơn hàng!", true);
    if (d.status === "approved" && d.key_code) {
      clearPendingOrder();
      openModal(
        "Thanh toán thành công — Đã cấp Key",
        `Mã đơn: <b class="mono">${escHtml(d.order_code)}</b> • Gói: <b>${escHtml(d.plan_name)}</b><br/>Sao chép Key bên dưới dán vào app để kích hoạt:`,
        null, d.key_code
      );
      return;
    }
    if (d.status !== "pending" || (d.expires_in_seconds || 0) <= 0) {
      return showToast(`Đơn ${d.order_code} đã ${d.status === "expired" ? "hết hạn 10 phút" : "bị hủy"}.`, true);
    }
    savePendingOrder(d);
    reopenPendingOrderModal(true);
  } catch (e) {
    showToast("Lỗi kết nối máy chủ, thử lại sau vài giây!", true);
  }
}

async function restorePendingOrderOnBoot() {
  let saved = null;
  try {
    const raw = localStorage.getItem(PENDING_ORDER_STORAGE_KEY);
    if (raw) saved = JSON.parse(raw);
  } catch (e) {}
  if (!saved || !saved.order_code) return;

  try {
    const res = await fetch("/api/orders/" + encodeURIComponent(saved.order_code));
    if (!res.ok) return clearPendingOrder();
    const d = await res.json();
    if (d.status === "approved" && d.key_code) {
      clearPendingOrder();
      openModal(
        "Thanh toán thành công — Đã cấp Key",
        `Đơn <b class="mono">${escHtml(d.order_code)}</b> (${escHtml(d.plan_name)}) đã được duyệt tự động!<br/>Sao chép Key bên dưới dán vào app:`,
        null, d.key_code
      );
      if (userToken) loadAccountData();
    } else if (d.status === "pending" && (d.expires_in_seconds || 0) > 5) {
      savePendingOrder(d);
    } else {
      clearPendingOrder();
    }
  } catch (e) {
    // Keep saved bar if still within local timer during transient offline blip
    if (saved.expires_at_ms && saved.expires_at_ms > Date.now() + 5000) {
      pendingOrder = saved;
      updatePendingBarUI();
      startCountdownLoop();
    } else {
      clearPendingOrder();
    }
  }
}

async function cancelCurrentOrder() {
  const codeToCancel = activeOrderCode || (pendingOrder ? pendingOrder.order_code : "");
  if (!codeToCancel) return closeModal();
  try {
    await fetch("/api/orders/" + encodeURIComponent(codeToCancel) + "/cancel", { method: "POST" });
  } catch (e) {}
  clearPendingOrder();
  document.getElementById("payModal").classList.remove("open");
  showToast("Đã hủy đơn " + codeToCancel);
  if (userToken) loadAccountData();
}

async function cancelPendingOrderFromBar() {
  if (!pendingOrder) return;
  const code = pendingOrder.order_code;
  try {
    await fetch("/api/orders/" + encodeURIComponent(code) + "/cancel", { method: "POST" });
  } catch (e) {}
  clearPendingOrder();
  showToast("Đã hủy đơn " + code);
  if (userToken) loadAccountData();
}

function showPendingConflictModal(existingOrder, targetPlanId) {
  savePendingOrder(existingOrder);
  const rem = fmtMMSS(getPendingRemainingSeconds());
  const html = `
    <div style="background:var(--inset);border:1px solid rgba(245,158,11,0.4);border-radius:12px;padding:12px;font-size:13px;line-height:1.6;margin-bottom:12px;">
      <div>Đơn đang chờ: <b class="mono" style="color:#fbbf24;">${escHtml(existingOrder.order_code)}</b></div>
      <div>Gói: <b>${escHtml(existingOrder.plan_name)}</b> • Số tiền: <b class="num">${fmtVND(existingOrder.amount_vnd)}</b></div>
      <div>Thời gian giữ đơn còn lại: <b class="mono" style="color:#fbbf24;">${rem}</b></div>
    </div>
    <div style="display:flex;flex-direction:column;gap:8px;">
      <button class="btn btn-amber btn-block" onclick="reopenPendingOrderModal()">Mở lại mã QR đơn cũ (${escHtml(existingOrder.order_code)})</button>
      <button class="btn btn-ghost btn-block" onclick="submitOrder('${escHtml(targetPlanId)}', false, this, true)">Hủy đơn cũ &amp; Tạo đơn cho gói mới</button>
    </div>
  `;
  openModal(
    "Bạn đang có đơn chờ thanh toán",
    "Thiết bị này hiện đang có một đơn VietQR chưa hoàn tất. Bạn muốn tiếp tục thanh toán đơn cũ hay hủy để đổi sang gói mới?",
    null, "", html
  );
}

function setPlanButtonsBusy(busy, activeBtn = null, loadingText = "Đang tạo mã QR...") {
  document.querySelectorAll("#plansGrid .plan-buy-btn").forEach(b => {
    b.disabled = busy;
    if (!busy && b.dataset.origHtml) {
      b.innerHTML = b.dataset.origHtml;
      delete b.dataset.origHtml;
    }
  });
  if (busy && activeBtn) {
    if (!activeBtn.dataset.origHtml) activeBtn.dataset.origHtml = activeBtn.innerHTML;
    activeBtn.innerHTML = `<span class="btn-spin"></span><span>${escHtml(loadingText)}</span>`;
  }
}

async function submitOrder(planId, isFree, triggerBtn = null, replacePending = false) {
  if (isSubmittingOrder) return;

  const device_id = document.getElementById("deviceId").value.trim();
  const customer_name = (document.getElementById("custName")?.value || "").trim() || (currentUser?.display_name || "Khách hàng");
  const customer_contact = (document.getElementById("custContact")?.value || "").trim() || (currentUser?.contact || "");
  if (!device_id || device_id.length < 6) {
    openDevicePromptModal(planId, isFree, triggerBtn);
    return;
  }

  // Instant 0ms local reopen if user already has an active pending order for this device!
  if (!isFree && !replacePending && pendingOrder && getPendingRemainingSeconds() > 30 &&
      (pendingOrder.device_id || "").toUpperCase() === device_id.toUpperCase()) {
    if (pendingOrder.plan_id === planId) {
      reopenPendingOrderModal(true);
      return;
    }
    showPendingConflictModal(pendingOrder, planId);
    return;
  }

  const nowMs = Date.now();
  if (!replacePending && nowMs - lastOrderSubmitAt < 1200) return;
  lastOrderSubmitAt = nowMs;

  isSubmittingOrder = true;
  const isModalBtn = triggerBtn && !triggerBtn.closest("#plansGrid");
  const modalBtnOrig = isModalBtn ? triggerBtn.innerHTML : "";
  setPlanButtonsBusy(true, isModalBtn ? null : triggerBtn, isFree ? "Đang cấp Key 0đ..." : "Đang tạo mã QR...");
  if (isModalBtn) {
    triggerBtn.disabled = true;
    triggerBtn.innerHTML = '<span class="btn-spin"></span><span>Đang tạo đơn mới...</span>';
  }

  try {
    const headers = { "Content-Type": "application/json" };
    if (userToken) headers["Authorization"] = "Bearer " + userToken;
    const res = await fetch("/api/orders", {
      method: "POST", headers,
      body: JSON.stringify({
        plan_id: planId,
        device_id,
        customer_name,
        customer_contact,
        is_free_trial: isFree,
        replace_pending: !!replacePending
      })
    });
    const data = await res.json().catch(() => ({}));

    if (res.status === 409 && data.pending_order) {
      showPendingConflictModal(data.pending_order, planId);
      return;
    }
    if (!res.ok) {
      showToast(data.detail || "Có lỗi xảy ra, thử lại sau vài giây!", true);
      return;
    }

    if (data.status === "approved" && data.key_code) {
      openModal(
        "Nhận Key miễn phí thành công",
        `Gói: <b>${escHtml(data.plan_name)}</b> • Thiết bị: <b class="mono">${escHtml(device_id)}</b><br/>Sao chép Key bên dưới và dán vào App Game Mode Pro:`,
        null, data.key_code
      );
    } else {
      savePendingOrder(data);
      const lookupEl = document.getElementById("lookupCode");
      if (lookupEl) lookupEl.value = data.order_code;
      openModal(
        "Quét mã VietQR để thanh toán",
        `Đơn hàng <b class="mono">${escHtml(data.order_code)}</b> • Gói: <b>${escHtml(data.plan_name)}</b>`,
        data, ""
      );
      if (data.reused) {
        showToast(`Đã mở lại đơn ${data.order_code} đang chờ thanh toán!`);
      }
    }
  } catch (e) {
    showToast("Mạng đang chậm hoặc không kết nối được máy chủ, thử lại nhé!", true);
  } finally {
    setTimeout(() => {
      isSubmittingOrder = false;
      setPlanButtonsBusy(false);
      if (isModalBtn && triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.innerHTML = modalBtnOrig;
      }
    }, 900);
  }
}

async function pollOrderOnce(code) {
  if (!code) return;
  try {
    const res = await fetch("/api/orders/" + encodeURIComponent(code));
    if (!res.ok) return;
    const d = await res.json();
    const modalOpen = document.getElementById("payModal")?.classList.contains("open");
    if (d.status === "approved" && d.key_code) {
      clearPendingOrder();
      openModal(
        "Thanh toán thành công — Đã cấp Key",
        `Mã đơn: <b class="mono">${escHtml(d.order_code)}</b> • Gói: <b>${escHtml(d.plan_name)}</b><br/>Sao chép Key bên dưới dán vào app để kích hoạt:`,
        null, d.key_code
      );
      if (userToken) loadAccountData();
    } else if (d.status === "expired") {
      clearPendingOrder();
      if (modalOpen) {
        openModal("Đơn hàng đã tự động hủy", `Đơn <b class="mono">${escHtml(d.order_code)}</b> đã quá 10 phút chưa thanh toán.`, null, "");
      } else {
        showToast(`Đơn ${d.order_code} đã hết hạn 10 phút chưa thanh toán.`, true);
      }
      if (userToken) loadAccountData();
    } else if (d.status === "cancelled" || d.status === "rejected") {
      clearPendingOrder();
      if (modalOpen) {
        openModal("Đơn hàng đã hủy", `Mã đơn <b class="mono">${escHtml(d.order_code)}</b> đã bị hủy.`, null, "");
      }
      if (userToken) loadAccountData();
    }
  } catch (e) {}
}

function startPolling(code) {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => pollOrderOnce(code), 2500);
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
                  : (o.status === "pending" ? `<button class="btn btn-amber btn-xs" onclick="closeLookupModal();reopenOrderByCode('${escHtml(o.order_code)}')">Mở lại QR</button>` : "—")}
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
