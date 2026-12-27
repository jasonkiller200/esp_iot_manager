(function () {
    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute("content") || "" : "";
    }

    function escapeHtml(value) {
        return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function safeHexColor(color, fallback) {
        const text = String(color || "").trim();
        if (/^#[0-9a-fA-F]{6}$/.test(text)) {
            return text;
        }
        return fallback || "#1f6feb";
    }

    function getWriteHeaders(extraHeaders) {
        const headers = Object.assign({}, extraHeaders || {});
        const csrf = getCsrfToken();
        if (csrf) {
            headers["X-CSRF-Token"] = csrf;
        }
        headers["X-Requested-With"] = "XMLHttpRequest";
        return headers;
    }

    function normalizeErrorMessage(payload, fallback) {
        if (!payload) return fallback;
        if (typeof payload === "string") return payload;
        return payload.message || payload.error || payload.detail || fallback;
    }

    async function requestJson(url, options) {
        const opts = Object.assign({ credentials: "same-origin" }, options || {});
        opts.headers = getWriteHeaders(opts.headers || {});

        const response = await fetch(url, opts);
        const text = await response.text();
        let payload = null;
        if (text) {
            try {
                payload = JSON.parse(text);
            } catch (_err) {
                payload = { raw: text };
            }
        }

        if (!response.ok) {
            if (response.status === 401 && !window.location.pathname.startsWith("/login")) {
                window.location.href = "/login?next=" + encodeURIComponent(window.location.pathname);
            }
            const message = normalizeErrorMessage(
                payload,
                `Request failed (${response.status})`
            );
            const error = new Error(message);
            error.status = response.status;
            error.payload = payload;
            throw error;
        }
        return payload;
    }

    function showToast(message, level) {
        const container = document.getElementById("globalToastContainer");
        if (!container || typeof bootstrap === "undefined") {
            console.log(`[Toast:${level || "info"}]`, message);
            return;
        }
        const tone =
            level === "success"
                ? "bg-success text-white"
                : level === "danger" || level === "error"
                ? "bg-danger text-white"
                : level === "warning"
                ? "bg-warning text-dark"
                : "bg-dark text-white";

        const toastEl = document.createElement("div");
        toastEl.className = `toast align-items-center border-0 ${tone}`;
        toastEl.setAttribute("role", "status");

        const row = document.createElement("div");
        row.className = "d-flex";
        const body = document.createElement("div");
        body.className = "toast-body";
        body.textContent = String(message || "");
        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className =
            level === "warning" ? "btn-close me-2 m-auto" : "btn-close btn-close-white me-2 m-auto";
        closeBtn.setAttribute("data-bs-dismiss", "toast");
        closeBtn.setAttribute("aria-label", "關閉");

        row.appendChild(body);
        row.appendChild(closeBtn);
        toastEl.appendChild(row);
        container.appendChild(toastEl);

        const toast = new bootstrap.Toast(toastEl, { delay: 3200 });
        toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
        toast.show();
    }

    function setTopbarWsStatus(connected, label) {
        const pill = document.getElementById("topbarWsStatus");
        if (!pill) return;
        pill.style.display = "inline-flex";
        pill.classList.toggle("connected", !!connected);
        pill.classList.toggle("disconnected", !connected);
        const txt = pill.querySelector(".ws-text");
        if (txt) {
            txt.textContent = label || (connected ? "即時連線" : "已中斷");
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const layout = document.getElementById("blynkLayout");
        const collapseBtn = document.getElementById("sidebarCollapseBtn");
        const mobileBtn = document.getElementById("mobileSidebarBtn");
        if (layout && localStorage.getItem("blynk_sidebar_collapsed") === "1") {
            layout.classList.add("sidebar-collapsed");
        }
        if (collapseBtn && layout) {
            collapseBtn.addEventListener("click", () => {
                layout.classList.toggle("sidebar-collapsed");
                localStorage.setItem(
                    "blynk_sidebar_collapsed",
                    layout.classList.contains("sidebar-collapsed") ? "1" : "0"
                );
            });
        }
        if (mobileBtn && layout) {
            mobileBtn.addEventListener("click", () => {
                layout.classList.toggle("mobile-sidebar-open");
            });
        }
    });

    window.showToast = showToast;
    window.setTopbarWsStatus = setTopbarWsStatus;
    window.escapeHtml = escapeHtml;
    window.safeHexColor = safeHexColor;
    window.getCsrfToken = getCsrfToken;
    window.getWriteHeaders = getWriteHeaders;
    window.ApiClient = {
        json: requestJson,
    };
})();
