(function () {
    function safeColor(color, fallback) {
        return window.safeHexColor ? window.safeHexColor(color, fallback) : fallback || "#23C48E";
    }

    function formatValue(val, decimals) {
        const num = Number(val);
        if (!Number.isFinite(num)) return val == null ? "--" : String(val);
        const dec = Number.isInteger(decimals) ? decimals : 1;
        return num.toFixed(dec);
    }

    function flashCard(cardEl, cls) {
        if (!cardEl) return;
        cardEl.classList.remove("flash-ack", "flash-error");
        void cardEl.offsetWidth;
        cardEl.classList.add(cls);
        setTimeout(() => cardEl.classList.remove(cls), 1600);
    }

    // 1. Value Display Widget
    function createValueWidget(def) {
        let valEl = null;
        let timeEl = null;
        const cfg = def.config || {};

        return {
            mount(container) {
                container.textContent = "";
                const row = document.createElement("div");
                row.className = "d-flex align-items-baseline";

                valEl = document.createElement("span");
                valEl.className = "blynk-value-number";
                valEl.style.color = safeColor(cfg.color, "#18202C");
                valEl.textContent = "--";

                const unitEl = document.createElement("span");
                unitEl.className = "blynk-value-unit";
                unitEl.textContent = cfg.unit || "";

                row.appendChild(valEl);
                row.appendChild(unitEl);

                timeEl = document.createElement("div");
                timeEl.className = "small text-muted mt-1 tabular-nums";
                timeEl.textContent = "等待數據...";

                container.appendChild(row);
                container.appendChild(timeEl);
            },
            setLatest(pin, value, timestamp) {
                if (pin !== def.pin || !valEl) return;
                valEl.textContent = formatValue(value, cfg.decimals);
                if (timeEl && timestamp) {
                    timeEl.textContent = new Date(timestamp).toLocaleTimeString("zh-TW", { hour12: false });
                }
            },
            resize() {},
            destroy() {},
        };
    }

    // 2. 240-deg Blynk Gauge Widget
    function createGaugeWidget(def) {
        let chart = null;
        let valSpan = null;
        const cfg = def.config || {};
        const minV = Number.isFinite(Number(cfg.min)) ? Number(cfg.min) : 0;
        const maxV = Number.isFinite(Number(cfg.max)) ? Number(cfg.max) : 100;
        const color = safeColor(cfg.color, "#23C48E");

        return {
            mount(container) {
                container.textContent = "";
                const wrap = document.createElement("div");
                wrap.className = "widget-gauge-wrap";

                const canvas = document.createElement("canvas");
                const center = document.createElement("div");
                center.className = "widget-gauge-center";

                valSpan = document.createElement("span");
                valSpan.textContent = "--";
                const unitSmall = document.createElement("small");
                unitSmall.textContent = cfg.unit || "";
                center.appendChild(valSpan);
                center.appendChild(unitSmall);

                wrap.appendChild(canvas);
                wrap.appendChild(center);
                container.appendChild(wrap);

                if (typeof Chart === "undefined") return;
                chart = new Chart(canvas, {
                    type: "doughnut",
                    data: {
                        datasets: [
                            {
                                data: [0, 100],
                                backgroundColor: [color, "#E5E9F0"],
                                borderWidth: 0,
                                borderRadius: 6,
                                circumference: 240,
                                rotation: 240,
                                cutout: "76%",
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: false,
                        plugins: { legend: { display: false }, tooltip: { enabled: false } },
                    },
                });
            },
            setLatest(pin, value) {
                if (pin !== def.pin) return;
                const num = Number(value);
                if (!Number.isFinite(num)) return;
                const span = maxV === minV ? 1 : maxV - minV;
                const pct = Math.max(0, Math.min(100, ((num - minV) / span) * 100));
                if (chart) {
                    chart.data.datasets[0].data = [pct, 100 - pct];
                    chart.update("none");
                }
                if (valSpan) valSpan.textContent = formatValue(num, cfg.decimals);
            },
            resize() {
                if (chart) chart.resize();
            },
            destroy() {
                if (chart) {
                    chart.destroy();
                    chart = null;
                }
            },
        };
    }

    // 3. Progress Bar Widget
    function createProgressWidget(def) {
        let bar = null;
        let textEl = null;
        const cfg = def.config || {};
        const minV = Number.isFinite(Number(cfg.min)) ? Number(cfg.min) : 0;
        const maxV = Number.isFinite(Number(cfg.max)) ? Number(cfg.max) : 100;

        return {
            mount(container) {
                container.textContent = "";
                const top = document.createElement("div");
                top.className = "d-flex justify-content-between small mb-1";
                const rangeText = document.createElement("span");
                rangeText.className = "text-muted tabular-nums";
                rangeText.textContent = `${minV} ~ ${maxV} ${cfg.unit || ""}`;
                textEl = document.createElement("strong");
                textEl.className = "tabular-nums";
                textEl.textContent = "--";
                top.appendChild(rangeText);
                top.appendChild(textEl);

                const prog = document.createElement("div");
                prog.className = "progress";
                prog.style.height = "14px";
                bar = document.createElement("div");
                bar.className = "progress-bar";
                bar.style.width = "0%";
                bar.style.background = safeColor(cfg.color, "#23C48E");
                prog.appendChild(bar);

                container.appendChild(top);
                container.appendChild(prog);
            },
            setLatest(pin, value) {
                if (pin !== def.pin) return;
                const num = Number(value);
                if (!Number.isFinite(num)) return;
                const span = maxV === minV ? 1 : maxV - minV;
                const pct = Math.max(0, Math.min(100, ((num - minV) / span) * 100));
                if (bar) bar.style.width = `${pct}%`;
                if (textEl) textEl.textContent = `${formatValue(num, cfg.decimals)} ${cfg.unit || ""}`;
            },
            resize() {},
            destroy() {},
        };
    }

    // 4. LED Indicator Widget
    function createLedWidget(def) {
        let orb = null;
        let stateText = null;
        const cfg = def.config || {};
        const threshold = Number.isFinite(Number(cfg.on_threshold)) ? Number(cfg.on_threshold) : 0.5;

        return {
            mount(container) {
                container.textContent = "";
                const wrap = document.createElement("div");
                wrap.className = "d-flex flex-column align-items-center justify-content-center gap-1";

                orb = document.createElement("div");
                orb.className = "blynk-led-orb";
                orb.style.setProperty("--led-color", safeColor(cfg.color, "#23C48E"));

                stateText = document.createElement("div");
                stateText.className = "small fw-semibold text-muted";
                stateText.textContent = "OFF";

                wrap.appendChild(orb);
                wrap.appendChild(stateText);
                container.appendChild(wrap);
            },
            setLatest(pin, value) {
                if (pin !== def.pin || !orb) return;
                const txt = String(value || "").trim().toUpperCase();
                const num = Number(value);
                const isOn =
                    txt === "ON" ||
                    txt === "HIGH" ||
                    txt === "TRUE" ||
                    (Number.isFinite(num) && num >= threshold);
                orb.classList.toggle("is-on", isOn);
                if (stateText) stateText.textContent = isOn ? "ON" : "OFF";
            },
            resize() {},
            destroy() {},
        };
    }

    // 5. Toggle Switch Widget (Interactive Control + Optimistic UI + Rollback)
    function createSwitchWidget(def, store, cardEl) {
        let btn = null;
        let statusLabel = null;
        let isOn = false;
        const cfg = def.config || {};
        const onVal = cfg.on_value || "1";
        const offVal = cfg.off_value || "0";

        function renderState(note) {
            if (!btn) return;
            btn.classList.toggle("is-on", isOn);
            btn.setAttribute("aria-pressed", String(isOn));
            if (statusLabel) {
                statusLabel.textContent = note || (isOn ? `ON (${onVal})` : `OFF (${offVal})`);
            }
        }

        return {
            mount(container) {
                container.textContent = "";
                const wrap = document.createElement("div");
                wrap.className = "d-flex flex-column align-items-center justify-content-center gap-2";

                btn = document.createElement("button");
                btn.type = "button";
                btn.className = "blynk-switch-btn";
                btn.setAttribute("aria-label", def.title || def.pin || "開關");
                btn.disabled = !store.state.canEdit;

                statusLabel = document.createElement("div");
                statusLabel.className = "small text-muted tabular-nums";
                statusLabel.textContent = store.state.canEdit ? "OFF" : "唯讀檢視";

                btn.addEventListener("click", async () => {
                    if (!store.state.canEdit || !def.pin) return;
                    const prev = isOn;
                    const targetVal = prev ? offVal : onVal;
                    isOn = !prev;
                    btn.disabled = true;
                    renderState("發送中...");

                    try {
                        await store.sendControl(def.pin, targetVal);
                        renderState(isOn ? `已送出 (${onVal})` : `已送出 (${offVal})`);
                        flashCard(cardEl, "flash-ack");
                    } catch (err) {
                        isOn = prev;
                        renderState("失敗已回滾");
                        flashCard(cardEl, "flash-error");
                        if (window.showToast) window.showToast(`控制失敗：${err.message}`, "danger");
                    } finally {
                        btn.disabled = !store.state.canEdit;
                    }
                });

                wrap.appendChild(btn);
                wrap.appendChild(statusLabel);
                container.appendChild(wrap);
            },
            setLatest(pin, value) {
                if (pin !== def.pin) return;
                const txt = String(value || "").trim().toUpperCase();
                isOn = txt === String(onVal).toUpperCase() || txt === "ON" || txt === "1" || txt === "TRUE";
                renderState();
            },
            resize() {},
            destroy() {},
        };
    }

    // 6. PWM Slider Widget (Preview on input, MQTT send on change)
    function createSliderWidget(def, store, cardEl) {
        let range = null;
        let readout = null;
        let statusEl = null;
        let lastKnown = 0;
        const cfg = def.config || {};
        const minV = Number.isFinite(Number(cfg.min)) ? Number(cfg.min) : 0;
        const maxV = Number.isFinite(Number(cfg.max)) ? Number(cfg.max) : 255;
        const step = Number(cfg.step) > 0 ? Number(cfg.step) : 1;

        return {
            mount(container) {
                container.textContent = "";
                const top = document.createElement("div");
                top.className = "d-flex justify-content-between align-items-baseline mb-1";

                readout = document.createElement("span");
                readout.className = "fw-bold fs-5 tabular-nums";
                readout.style.color = safeColor(cfg.color, "#23C48E");
                readout.textContent = `${minV} ${cfg.unit || ""}`;

                statusEl = document.createElement("span");
                statusEl.className = "small text-muted";
                statusEl.textContent = store.state.canEdit ? `${minV} ~ ${maxV}` : "唯讀檢視";

                top.appendChild(readout);
                top.appendChild(statusEl);

                range = document.createElement("input");
                range.type = "range";
                range.className = "form-range";
                range.min = String(minV);
                range.max = String(maxV);
                range.step = String(step);
                range.value = String(minV);
                range.disabled = !store.state.canEdit;

                range.addEventListener("input", () => {
                    readout.textContent = `${range.value} ${cfg.unit || ""}`;
                });

                range.addEventListener("change", async () => {
                    if (!store.state.canEdit || !def.pin) return;
                    const nextVal = range.value;
                    range.disabled = true;
                    statusEl.textContent = "發送中...";
                    try {
                        await store.sendControl(def.pin, nextVal);
                        lastKnown = nextVal;
                        statusEl.textContent = "已送出";
                        flashCard(cardEl, "flash-ack");
                    } catch (err) {
                        range.value = String(lastKnown);
                        readout.textContent = `${lastKnown} ${cfg.unit || ""}`;
                        statusEl.textContent = "失敗已回滾";
                        flashCard(cardEl, "flash-error");
                        if (window.showToast) window.showToast(`控制失敗：${err.message}`, "danger");
                    } finally {
                        range.disabled = !store.state.canEdit;
                    }
                });

                container.appendChild(top);
                container.appendChild(range);
            },
            setLatest(pin, value) {
                if (pin !== def.pin || !range) return;
                const num = Number(value);
                if (!Number.isFinite(num)) return;
                lastKnown = num;
                range.value = String(num);
                if (readout) readout.textContent = `${formatValue(num, cfg.decimals)} ${cfg.unit || ""}`;
            },
            resize() {},
            destroy() {},
        };
    }

    // 7. Push Button Widget
    function createButtonWidget(def, store, cardEl) {
        const cfg = def.config || {};
        const pressVal = cfg.press_value || "1";

        return {
            mount(container) {
                container.textContent = "";
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-blynk w-100";
                btn.textContent = cfg.label || def.title || "送出指令";
                btn.disabled = !store.state.canEdit;

                btn.addEventListener("click", async () => {
                    if (!store.state.canEdit || !def.pin) return;
                    if (cfg.confirm && !window.confirm(`確定要對 ${def.pin} 發送 ${pressVal} 嗎？`)) {
                        return;
                    }
                    btn.disabled = true;
                    try {
                        await store.sendControl(def.pin, pressVal);
                        flashCard(cardEl, "flash-ack");
                        if (window.showToast) window.showToast(`已發送 ${def.pin} = ${pressVal}`, "success");
                    } catch (err) {
                        flashCard(cardEl, "flash-error");
                        if (window.showToast) window.showToast(`發送失敗：${err.message}`, "danger");
                    } finally {
                        btn.disabled = !store.state.canEdit;
                    }
                });
                container.appendChild(btn);
            },
            setLatest() {},
            resize() {},
            destroy() {},
        };
    }

    // 8. Dark Command Terminal Widget
    function createCommandTerminalWidget(def, store) {
        let logBox = null;
        let offCmds = null;

        function renderCommands(rows) {
            if (!logBox) return;
            logBox.textContent = "";
            if (!rows || !rows.length) {
                const empty = document.createElement("div");
                empty.className = "text-muted";
                empty.textContent = "> 尚無指令紀錄";
                logBox.appendChild(empty);
                return;
            }
            rows.slice(0, 12).forEach((r) => {
                const line = document.createElement("div");
                const ts = r.created_at
                    ? new Date(r.created_at).toLocaleTimeString("zh-TW", { hour12: false })
                    : "--:--:--";
                const statusTag = String(r.status || "queued").toUpperCase();
                const target = r.command_type === "reboot" ? "system/reboot" : `${r.pin}=${r.value}`;
                line.textContent = `[${ts}] ${target} -> ${statusTag}${r.ack_message ? " (" + r.ack_message + ")" : ""}`;
                if (r.status === "ack") line.style.color = "#34D399";
                else if (r.status === "failed" || r.status === "timeout") line.style.color = "#F87171";
                logBox.appendChild(line);
            });
        }

        return {
            mount(container) {
                container.textContent = "";
                logBox = document.createElement("div");
                logBox.className = "blynk-terminal-log";
                container.appendChild(logBox);

                if (store.state.canEdit) {
                    const form = document.createElement("form");
                    form.className = "d-flex gap-1";

                    const pinInput = document.createElement("input");
                    pinInput.type = "text";
                    pinInput.className = "form-control form-control-sm font-mono";
                    pinInput.style.width = "82px";
                    pinInput.placeholder = "V10";
                    pinInput.value = def.pin || "V10";

                    const valInput = document.createElement("input");
                    valInput.type = "text";
                    valInput.className = "form-control form-control-sm font-mono";
                    valInput.placeholder = "ON / 1 / 128";

                    const sendBtn = document.createElement("button");
                    sendBtn.type = "submit";
                    sendBtn.className = "btn btn-sm btn-blynk";
                    sendBtn.textContent = "送出";

                    form.appendChild(pinInput);
                    form.appendChild(valInput);
                    form.appendChild(sendBtn);

                    form.addEventListener("submit", async (e) => {
                        e.preventDefault();
                        const p = pinInput.value.trim();
                        const v = valInput.value.trim();
                        if (!p || !v) return;
                        sendBtn.disabled = true;
                        try {
                            await store.sendControl(p, v);
                            valInput.value = "";
                            if (window.showToast) window.showToast(`已下發 ${p}=${v}`, "success");
                        } catch (err) {
                            if (window.showToast) window.showToast(`發送失敗：${err.message}`, "danger");
                        } finally {
                            sendBtn.disabled = false;
                        }
                    });

                    container.appendChild(form);
                } else {
                    const ro = document.createElement("div");
                    ro.className = "small text-muted";
                    ro.textContent = "唯讀權限：僅檢視指令紀錄";
                    container.appendChild(ro);
                }

                renderCommands(store.state.commands);
                offCmds = store.on("commands", renderCommands);
            },
            setLatest() {},
            resize() {},
            destroy() {
                if (offCmds) offCmds();
            },
        };
    }

    function createWidgetInstance(def, store, cardEl) {
        switch (def.type) {
            case "value":
                return createValueWidget(def);
            case "gauge":
                return createGaugeWidget(def);
            case "progress":
                return createProgressWidget(def);
            case "led":
                return createLedWidget(def);
            case "switch":
                return createSwitchWidget(def, store, cardEl);
            case "slider":
                return createSliderWidget(def, store, cardEl);
            case "button":
                return createButtonWidget(def, store, cardEl);
            case "command_terminal":
                return createCommandTerminalWidget(def, store);
            case "superchart":
            case "line":
            case "bar":
            case "area":
                return window.BlynkDash.createSuperChart(def, store);
            default:
                return createValueWidget(def);
        }
    }

    window.BlynkDash = window.BlynkDash || {};
    window.BlynkDash.createWidgetInstance = createWidgetInstance;
})();
