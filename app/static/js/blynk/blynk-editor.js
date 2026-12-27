(function () {
    const WIDGET_PALETTE = [
        { type: "value", label: "數值顯示", icon: "bi-123", w: 3, h: 2 },
        { type: "gauge", label: "圓弧儀表", icon: "bi-speedometer2", w: 3, h: 3 },
        { type: "progress", label: "進度條", icon: "bi-bar-chart-steps", w: 3, h: 2 },
        { type: "led", label: "LED 狀態燈", icon: "bi-lightbulb-fill", w: 2, h: 2 },
        { type: "switch", label: "開關 Switch", icon: "bi-toggle-on", w: 3, h: 2 },
        { type: "slider", label: "PWM 滑桿", icon: "bi-sliders", w: 4, h: 2 },
        { type: "button", label: "觸發按鈕", icon: "bi-hand-index-thumb", w: 3, h: 2 },
        { type: "superchart", label: "SuperChart", icon: "bi-graph-up", w: 6, h: 4 },
        { type: "command_terminal", label: "控制終端", icon: "bi-terminal-fill", w: 4, h: 4 },
    ];

    function createEditor(options) {
        const { store, gridManager, els } = options;
        let currentVersion = 0;
        let isEditing = false;
        let isDirty = false;
        let snapshotBeforeEdit = null;
        let selectedDef = null;

        function markDirty(dirty) {
            isDirty = !!dirty;
            if (els.dirtyBadge) {
                els.dirtyBadge.classList.toggle("d-none", !isDirty);
            }
        }

        function renderPalette() {
            if (!els.paletteList) return;
            els.paletteList.textContent = "";
            WIDGET_PALETTE.forEach((item) => {
                const row = document.createElement("button");
                row.type = "button";
                row.className = "blynk-palette-item w-100 text-start";

                const left = document.createElement("span");
                const icon = document.createElement("i");
                icon.className = `bi ${item.icon} me-2 text-success`;
                left.appendChild(icon);
                left.appendChild(document.createTextNode(item.label));

                const size = document.createElement("span");
                size.className = "badge bg-light text-secondary font-mono";
                size.textContent = `${item.w}x${item.h}`;

                row.appendChild(left);
                row.appendChild(size);

                row.addEventListener("click", () => {
                    const defaultPin =
                        store.state.datastreams.length > 0 ? store.state.datastreams[0].pin : "V0";
                    const newDef = {
                        id: `w_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
                        type: item.type,
                        x: 0,
                        y: 0,
                        w: item.w,
                        h: item.h,
                        title: item.label,
                        pin: item.type === "command_terminal" ? "" : defaultPin,
                        config: {
                            color: "#23C48E",
                            unit: "",
                            min: 0,
                            max: item.type === "slider" ? 255 : 100,
                            decimals: 1,
                            on_value: "1",
                            off_value: "0",
                            step: 1,
                            default_hours: 24,
                            source: "auto",
                            series:
                                item.type === "superchart" && defaultPin
                                    ? [{ pin: defaultPin, label: defaultPin, color: "#23C48E", y_axis: "left" }]
                                    : [],
                        },
                    };
                    gridManager.addWidget(newDef);
                });

                els.paletteList.appendChild(row);
            });
        }

        function renderInspector(def) {
            selectedDef = def;
            if (!els.inspectorBody) return;
            els.inspectorBody.textContent = "";

            if (!def) {
                const hint = document.createElement("div");
                hint.className = "small text-muted";
                hint.textContent = "點擊畫布上任一元件即可調整標題、綁定 Pin、顏色與數值範圍。";
                els.inspectorBody.appendChild(hint);
                return;
            }

            const form = document.createElement("form");
            form.className = "d-flex flex-column gap-2";

            function addField(labelText, inputEl) {
                const wrap = document.createElement("div");
                const lbl = document.createElement("label");
                lbl.className = "form-label small fw-semibold mb-1";
                lbl.textContent = labelText;
                wrap.appendChild(lbl);
                wrap.appendChild(inputEl);
                form.appendChild(wrap);
            }

            const titleInput = document.createElement("input");
            titleInput.className = "form-control form-control-sm";
            titleInput.value = def.title || "";
            addField("顯示標題", titleInput);

            const pinInput = document.createElement("input");
            pinInput.className = "form-control form-control-sm font-mono";
            pinInput.value = def.pin || "";
            pinInput.placeholder = "例如 V0 / V10";
            if (def.type !== "command_terminal") {
                addField("綁定 Virtual Pin", pinInput);
            }

            const colorInput = document.createElement("input");
            colorInput.type = "color";
            colorInput.className = "form-control form-control-color form-control-sm";
            colorInput.value = (def.config && def.config.color) || "#23C48E";
            addField("主題顏色", colorInput);

            const unitInput = document.createElement("input");
            unitInput.className = "form-control form-control-sm";
            unitInput.value = (def.config && def.config.unit) || "";
            unitInput.placeholder = "°C / % / ppm";
            addField("單位", unitInput);

            const minInput = document.createElement("input");
            minInput.type = "number";
            minInput.step = "any";
            minInput.className = "form-control form-control-sm";
            minInput.value = def.config && def.config.min != null ? def.config.min : 0;

            const maxInput = document.createElement("input");
            maxInput.type = "number";
            maxInput.step = "any";
            maxInput.className = "form-control form-control-sm";
            maxInput.value = def.config && def.config.max != null ? def.config.max : 100;

            const rangeRow = document.createElement("div");
            rangeRow.className = "row g-2";
            const c1 = document.createElement("div");
            c1.className = "col-6";
            const l1 = document.createElement("label");
            l1.className = "form-label small mb-1";
            l1.textContent = "最小值";
            c1.appendChild(l1);
            c1.appendChild(minInput);

            const c2 = document.createElement("div");
            c2.className = "col-6";
            const l2 = document.createElement("label");
            l2.className = "form-label small mb-1";
            l2.textContent = "最大值";
            c2.appendChild(l2);
            c2.appendChild(maxInput);
            rangeRow.appendChild(c1);
            rangeRow.appendChild(c2);
            form.appendChild(rangeRow);

            let onValInput = null;
            let offValInput = null;
            if (def.type === "switch") {
                onValInput = document.createElement("input");
                onValInput.className = "form-control form-control-sm font-mono";
                onValInput.value = (def.config && def.config.on_value) || "1";
                addField("ON 送出值", onValInput);

                offValInput = document.createElement("input");
                offValInput.className = "form-control form-control-sm font-mono";
                offValInput.value = (def.config && def.config.off_value) || "0";
                addField("OFF 送出值", offValInput);
            }

            let seriesCheckboxes = [];
            if (def.type === "superchart") {
                const box = document.createElement("div");
                box.className = "border rounded p-2 bg-light";
                const hdr = document.createElement("div");
                hdr.className = "small fw-semibold mb-1";
                hdr.textContent = "疊合曲線 Pin";
                box.appendChild(hdr);

                const existingPins = new Set(
                    ((def.config && def.config.series) || []).map((s) => s.pin)
                );
                store.state.datastreams.forEach((ds) => {
                    const chkWrap = document.createElement("div");
                    chkWrap.className = "form-check form-check-sm";
                    const cb = document.createElement("input");
                    cb.type = "checkbox";
                    cb.className = "form-check-input";
                    cb.value = ds.pin;
                    cb.checked = existingPins.has(ds.pin);
                    const lbl = document.createElement("label");
                    lbl.className = "form-check-label small";
                    lbl.textContent = `${ds.name || ds.pin} (${ds.pin})`;
                    chkWrap.appendChild(cb);
                    chkWrap.appendChild(lbl);
                    box.appendChild(chkWrap);
                    seriesCheckboxes.push({ cb, ds });
                });
                form.appendChild(box);
            }

            const applyBtn = document.createElement("button");
            applyBtn.type = "submit";
            applyBtn.className = "btn btn-sm btn-blynk mt-2";
            applyBtn.textContent = "套用屬性";
            form.appendChild(applyBtn);

            form.addEventListener("submit", (e) => {
                e.preventDefault();
                const nextCfg = Object.assign({}, def.config || {}, {
                    color: colorInput.value,
                    unit: unitInput.value.trim(),
                    min: Number(minInput.value),
                    max: Number(maxInput.value),
                });
                if (onValInput) nextCfg.on_value = onValInput.value.trim() || "1";
                if (offValInput) nextCfg.off_value = offValInput.value.trim() || "0";
                if (def.type === "superchart" && seriesCheckboxes.length) {
                    const palette = ["#23C48E", "#3B82F6", "#F59E0B", "#8B5CF6", "#EC4899"];
                    nextCfg.series = seriesCheckboxes
                        .filter((x) => x.cb.checked)
                        .map((x, idx) => ({
                            pin: x.ds.pin,
                            label: x.ds.name || x.ds.pin,
                            color: x.ds.color || palette[idx % palette.length],
                            y_axis: idx === 1 ? "right" : "left",
                        }));
                }
                gridManager.updateWidget(def.id, {
                    title: titleInput.value.trim() || def.type,
                    pin: pinInput.value.trim(),
                    config: nextCfg,
                });
            });

            els.inspectorBody.appendChild(form);
        }

        function setEditing(enabled) {
            isEditing = !!enabled;
            if (isEditing) {
                snapshotBeforeEdit = gridManager.exportLayout();
                markDirty(false);
            }
            gridManager.setEditMode(isEditing);
            if (els.editBanner) els.editBanner.classList.toggle("d-none", !isEditing);
            if (els.palettePanel) els.palettePanel.classList.toggle("d-none", !isEditing);
            if (els.inspectorPanel) els.inspectorPanel.classList.toggle("d-none", !isEditing);
            if (els.canvasWrap) els.canvasWrap.classList.toggle("edit-mode", isEditing);
            if (els.enterEditBtn) els.enterEditBtn.classList.toggle("d-none", isEditing);
            renderInspector(null);
        }

        async function loadDeviceLayout() {
            const data = await ApiClient.json(
                `/dashboard/api/device/${encodeURIComponent(store.state.deviceMac)}/layout`
            );
            currentVersion = Number(data.version || 0);
            gridManager.loadLayout(data.layout);
            markDirty(false);
            return data;
        }

        async function saveLayout() {
            const layout = gridManager.exportLayout();
            try {
                const res = await ApiClient.json(
                    `/dashboard/api/device/${encodeURIComponent(store.state.deviceMac)}/layout`,
                    {
                        method: "PUT",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            layout,
                            expected_version: currentVersion,
                        }),
                    }
                );
                currentVersion = Number(res.version || currentVersion + 1);
                markDirty(false);
                setEditing(false);
                if (window.showToast) window.showToast("儀表板排版已儲存", "success");
            } catch (err) {
                if (window.showToast) window.showToast(`儲存失敗：${err.message}`, "danger");
            }
        }

        async function resetLayout() {
            if (!window.confirm("確定要重設為預設自動排版嗎？")) return;
            await ApiClient.json(
                `/dashboard/api/device/${encodeURIComponent(store.state.deviceMac)}/layout`,
                { method: "DELETE" }
            );
            await loadDeviceLayout();
            setEditing(false);
            if (window.showToast) window.showToast("已重設為預設排版", "info");
        }

        async function refreshTemplateSelect() {
            if (!els.templateSelect) return;
            const list = await ApiClient.json(
                `/dashboard/api/templates?chip_type=${encodeURIComponent(store.state.chipType || "")}`
            );
            els.templateSelect.textContent = "";
            const opt0 = document.createElement("option");
            opt0.value = "";
            opt0.textContent = "-- 套用樣板 --";
            els.templateSelect.appendChild(opt0);
            list.forEach((tpl) => {
                const opt = document.createElement("option");
                opt.value = String(tpl.id);
                opt.textContent = tpl.name + (tpl.chip_type ? ` (${tpl.chip_type})` : "");
                els.templateSelect.appendChild(opt);
            });
        }

        async function saveAsTemplate() {
            const name = window.prompt("請輸入新樣板名稱（例如：ESP32 溫濕度標準看板）：");
            if (!name || !name.trim()) return;
            try {
                await ApiClient.json("/dashboard/api/templates", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        name: name.trim(),
                        chip_type: store.state.chipType || "",
                        layout: gridManager.exportLayout(),
                    }),
                });
                await refreshTemplateSelect();
                if (window.showToast) window.showToast(`已另存樣板「${name.trim()}」`, "success");
            } catch (err) {
                if (window.showToast) window.showToast(`建立樣板失敗：${err.message}`, "danger");
            }
        }

        async function applySelectedTemplate() {
            if (!els.templateSelect || !els.templateSelect.value) return;
            try {
                const res = await ApiClient.json(
                    `/dashboard/api/device/${encodeURIComponent(store.state.deviceMac)}/layout/apply-template`,
                    {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ template_id: Number(els.templateSelect.value) }),
                    }
                );
                currentVersion = Number(res.version || 1);
                gridManager.loadLayout(res.layout);
                markDirty(false);
                if (window.showToast) window.showToast("已套用樣板", "success");
            } catch (err) {
                if (window.showToast) window.showToast(`套用樣板失敗：${err.message}`, "danger");
            }
        }

        window.addEventListener("beforeunload", (e) => {
            if (isEditing && isDirty) {
                e.preventDefault();
                e.returnValue = "";
            }
        });

        renderPalette();

        return {
            loadDeviceLayout,
            refreshTemplateSelect,
            setEditing,
            saveLayout,
            resetLayout,
            saveAsTemplate,
            applySelectedTemplate,
            cancelEdit() {
                if (snapshotBeforeEdit) gridManager.loadLayout(snapshotBeforeEdit);
                markDirty(false);
                setEditing(false);
            },
            onSelectWidget: renderInspector,
            onDirty: () => markDirty(true),
        };
    }

    window.BlynkDash = window.BlynkDash || {};
    window.BlynkDash.createEditor = createEditor;
})();
