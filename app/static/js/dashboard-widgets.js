(function () {
    const registry = new Map();

    function toNumber(value) {
        const num = Number(value);
        return Number.isFinite(num) ? num : null;
    }

    function clamp(value, min, max) {
        return Math.max(min, Math.min(max, value));
    }

    function safeColor(color) {
        if (window.safeHexColor) return window.safeHexColor(color, "#1f6feb");
        return /^#[0-9a-fA-F]{6}$/.test(String(color || "")) ? color : "#1f6feb";
    }

    function normalize(value, min, max) {
        if (!Number.isFinite(value)) return 0;
        if (!Number.isFinite(min) || !Number.isFinite(max) || min === max) return clamp(value, 0, 100);
        const ratio = ((value - min) / (max - min)) * 100;
        return clamp(ratio, 0, 100);
    }

    function register(type, factory) {
        registry.set(type, factory);
    }

    function create(type, context) {
        const factory = registry.get(type) || registry.get("line");
        return factory(context);
    }

    function list() {
        return Array.from(registry.keys());
    }

    function chartFactory(type, areaFill) {
        return function (context) {
            const container = context.container;
            container.textContent = "";
            const canvas = document.createElement("canvas");
            container.appendChild(canvas);

            const color = safeColor(context.color);
            const chart = new Chart(canvas, {
                type,
                data: {
                    labels: [],
                    datasets: [
                        {
                            label: String(context.label || ""),
                            data: [],
                            borderColor: color,
                            backgroundColor: type === "bar" ? color + "66" : color + "22",
                            fill: areaFill,
                            tension: type === "bar" ? 0 : 0.3,
                            borderWidth: 2,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: false } },
                },
            });

            return {
                setHistory(points) {
                    chart.data.labels = points.map((p) => p.label);
                    chart.data.datasets[0].data = points.map((p) => p.value);
                    chart.update();
                },
                setLatest(value) {
                    const num = toNumber(value);
                    if (num === null) return;

                    const nowLabel = new Date().toLocaleTimeString("zh-TW", { hour12: false });
                    chart.data.labels.push(nowLabel);
                    chart.data.datasets[0].data.push(num);

                    if (chart.data.labels.length > 500) {
                        chart.data.labels.shift();
                        chart.data.datasets[0].data.shift();
                    }

                    chart.update("none");
                },
                destroy() {
                    chart.destroy();
                },
            };
        };
    }

    function gaugeFactory(context) {
        const container = context.container;
        container.textContent = "";

        const wrap = document.createElement("div");
        wrap.className = "widget-gauge-wrap";

        const canvas = document.createElement("canvas");
        const center = document.createElement("div");
        center.className = "widget-gauge-center";
        const valueSpan = document.createElement("span");
        valueSpan.textContent = "--";
        const unitSmall = document.createElement("small");
        unitSmall.textContent = String(context.unit || "");
        center.appendChild(valueSpan);
        center.appendChild(unitSmall);

        wrap.appendChild(canvas);
        wrap.appendChild(center);
        container.appendChild(wrap);

        const color = safeColor(context.color);
        const chart = new Chart(canvas, {
            type: "doughnut",
            data: {
                labels: ["value", "remaining"],
                datasets: [
                    {
                        data: [0, 100],
                        backgroundColor: [color, "#dfe5ef"],
                        borderWidth: 0,
                        circumference: 180,
                        rotation: 270,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false }, tooltip: { enabled: false } },
            },
        });

        function update(value) {
            const num = toNumber(value);
            if (num === null) return;
            const percent = normalize(num, context.minValue, context.maxValue);
            chart.data.datasets[0].data = [percent, 100 - percent];
            chart.update("none");
            valueSpan.textContent = num.toFixed(2);
        }

        return {
            setHistory(points) {
                if (!points.length) return;
                update(points[points.length - 1].value);
            },
            setLatest(value) {
                update(value);
            },
            destroy() {
                chart.destroy();
            },
        };
    }

    function progressFactory(context) {
        const container = context.container;
        container.textContent = "";

        const wrap = document.createElement("div");
        wrap.className = "widget-progress-wrap";

        const labelEl = document.createElement("div");
        labelEl.className = "widget-progress-label";
        labelEl.textContent = String(context.label || "");

        const progressEl = document.createElement("div");
        progressEl.className = "progress";
        progressEl.style.height = "18px";

        const bar = document.createElement("div");
        bar.className = "progress-bar";
        bar.setAttribute("role", "progressbar");
        bar.style.width = "0%";
        bar.style.background = safeColor(context.color);
        progressEl.appendChild(bar);

        const text = document.createElement("div");
        text.className = "widget-progress-value";
        text.textContent = "--";

        wrap.appendChild(labelEl);
        wrap.appendChild(progressEl);
        wrap.appendChild(text);
        container.appendChild(wrap);

        function update(value) {
            const num = toNumber(value);
            if (num === null) return;
            const percent = normalize(num, context.minValue, context.maxValue);
            bar.style.width = `${percent}%`;
            text.textContent = `${num.toFixed(2)} ${context.unit || ""}`;
        }

        return {
            setHistory(points) {
                if (!points.length) return;
                update(points[points.length - 1].value);
            },
            setLatest(value) {
                update(value);
            },
            destroy() {
                container.textContent = "";
            },
        };
    }

    register("line", chartFactory("line", false));
    register("bar", chartFactory("bar", false));
    register("area", chartFactory("line", true));
    register("gauge", gaugeFactory);
    register("progress", progressFactory);

    window.DashboardWidgets = { register, create, list };
})();
