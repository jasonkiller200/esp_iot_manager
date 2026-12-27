(function () {
    const TIME_PRESETS = [
        { label: "1H", hours: 1 },
        { label: "6H", hours: 6 },
        { label: "24H", hours: 24 },
        { label: "7D", hours: 168 },
    ];

    function safeColor(color, fallback) {
        return window.safeHexColor ? window.safeHexColor(color, fallback) : fallback || "#23C48E";
    }

    function formatShortTime(ms, hours) {
        const d = new Date(ms);
        if (hours > 24) {
            return d.toLocaleDateString("zh-TW", { month: "2-digit", day: "2-digit" }) +
                " " +
                d.toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
        }
        return d.toLocaleTimeString("zh-TW", {
            hour: "2-digit",
            minute: "2-digit",
            second: hours <= 1 ? "2-digit" : undefined,
            hour12: false,
        });
    }

    function createSuperChart(widgetDef, store) {
        let chart = null;
        let abortCtrl = null;
        let activeHours = Number((widgetDef.config && widgetDef.config.default_hours) || 24);
        let activeSource = "raw";
        let rootEl = null;
        let statsEl = null;
        let presetButtons = [];

        function getSeriesDefs() {
            const cfg = widgetDef.config || {};
            if (Array.isArray(cfg.series) && cfg.series.length > 0) {
                return cfg.series;
            }
            if (widgetDef.pin) {
                return [
                    {
                        pin: widgetDef.pin,
                        label: widgetDef.title || widgetDef.pin,
                        color: safeColor(cfg.color, "#23C48E"),
                        y_axis: "left",
                    },
                ];
            }
            return [];
        }

        function mount(container) {
            rootEl = container;
            container.textContent = "";

            const topRow = document.createElement("div");
            topRow.className = "d-flex justify-content-between align-items-center mb-2 flex-wrap gap-1";

            const btnGroup = document.createElement("div");
            btnGroup.className = "btn-group btn-group-sm";
            presetButtons = TIME_PRESETS.map((p) => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = p.hours === activeHours ? "btn btn-blynk" : "btn btn-outline-secondary";
                btn.textContent = p.label;
                btn.addEventListener("click", () => {
                    activeHours = p.hours;
                    presetButtons.forEach((b, i) => {
                        b.className =
                            TIME_PRESETS[i].hours === activeHours
                                ? "btn btn-blynk"
                                : "btn btn-outline-secondary";
                    });
                    loadHistory();
                });
                btnGroup.appendChild(btn);
                return btn;
            });

            statsEl = document.createElement("div");
            statsEl.className = "small text-muted tabular-nums";
            statsEl.textContent = "載入中...";

            topRow.appendChild(btnGroup);
            topRow.appendChild(statsEl);

            const canvasWrap = document.createElement("div");
            canvasWrap.style.position = "relative";
            canvasWrap.style.flex = "1";
            canvasWrap.style.minHeight = "140px";
            canvasWrap.style.width = "100%";

            const canvas = document.createElement("canvas");
            canvasWrap.appendChild(canvas);

            container.appendChild(topRow);
            container.appendChild(canvasWrap);

            const seriesDefs = getSeriesDefs();
            const hasRightAxis = seriesDefs.some((s) => s.y_axis === "right");
            const chartType = widgetDef.type === "bar" ? "bar" : "line";
            const fillArea = widgetDef.type === "area" || widgetDef.type === "superchart";

            const datasets = seriesDefs.map((s) => {
                const c = safeColor(s.color, "#23C48E");
                return {
                    label: s.label || s.pin,
                    pin: s.pin,
                    data: [],
                    borderColor: c,
                    backgroundColor: chartType === "bar" ? c + "88" : c + "22",
                    fill: fillArea && seriesDefs.length === 1,
                    tension: 0.3,
                    borderWidth: 2,
                    pointRadius: 1.5,
                    pointHoverRadius: 4,
                    yAxisID: s.y_axis === "right" ? "y1" : "y",
                };
            });

            if (typeof Chart === "undefined") {
                statsEl.textContent = "Chart.js 未載入";
                return;
            }

            const scales = {
                x: {
                    type: "linear",
                    ticks: {
                        maxTicksLimit: 6,
                        callback: (val) => formatShortTime(val, activeHours),
                    },
                    grid: { color: "rgba(148,163,184,0.12)" },
                },
                y: {
                    position: "left",
                    grid: { color: "rgba(148,163,184,0.12)" },
                },
            };
            if (hasRightAxis) {
                scales.y1 = {
                    position: "right",
                    grid: { drawOnChartArea: false },
                };
            }

            chart = new Chart(canvas, {
                type: chartType,
                data: { datasets },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    interaction: { mode: "nearest", intersect: false },
                    plugins: {
                        legend: { display: seriesDefs.length > 1, position: "top" },
                        tooltip: {
                            callbacks: {
                                title: (items) =>
                                    items.length ? new Date(items[0].parsed.x).toLocaleString("zh-TW", { hour12: false }) : "",
                            },
                        },
                    },
                    scales,
                },
            });

            loadHistory();
        }

        async function loadHistory() {
            const seriesDefs = getSeriesDefs();
            if (!seriesDefs.length || !chart) {
                if (statsEl) statsEl.textContent = "尚未綁定 Pin";
                return;
            }

            if (abortCtrl) abortCtrl.abort();
            abortCtrl = new AbortController();

            const pinsParam = seriesDefs.map((s) => s.pin).join(",");
            const sourcePref = (widgetDef.config && widgetDef.config.source) || "auto";
            const url = `/dashboard/api/device/${encodeURIComponent(store.state.deviceMac)}/data?pins=${encodeURIComponent(pinsParam)}&hours=${activeHours}&limit=500&source=${encodeURIComponent(sourcePref)}`;

            try {
                const res = await ApiClient.json(url, { signal: abortCtrl.signal });
                if (!chart) return;
                activeSource = res.source || "raw";
                const seriesMap = res.series || {};

                let totalPoints = 0;
                const firstPinValues = [];

                chart.data.datasets.forEach((ds, idx) => {
                    const rows = seriesMap[ds.pin] || [];
                    const pts = [];
                    rows.forEach((r) => {
                        const num = Number(r.value);
                        const ts = Date.parse(r.timestamp);
                        if (Number.isFinite(num) && Number.isFinite(ts)) {
                            pts.push({ x: ts, y: num });
                            if (idx === 0) firstPinValues.push(num);
                        }
                    });
                    ds.data = pts;
                    totalPoints += pts.length;
                });

                chart.update("none");

                if (statsEl) {
                    if (firstPinValues.length) {
                        const minV = Math.min(...firstPinValues).toFixed(1);
                        const maxV = Math.max(...firstPinValues).toFixed(1);
                        const avgV = (
                            firstPinValues.reduce((a, b) => a + b, 0) / firstPinValues.length
                        ).toFixed(1);
                        statsEl.textContent = `Min ${minV} · Avg ${avgV} · Max ${maxV} (${totalPoints}點)`;
                    } else {
                        statsEl.textContent = "此時段無資料";
                    }
                }
            } catch (err) {
                if (err.name === "AbortError") return;
                if (statsEl) statsEl.textContent = "載入失敗";
            }
        }

        function setLatest(pin, value, timestamp) {
            // 小時聚合模式下不將單筆 raw 點塞進小時序列，避免視覺失真
            if (!chart || activeSource === "hourly") return;
            const num = Number(value);
            if (!Number.isFinite(num)) return;
            const ts = Date.parse(timestamp) || Date.now();

            let changed = false;
            chart.data.datasets.forEach((ds) => {
                if (ds.pin !== pin) return;
                ds.data.push({ x: ts, y: num });
                if (ds.data.length > 500) ds.data.shift();
                changed = true;
            });
            if (changed) {
                chart.update("none");
            }
        }

        function resize() {
            if (chart) chart.resize();
        }

        function destroy() {
            if (abortCtrl) abortCtrl.abort();
            abortCtrl = null;
            if (chart) {
                chart.destroy();
                chart = null;
            }
            if (rootEl) rootEl.textContent = "";
        }

        return { mount, setLatest, resize, destroy, reload: loadHistory };
    }

    window.BlynkDash = window.BlynkDash || {};
    window.BlynkDash.createSuperChart = createSuperChart;
})();
