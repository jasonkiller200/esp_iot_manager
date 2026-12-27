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

    window.escapeHtml = escapeHtml;
    window.safeHexColor = safeHexColor;
    window.getCsrfToken = getCsrfToken;
    window.getWriteHeaders = getWriteHeaders;
    window.ApiClient = {
        json: requestJson,
    };
})();
