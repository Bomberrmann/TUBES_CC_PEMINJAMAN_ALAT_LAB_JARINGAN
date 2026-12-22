/**
 * NetLab Inventory — Bauhaus Vanilla JS (fetch) Frontend Client
 */

(() => {
  "use strict";

  const state = {
    apiBase: typeof window.API_BASE_URL === "string" ? window.API_BASE_URL.replace(/\/$/, "") : "",
    activeTab: "items",
    items: [],
    loans: [],
    loanStatusFilter: "all",
    pendingConfirm: null,
  };

  const els = {
    healthDot: document.getElementById("healthDot"),
    healthText: document.getElementById("healthText"),
    containerPill: document.getElementById("containerPill"),
    lastContainerId: document.getElementById("lastContainerId"),
    detectedApiBase: document.getElementById("detectedApiBase"),

    kpiTotalItems: document.getElementById("kpiTotalItems"),
    kpiTotalUnits: document.getElementById("kpiTotalUnits"),
    kpiAvailableUnits: document.getElementById("kpiAvailableUnits"),
    kpiActiveLoans: document.getElementById("kpiActiveLoans"),
    kpiBorrowedUnits: document.getElementById("kpiBorrowedUnits"),
    tabCountItems: document.getElementById("tabCountItems"),
    tabCountLoans: document.getElementById("tabCountLoans"),

    itemsContainer: document.getElementById("itemsContainer"),
    itemSearch: document.getElementById("itemSearch"),
    itemCategoryFilter: document.getElementById("itemCategoryFilter"),
    itemAvailabilityFilter: document.getElementById("itemAvailabilityFilter"),

    loansTableBody: document.getElementById("loansTableBody"),
    loanSearch: document.getElementById("loanSearch"),

    lbProbeCount: document.getElementById("lbProbeCount"),
    btnRunLbTest: document.getElementById("btnRunLbTest"),
    lbSummary: document.getElementById("lbSummary"),
    lbLogBody: document.getElementById("lbLogBody"),

    btnRefreshAll: document.getElementById("btnRefreshAll"),
    btnOpenAddItem: document.getElementById("btnOpenAddItem"),
    btnOpenBorrow: document.getElementById("btnOpenBorrow"),

    itemModal: document.getElementById("itemModal"),
    itemModalTitle: document.getElementById("itemModalTitle"),
    itemForm: document.getElementById("itemForm"),
    itemIdField: document.getElementById("itemIdField"),
    itemNameField: document.getElementById("itemNameField"),
    itemCodeField: document.getElementById("itemCodeField"),
    itemCategoryField: document.getElementById("itemCategoryField"),
    itemStockField: document.getElementById("itemStockField"),
    itemConditionField: document.getElementById("itemConditionField"),
    itemLocationField: document.getElementById("itemLocationField"),
    itemDescField: document.getElementById("itemDescField"),
    itemSubmitBtn: document.getElementById("itemSubmitBtn"),

    borrowModal: document.getElementById("borrowModal"),
    borrowForm: document.getElementById("borrowForm"),
    borrowItemSelect: document.getElementById("borrowItemSelect"),
    borrowStockHint: document.getElementById("borrowStockHint"),
    borrowerNameField: document.getElementById("borrowerNameField"),
    borrowerNimField: document.getElementById("borrowerNimField"),
    borrowClassField: document.getElementById("borrowClassField"),
    borrowQtyField: document.getElementById("borrowQtyField"),
    borrowNotesField: document.getElementById("borrowNotesField"),
    borrowSubmitBtn: document.getElementById("borrowSubmitBtn"),

    returnModal: document.getElementById("returnModal"),
    returnForm: document.getElementById("returnForm"),
    returnLoanIdField: document.getElementById("returnLoanIdField"),
    returnSummaryBox: document.getElementById("returnSummaryBox"),
    returnConditionField: document.getElementById("returnConditionField"),
    returnNotesField: document.getElementById("returnNotesField"),
    returnSubmitBtn: document.getElementById("returnSubmitBtn"),

    confirmModal: document.getElementById("confirmModal"),
    confirmModalTitle: document.getElementById("confirmModalTitle"),
    confirmMessage: document.getElementById("confirmMessage"),
    confirmActionBtn: document.getElementById("confirmActionBtn"),

    toastStack: document.getElementById("toastStack"),
  };

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDateTime(iso) {
    if (!iso) return "-";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("id-ID", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function showToast(message, type = "info", containerId = "") {
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.innerHTML = `
      <div>
        <div>${escapeHtml(message)}</div>
        ${containerId ? `<span class="toast-meta">Node: ${escapeHtml(containerId)}</span>` : ""}
      </div>
      <button type="button" class="icon-btn" aria-label="Tutup">&times;</button>
    `;
    const dismiss = () => {
      if (toast.parentNode) toast.remove();
    };
    toast.querySelector("button").addEventListener("click", dismiss);
    els.toastStack.appendChild(toast);
    window.setTimeout(dismiss, 4200);
  }

  function updateContainerBadge(handledBy) {
    if (!handledBy) return;
    els.lastContainerId.textContent = handledBy;
    els.containerPill.classList.remove("pulse");
    void els.containerPill.offsetWidth;
    els.containerPill.classList.add("pulse");
    window.setTimeout(() => els.containerPill.classList.remove("pulse"), 450);
  }

  function openModal(modalEl) {
    modalEl.hidden = false;
  }

  function closeModal(modalEl) {
    modalEl.hidden = true;
  }

  async function detectApiBase() {
    if (state.apiBase) {
      els.detectedApiBase.textContent = state.apiBase;
      return;
    }
    for (const prefix of ["", "/api"]) {
      try {
        const res = await fetch(`${prefix}/health`, {
          headers: { Accept: "application/json" },
          cache: "no-store",
        });
        const contentType = res.headers.get("content-type") || "";
        if (res.ok && contentType.includes("application/json")) {
          state.apiBase = prefix;
          els.detectedApiBase.textContent = prefix || "/";
          return;
        }
      } catch (_err) {
        // next
      }
    }
    els.detectedApiBase.textContent = "/";
  }

  async function apiRequest(path, options = {}) {
    const url = `${state.apiBase}${path}`;
    const headers = {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    };

    const started = performance.now();
    const res = await fetch(url, {
      ...options,
      headers,
      cache: "no-store",
    });
    const latencyMs = Math.round((performance.now() - started) * 10) / 10;

    const headerHandledBy =
      res.headers.get("X-Handled-By") ||
      res.headers.get("X-Container-Id") ||
      res.headers.get("X-Backend-Container") ||
      "";

    let data = null;
    const text = await res.text();
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_err) {
        data = { message: text };
      }
    }

    const containerId = (data && data.container_id) || headerHandledBy;
    if (containerId) {
      updateContainerBadge(headerHandledBy || containerId);
    }

    if (!res.ok) {
      const msg = (data && data.message) || `Error HTTP ${res.status}.`;
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      err.containerId = containerId;
      throw err;
    }

    return {
      data,
      status: res.status,
      handledBy: headerHandledBy || containerId || "-",
      containerId: containerId || "-",
      latencyMs,
    };
  }

  async function checkHealth() {
    try {
      const res = await apiRequest("/health");
      els.healthDot.className = "status-dot online";
      els.healthText.textContent = "Online";
      return res;
    } catch (_err) {
      els.healthDot.className = "status-dot offline";
      els.healthText.textContent = "Offline";
      return null;
    }
  }

  async function loadSummary() {
    try {
      const { data } = await apiRequest("/info");
      const s = data.summary || {};
      els.kpiTotalItems.textContent = s.total_items ?? 0;
      els.kpiTotalUnits.textContent = s.total_units ?? 0;
      els.kpiAvailableUnits.textContent = s.available_units ?? 0;
      els.kpiActiveLoans.textContent = s.active_loans ?? 0;
      els.kpiBorrowedUnits.textContent = s.borrowed_units ?? 0;
    } catch (_err) {
      // ignore
    }
  }

  async function loadItems() {
    const params = new URLSearchParams();
    const search = els.itemSearch.value.trim();
    const category = els.itemCategoryFilter.value;
    const availability = els.itemAvailabilityFilter.value;

    if (search) params.set("search", search);
    if (category && category !== "all") params.set("category", category);
    if (availability && availability !== "all") params.set("availability", availability);

    const qs = params.toString() ? `?${params.toString()}` : "";
    try {
      const { data } = await apiRequest(`/items${qs}`);
      state.items = Array.isArray(data.data) ? data.data : [];
      els.tabCountItems.textContent = state.items.length;
      renderItems();
    } catch (err) {
      els.itemsContainer.innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`;
      showToast(err.message, "error");
    }
  }

  async function loadLoans() {
    const params = new URLSearchParams();
    const search = els.loanSearch.value.trim();
    if (state.loanStatusFilter !== "all") {
      params.set("status", state.loanStatusFilter);
    }
    if (search) params.set("search", search);

    const qs = params.toString() ? `?${params.toString()}` : "";
    try {
      const { data } = await apiRequest(`/loans${qs}`);
      state.loans = Array.isArray(data.data) ? data.data : [];
      els.tabCountLoans.textContent = state.loans.length;
      renderLoans();
    } catch (err) {
      els.loansTableBody.innerHTML = `<tr><td colspan="8" class="empty-cell">${escapeHtml(err.message)}</td></tr>`;
      showToast(err.message, "error");
    }
  }

  async function refreshAll(silent = true) {
    await Promise.all([checkHealth(), loadSummary(), loadItems(), loadLoans()]);
    if (!silent) {
      showToast("Data diperbarui.", "info", els.lastContainerId.textContent);
    }
  }

  function getItemImage(item) {
    const name = String(item.name || "").toLowerCase();
    const cat = String(item.category || "").toLowerCase();

    if (name.includes("mikrotik") || name.includes("router") || cat === "router") {
      return "assets/mikrotik.png";
    }
    if (name.includes("switch") || cat === "switch") {
      return "assets/switch.png";
    }
    if (name.includes("crimping") || name.includes("tang") || cat === "crimping tool") {
      return "assets/crimping-tool.png";
    }
    if (name.includes("tester") || cat === "cable tester") {
      return "assets/lan-tester.png";
    }
    if (name.includes("access point") || name.includes("ap") || name.includes("wifi") || cat === "access point") {
      return "assets/access-point.png";
    }
    if (name.includes("console") || name.includes("kabel") || cat.includes("kabel")) {
      return "assets/kabel-console.png";
    }
    return "assets/mikrotik.png";
  }

  function renderItems() {
    if (!state.items.length) {
      els.itemsContainer.innerHTML = `<div class="empty-state">Tidak ada alat ditemukan.</div>`;
      return;
    }

    const bands = ["band-blue", "band-yellow", "band-red"];

    els.itemsContainer.innerHTML = state.items
      .map((item, idx) => {
        const pct = item.total_stock > 0 ? Math.round((item.available_stock / item.total_stock) * 100) : 0;
        const fillClass = item.available_stock === 0 ? "empty" : pct <= 35 ? "low" : "";
        const statusTag =
          item.available_stock > 0
            ? `<span class="tag tag-ok">Tersedia</span>`
            : `<span class="tag tag-empty">Habis</span>`;
        const bandClass = item.available_stock === 0 ? "band-red" : bands[idx % bands.length];
        const imgSrc = getItemImage(item);

        return `
          <article class="item-card" data-item-id="${item.id}">
            <div class="item-band ${bandClass}">
              <span class="item-code">${escapeHtml(item.code)}</span>
              <span class="item-code">${escapeHtml(item.category)}</span>
            </div>

            <div class="item-media">
              <img src="${imgSrc}" alt="${escapeHtml(item.name)}" loading="lazy" />
            </div>

            <div class="item-body">
              <div class="item-head">
                <h3 class="item-title">${escapeHtml(item.name)}</h3>
                ${statusTag}
              </div>

              <p class="item-desc">${escapeHtml(item.description || "Alat praktikum jaringan.")}</p>

              <div class="item-meta">
                <span class="tag">${escapeHtml(item.location)}</span>
                <span class="tag ${item.condition === "Baik" ? "" : "tag-warn"}">${escapeHtml(item.condition)}</span>
              </div>

              <div class="stock-box">
                <div class="stock-row">
                  <span class="stock-numbers"><strong>${item.available_stock}</strong> / ${item.total_stock}</span>
                  <span>${item.borrowed_stock} dipinjam</span>
                </div>
                <div class="stock-bar">
                  <div class="stock-fill ${fillClass}" style="width: ${pct}%"></div>
                </div>
              </div>

              <div class="item-actions">
                <button
                  type="button"
                  class="btn btn-blue btn-sm btn-borrow"
                  data-action="borrow-item"
                  data-id="${item.id}"
                  ${item.available_stock <= 0 ? "disabled" : ""}
                >
                  ${item.available_stock > 0 ? "Pinjam" : "Habis"}
                </button>
                <button type="button" class="btn btn-outline btn-sm" data-action="edit-item" data-id="${item.id}">
                  Edit
                </button>
                <button type="button" class="btn btn-red btn-sm" data-action="delete-item" data-id="${item.id}">
                  Hapus
                </button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderLoans() {
    if (!state.loans.length) {
      els.loansTableBody.innerHTML = `<tr><td colspan="8" class="empty-cell">Belum ada transaksi.</td></tr>`;
      return;
    }

    els.loansTableBody.innerHTML = state.loans
      .map((loan) => {
        const isActive = loan.status === "Dipinjam";
        const statusBadge = isActive
          ? `<span class="badge badge-yellow">Dipinjam</span>`
          : `<span class="badge badge-green">Kembali</span>`;
        const returnInfo = loan.returned_at
          ? `<div class="cell-sub">Kembali: ${escapeHtml(formatDateTime(loan.returned_at))} (${escapeHtml(loan.return_condition || "Baik")})</div>`
          : "";
        const notesLine = loan.notes ? `<div class="cell-sub">${escapeHtml(loan.notes)}</div>` : "";
        const actionBtn = isActive
          ? `<button type="button" class="btn btn-blue btn-sm" data-action="return-loan" data-id="${loan.id}">Kembalikan</button>`
          : `<button type="button" class="btn btn-red btn-sm" data-action="delete-loan" data-id="${loan.id}">Hapus</button>`;

        return `
          <tr>
            <td><code>#${loan.id}</code></td>
            <td>
              <div class="cell-main">${escapeHtml(loan.item_name)}</div>
              <div class="cell-sub"><code>${escapeHtml(loan.item_code)}</code></div>
            </td>
            <td>
              <div class="cell-main">${escapeHtml(loan.borrower_name)}</div>
              <div class="cell-sub"><code>${escapeHtml(loan.borrower_nim)}</code></div>
            </td>
            <td>
              <div>${escapeHtml(loan.lab_class || "-")}</div>
              ${notesLine}
            </td>
            <td><strong>${loan.quantity}</strong></td>
            <td>
              <div class="cell-main">${escapeHtml(formatDateTime(loan.borrowed_at))}</div>
              ${returnInfo}
            </td>
            <td>${statusBadge}</td>
            <td class="text-right">${actionBtn}</td>
          </tr>
        `;
      })
      .join("");
  }

  function openItemModal(item = null) {
    els.itemForm.reset();
    if (item) {
      els.itemModalTitle.textContent = `Edit ${item.name}`;
      els.itemSubmitBtn.textContent = "Simpan";
      els.itemIdField.value = String(item.id);
      els.itemNameField.value = item.name;
      els.itemCodeField.value = item.code;
      els.itemCategoryField.value = item.category;
      els.itemStockField.value = String(item.total_stock);
      els.itemConditionField.value = item.condition;
      els.itemLocationField.value = item.location;
      els.itemDescField.value = item.description || "";
    } else {
      els.itemModalTitle.textContent = "Tambah Alat";
      els.itemSubmitBtn.textContent = "Tambah";
      els.itemIdField.value = "";
      els.itemLocationField.value = "Rak A1";
      els.itemStockField.value = "5";
    }
    openModal(els.itemModal);
    els.itemNameField.focus();
  }

  async function openBorrowModal(preselectedItemId = null) {
    let catalog = state.items;
    try {
      const { data } = await apiRequest("/items");
      if (Array.isArray(data.data)) catalog = data.data;
    } catch (_err) {
      // fallback
    }

    els.borrowForm.reset();
    els.borrowQtyField.value = "1";

    const availableItems = catalog.filter((i) => i.available_stock > 0);
    if (!availableItems.length) {
      showToast("Semua stok alat sedang habis.", "error");
      return;
    }

    els.borrowItemSelect.innerHTML = availableItems
      .map(
        (i) =>
          `<option value="${i.id}" data-stock="${i.available_stock}">${escapeHtml(i.name)} (${escapeHtml(i.code)}) — Stok: ${i.available_stock}</option>`
      )
      .join("");

    if (preselectedItemId) {
      els.borrowItemSelect.value = String(preselectedItemId);
    }
    syncBorrowStockHint();
    openModal(els.borrowModal);
    els.borrowerNameField.focus();
  }

  function syncBorrowStockHint() {
    const selectedOpt = els.borrowItemSelect.options[els.borrowItemSelect.selectedIndex];
    if (!selectedOpt) return;
    const stock = Number(selectedOpt.dataset.stock || 1);
    els.borrowQtyField.max = String(stock);
    if (Number(els.borrowQtyField.value) > stock) {
      els.borrowQtyField.value = String(stock);
    }
    els.borrowStockHint.textContent = `Tersedia: ${stock} unit`;
  }

  function openReturnModal(loan) {
    els.returnForm.reset();
    els.returnLoanIdField.value = String(loan.id);
    els.returnSummaryBox.innerHTML = `
      <div><strong>#${loan.id} &mdash; ${escapeHtml(loan.item_name)}</strong> (${loan.quantity} unit)</div>
      <div class="cell-sub">${escapeHtml(loan.borrower_name)} (${escapeHtml(loan.borrower_nim)})</div>
    `;
    openModal(els.returnModal);
  }

  function openConfirmModal(title, message, onConfirm) {
    els.confirmModalTitle.textContent = title;
    els.confirmMessage.textContent = message;
    state.pendingConfirm = onConfirm;
    openModal(els.confirmModal);
  }

  async function runLoadBalancerTest() {
    const total = Number(els.lbProbeCount.value || 6);
    els.btnRunLbTest.disabled = true;
    els.btnRunLbTest.textContent = "Menguji...";
    els.lbLogBody.innerHTML = `<tr><td colspan="5" class="empty-cell">Mengirim ${total} request...</td></tr>`;

    const results = [];
    for (let i = 1; i <= total; i += 1) {
      try {
        const res = await apiRequest("/health");
        results.push({
          seq: i,
          containerId: res.containerId,
          handledBy: res.handledBy,
          status: res.status,
          latencyMs: res.latencyMs,
          ok: true,
        });
      } catch (err) {
        results.push({
          seq: i,
          containerId: err.containerId || "ERROR",
          handledBy: "-",
          status: err.status || 0,
          latencyMs: 0,
          ok: false,
        });
      }
    }

    const counts = new Map();
    let totalLatency = 0;
    let okCount = 0;
    for (const r of results) {
      const key = r.containerId || r.handledBy || "unknown";
      counts.set(key, (counts.get(key) || 0) + 1);
      if (r.ok) {
        totalLatency += r.latencyMs;
        okCount += 1;
      }
    }

    const avgLatency = okCount ? (totalLatency / okCount).toFixed(1) : "0";
    const barsHtml = Array.from(counts.entries())
      .map(([cid, hits]) => {
        const pct = Math.round((hits / total) * 100);
        return `
          <div class="lb-bar-row">
            <div class="lb-bar-label">
              <code>${escapeHtml(cid)}</code>
              <span>${hits}/${total} (${pct}%)</span>
            </div>
            <div class="lb-bar-track">
              <div class="lb-bar-fill" style="width:${pct}%"></div>
            </div>
          </div>
        `;
      })
      .join("");

    els.lbSummary.innerHTML = `
      <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;font-size:0.84rem;font-weight:700;">
        <span>Replika: ${counts.size}</span>
        <span>Sukses: ${okCount}/${total}</span>
        <span>Avg: ${avgLatency} ms</span>
      </div>
      <div class="lb-bars">${barsHtml}</div>
    `;

    els.lbLogBody.innerHTML = results
      .map(
        (r) => `
          <tr>
            <td>${r.seq}</td>
            <td><code>${escapeHtml(r.containerId)}</code></td>
            <td><code>${escapeHtml(r.handledBy)}</code></td>
            <td><span class="badge ${r.ok ? "badge-green" : "badge-red"}">${r.status}</span></td>
            <td>${r.latencyMs} ms</td>
          </tr>
        `
      )
      .join("");

    els.btnRunLbTest.disabled = false;
    els.btnRunLbTest.textContent = "Jalankan";
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        state.activeTab = target;
        document.querySelectorAll(".tab-btn").forEach((b) => {
          const isActive = b.dataset.tab === target;
          b.classList.toggle("active", isActive);
          b.setAttribute("aria-selected", String(isActive));
        });
        document.querySelectorAll(".panel").forEach((p) => {
          p.classList.toggle("active", p.id === `tab-${target}`);
        });
      });
    });

    document.querySelectorAll(".pill-filter").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.loanStatusFilter = btn.dataset.loanStatus;
        document.querySelectorAll(".pill-filter").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        loadLoans();
      });
    });

    let itemTimer = null;
    els.itemSearch.addEventListener("input", () => {
      window.clearTimeout(itemTimer);
      itemTimer = window.setTimeout(loadItems, 200);
    });
    els.itemCategoryFilter.addEventListener("change", loadItems);
    els.itemAvailabilityFilter.addEventListener("change", loadItems);

    let loanTimer = null;
    els.loanSearch.addEventListener("input", () => {
      window.clearTimeout(loanTimer);
      loanTimer = window.setTimeout(loadLoans, 200);
    });

    els.btnRefreshAll.addEventListener("click", () => refreshAll(false));
    els.btnOpenAddItem.addEventListener("click", () => openItemModal(null));
    els.btnOpenBorrow.addEventListener("click", () => openBorrowModal(null));
    els.btnRunLbTest.addEventListener("click", runLoadBalancerTest);
    els.borrowItemSelect.addEventListener("change", syncBorrowStockHint);

    els.itemsContainer.addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-action]");
      if (!btn) return;
      const id = Number(btn.dataset.id);
      const item = state.items.find((i) => i.id === id);
      if (!item) return;

      if (btn.dataset.action === "borrow-item") {
        openBorrowModal(item.id);
      } else if (btn.dataset.action === "edit-item") {
        openItemModal(item);
      } else if (btn.dataset.action === "delete-item") {
        openConfirmModal(
          "Hapus Alat",
          `Hapus "${item.name}" (${item.code})?`,
          async () => {
            const res = await apiRequest(`/items/${item.id}`, { method: "DELETE" });
            showToast(res.data.message, "success", res.containerId);
            await refreshAll(true);
          }
        );
      }
    });

    els.loansTableBody.addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-action]");
      if (!btn) return;
      const id = Number(btn.dataset.id);
      const loan = state.loans.find((l) => l.id === id);
      if (!loan) return;

      if (btn.dataset.action === "return-loan") {
        openReturnModal(loan);
      } else if (btn.dataset.action === "delete-loan") {
        openConfirmModal(
          "Hapus Riwayat",
          `Hapus transaksi #${loan.id} (${loan.item_name})?`,
          async () => {
            const res = await apiRequest(`/loans/${loan.id}`, { method: "DELETE" });
            showToast(res.data.message, "success", res.containerId);
            await refreshAll(true);
          }
        );
      }
    });

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const modal = document.getElementById(btn.dataset.closeModal);
        if (modal) closeModal(modal);
      });
    });

    [els.itemModal, els.borrowModal, els.returnModal, els.confirmModal].forEach((modal) => {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal(modal);
      });
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        [els.itemModal, els.borrowModal, els.returnModal, els.confirmModal].forEach(closeModal);
      }
    });

    els.itemForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const editId = els.itemIdField.value.trim();
      const payload = {
        name: els.itemNameField.value.trim(),
        category: els.itemCategoryField.value,
        total_stock: Number(els.itemStockField.value),
        condition: els.itemConditionField.value,
        location: els.itemLocationField.value.trim(),
        description: els.itemDescField.value.trim(),
      };
      const codeVal = els.itemCodeField.value.trim();
      if (codeVal) payload.code = codeVal;

      els.itemSubmitBtn.disabled = true;
      try {
        const res = editId
          ? await apiRequest(`/items/${editId}`, { method: "PUT", body: JSON.stringify(payload) })
          : await apiRequest("/items", { method: "POST", body: JSON.stringify(payload) });
        closeModal(els.itemModal);
        showToast(res.data.message, "success", res.containerId);
        await refreshAll(true);
      } catch (err) {
        showToast(err.message, "error", err.containerId);
      } finally {
        els.itemSubmitBtn.disabled = false;
      }
    });

    els.borrowForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        item_id: Number(els.borrowItemSelect.value),
        borrower_name: els.borrowerNameField.value.trim(),
        borrower_nim: els.borrowerNimField.value.trim(),
        lab_class: els.borrowClassField.value.trim(),
        quantity: Number(els.borrowQtyField.value),
        notes: els.borrowNotesField.value.trim(),
      };

      els.borrowSubmitBtn.disabled = true;
      try {
        const res = await apiRequest("/borrow", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        closeModal(els.borrowModal);
        showToast(res.data.message, "success", res.containerId);
        await refreshAll(true);
      } catch (err) {
        showToast(err.message, "error", err.containerId);
      } finally {
        els.borrowSubmitBtn.disabled = false;
      }
    });

    els.returnForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const loanId = els.returnLoanIdField.value;
      const payload = {
        return_condition: els.returnConditionField.value,
        notes: els.returnNotesField.value.trim(),
      };

      els.returnSubmitBtn.disabled = true;
      try {
        const res = await apiRequest(`/return/${loanId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        closeModal(els.returnModal);
        showToast(res.data.message, "success", res.containerId);
        await refreshAll(true);
      } catch (err) {
        showToast(err.message, "error", err.containerId);
      } finally {
        els.returnSubmitBtn.disabled = false;
      }
    });

    els.confirmActionBtn.addEventListener("click", async () => {
      if (!state.pendingConfirm) return;
      els.confirmActionBtn.disabled = true;
      try {
        await state.pendingConfirm();
        closeModal(els.confirmModal);
      } catch (err) {
        showToast(err.message, "error", err.containerId);
        closeModal(els.confirmModal);
      } finally {
        els.confirmActionBtn.disabled = false;
        state.pendingConfirm = null;
      }
    });
  }

  async function init() {
    bindEvents();
    await detectApiBase();
    await refreshAll(true);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
