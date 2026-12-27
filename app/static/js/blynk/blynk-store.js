(function () {
    function createStore(options) {
        const state = {
            deviceMac: options.deviceMac,
            chipType: options.chipType || "",
            canEdit: !!options.canEdit,
            isAdmin: !!options.isAdmin,
            datastreams: Array.isArray(options.datastreams) ? options.datastreams.slice() : [],
            latestByPin: {},
            online: !!options.isOnline,
            commands: [],
            socket: null,
        };

        const listeners = new Map();

        function on(eventName, fn) {
            if (!listeners.has(eventName)) listeners.set(eventName, new Set());
            listeners.get(eventName).add(fn);
            return () => off(eventName, fn);
        }

        function off(eventName, fn) {
            const set = listeners.get(eventName);
            if (set) set.delete(fn);
        }

        function emit(eventName, payload) {
            const set = listeners.get(eventName);
            if (!set) return;
            set.forEach((fn) => {
                try {
                    fn(payload);
                } catch (err) {
                    console.error(`[BlynkStore] listener error (${eventName})`, err);
                }
            });
        }

        async function refreshDatastreams() {
            const streams = await ApiClient.json(
                `/dashboard/api/device/${encodeURIComponent(state.deviceMac)}/datastreams`
            );
            state.datastreams = streams;
            streams.forEach((ds) => {
                if (ds.latest_value !== null && ds.latest_value !== undefined) {
                    state.latestByPin[ds.pin] = {
                        value: ds.latest_value,
                        timestamp: ds.latest_time,
                    };
                }
            });
            emit("datastreams", streams);
            return streams;
        }

        async function refreshCommands(filters) {
            const qs = new URLSearchParams({ limit: "25" });
            if (filters && filters.status) qs.set("status", filters.status);
            if (filters && filters.type) qs.set("type", filters.type);
            const rows = await ApiClient.json(
                `/dashboard/device/${encodeURIComponent(state.deviceMac)}/commands?${qs.toString()}`
            );
            state.commands = rows;
            emit("commands", rows);
            return rows;
        }

        async function sendControl(pin, value) {
            const res = await ApiClient.json(
                `/dashboard/device/${encodeURIComponent(state.deviceMac)}/control`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ pin, value }),
                }
            );
            emit("command_sent", res);
            refreshCommands().catch(() => {});
            return res;
        }

        async function rebootDevice() {
            const res = await ApiClient.json(
                `/dashboard/device/${encodeURIComponent(state.deviceMac)}/reboot`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                }
            );
            emit("command_sent", res);
            refreshCommands().catch(() => {});
            return res;
        }

        function connectSocket() {
            if (typeof io === "undefined") {
                if (window.setTopbarWsStatus) window.setTopbarWsStatus(false, "SocketIO 未載入");
                return;
            }
            const socket = io();
            state.socket = socket;

            socket.on("connect", () => {
                if (window.setTopbarWsStatus) window.setTopbarWsStatus(true, "即時連線");
                socket.emit("subscribe_device", { device_mac: state.deviceMac });
                emit("ws_status", { connected: true });
            });

            socket.on("disconnect", () => {
                if (window.setTopbarWsStatus) window.setTopbarWsStatus(false, "連線中斷");
                emit("ws_status", { connected: false });
            });

            socket.on("data_update", (data) => {
                if (!data || data.device_mac !== state.deviceMac) return;
                state.latestByPin[data.pin] = {
                    value: data.value,
                    timestamp: data.timestamp || new Date().toISOString(),
                };
                emit("data_update", data);
            });

            socket.on("device_status", (data) => {
                if (!data || data.device_mac !== state.deviceMac) return;
                state.online = !!(data.status && data.status.online);
                emit("device_status", data);
                if (data.status && data.status.event) {
                    refreshCommands().catch(() => {});
                }
            });
        }

        return {
            state,
            on,
            off,
            emit,
            refreshDatastreams,
            refreshCommands,
            sendControl,
            rebootDevice,
            connectSocket,
        };
    }

    window.BlynkDash = window.BlynkDash || {};
    window.BlynkDash.createStore = createStore;
})();
