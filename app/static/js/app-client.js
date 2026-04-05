(function () {
    const AUTH_KEY = "esp_write_auth";
    const LEGACY_TOKEN_KEY = "esp_write_token";
    const LEGACY_ACTOR_KEY = "esp_actor";
    const DEFAULT_TTL_HOURS = 8;

    function nowMs() {
        return Date.now();
    }

    function parseAuth(raw) {
        if (!raw) return null;
        try {
            const data = JSON.parse(raw);
            if (!data || typeof data !== "object") return null;
            return data;
        } catch (err) {
            console.warn("[auth] parse failed", err);
            return null;
        }
    }

    function loadAuth() {
        return parseAuth(sessionStorage.getItem(AUTH_KEY));
    }

    function saveAuth(auth) {
        sessionStorage.setItem(AUTH_KEY, JSON.stringify(auth));
    }

    function clearAuth() {
        sessionStorage.removeItem(AUTH_KEY);
        localStorage.removeItem(LEGACY_TOKEN_KEY);
        localStorage.removeItem(LEGACY_ACTOR_KEY);
    }

    function isExpired(auth) {
        if (!auth || !auth.expires_at) return true;
        return Number(auth.expires_at) <= nowMs();
    }

    function migrateLegacy() {
        const token = localStorage.getItem(LEGACY_TOKEN_KEY) || "";
        if (!token) return;
        const actor = localStorage.getItem(LEGACY_ACTOR_KEY) || "";
        setAuth(token, actor, DEFAULT_TTL_HOURS);
        localStorage.removeItem(LEGACY_TOKEN_KEY);
        localStorage.removeItem(LEGACY_ACTOR_KEY);
    }

    function setAuth(token, actor, ttlHours) {
        const ttl = Number(ttlHours) > 0 ? Number(ttlHours) : DEFAULT_TTL_HOURS;
        const auth = {
            token: String(token || "").trim(),
            actor: String(actor || "").trim(),
            issued_at: nowMs(),
            expires_at: nowMs() + ttl * 60 * 60 * 1000,
        };
        saveAuth(auth);
        return auth;
    }

    function getAuth() {
        migrateLegacy();
        const auth = loadAuth();
        if (!auth || isExpired(auth)) {
            if (auth) clearAuth();
            return null;
        }
        return auth;
    }

    function getWriteHeaders(extraHeaders) {
        const headers = Object.assign({}, extraHeaders || {});
        const auth = getAuth();
        if (!auth) return headers;
        if (auth.token) headers["X-API-Token"] = auth.token;
        if (auth.actor) headers["X-Actor"] = auth.actor;
        return headers;
    }

    function normalizeErrorMessage(payload, fallback) {
        if (!payload) return fallback;
        if (typeof payload === "string") return payload;
        return (
            payload.message ||
            payload.error ||
            payload.detail ||
            fallback
        );
    }

    async function requestJson(url, options) {
        const opts = Object.assign({}, options || {});
        const headers = getWriteHeaders(opts.headers || {});
        opts.headers = headers;

        const response = await fetch(url, opts);
        const text = await response.text();
        let payload = null;
        if (text) {
            try {
                payload = JSON.parse(text);
            } catch (err) {
                payload = { raw: text };
            }
        }

        if (!response.ok) {
            const message = normalizeErrorMessage(
                payload,
                `Request failed (${response.status})`
            );
            if (response.status === 401) {
                clearAuth();
            }
            const error = new Error(message);
            error.status = response.status;
            error.payload = payload;
            throw error;
        }
        return payload;
    }

    window.AuthStore = {
        setAuth,
        getAuth,
        clearAuth,
        isExpired,
        DEFAULT_TTL_HOURS,
    };

    window.getWriteHeaders = getWriteHeaders;
    window.ApiClient = {
        json: requestJson,
    };
})();
