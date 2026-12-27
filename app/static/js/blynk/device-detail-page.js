(function () {
    document.addEventListener("DOMContentLoaded", () => {
        const root = document.getElementById("deviceDetailRoot");
        if (!root) return;

        const initJsonEl = document.getElementById("deviceInitPayload");
        const initData = initJsonEl ? JSON.parse(initJsonEl.textContent) : {};

        const store = window.BlynkDash.createStore({
            deviceMac: root.dataset.mac,
            chipType: root.dataset.chipType || "",
            canEdit: root.dataset.canEdit === "1",
            isAdmin: root.dataset.isAdmin === "1",
            isOnline: root.dataset.online === "1",
            datastreams: initData.datastreams || [],
        });

        let editor = null;
        const gridEl = document.getElementById("blynkGrid");
        const gridManager = window.BlynkDash.createGridManager(gridEl, store, {
            onSelect: (def) => editor && editor.onSelectWidget(def),
            onDirty: () => editor && editor.onDirty(),
        });

        editor = window.BlynkDash.createEditor({
            store,
            gridManager,
            els: {
                editBanner: document.getElementById("blynkEditBanner"),
                palettePanel: document.getElementById("blynkPalettePanel"),
                paletteList: document.getElementById("blynkPaletteList"),
                inspectorPanel: document.getElementById("blynkInspectorPanel"),
                inspectorBody: document.getElementById("blynkInspectorBody"),
                canvasWrap: document.getElementById("blynkCanvasWrap"),
                enterEditBtn: document.getElementById("enterEditBtn"),
                dirtyBadge: document.getElementById("dirtyBadge"),
                templateSelect: document.getElementById("templateSelect"),
            },
        });

        // 綁定頂部與編輯列按鈕
        const bindClick = (id, fn) => {
            const el = document.getElementById(id);
            if (el) el.addEventListener("click", fn);
        };

        bindClick("enterEditBtn", () => editor.setEditing(true));
        bindClick("saveLayoutBtn", () => editor.saveLayout());
        bindClick("cancelEditBtn", () => editor.cancelEdit());
        bindClick("resetLayoutBtn", () => editor.resetLayout());
        bindClick("saveTemplateBtn", () => editor.saveAsTemplate());
        bindClick("applyTemplateBtn", () => editor.applySelectedTemplate());

        const deviceSwitch = document.getElementById("deviceSwitch");
        if (deviceSwitch) {
            deviceSwitch.addEventListener("change", (e) => {
                const target = e.target.value;
                if (target && target !== store.state.deviceMac) {
                    window.location.href = `/dashboard/device/${encodeURIComponent(target)}`;
                }
            });
        }

        // 重啟設備確認 Modal
        const rebootModalEl = document.getElementById("rebootConfirmModal");
        const rebootModal = rebootModalEl && typeof bootstrap !== "undefined" ? new bootstrap.Modal(rebootModalEl) : null;
        bindClick("rebootDeviceBtn", () => {
            if (rebootModal) rebootModal.show();
        });
        bindClick("confirmRebootBtn", async () => {
            const btn = document.getElementById("confirmRebootBtn");
            if (btn) btn.disabled = true;
            try {
                await store.rebootDevice();
                if (rebootModal) rebootModal.hide();
                if (window.showToast) window.showToast("重啟指令已下發至設備", "success");
            } catch (err) {
                if (window.showToast) window.showToast(`重啟失敗：${err.message}`, "danger");
            } finally {
                if (btn) btn.disabled = false;
            }
        });

        // 裝置狀態即時更新
        store.on("device_status", (data) => {
            const pill = document.getElementById("deviceOnlinePill");
            if (!pill) return;
            const online = !!(data.status && data.status.online);
            pill.className = `status-pill ${online ? "online" : "offline"}`;
            pill.textContent = online ? "線上" : "離線";
        });

        // 即時數據推送至所有 Widget
        store.on("data_update", (data) => {
            gridManager.notifyDataUpdate(data.pin, data.value, data.timestamp);
        });

        store.on("datastreams", (streams) => {
            streams.forEach((ds) => {
                if (ds.latest_value !== null && ds.latest_value !== undefined) {
                    gridManager.notifyDataUpdate(ds.pin, ds.latest_value, ds.latest_time);
                }
            });
        });

        // 命令紀錄分頁渲染（純 DOM API，零 innerHTML）
        function renderCommandsTable(rows) {
            const tbody = document.getElementById("commandsTableBody");
            if (!tbody) return;
            tbody.textContent = "";

            if (!rows || !rows.length) {
                const tr = document.createElement("tr");
                const td = document.createElement("td");
                td.colSpan = 6;
                td.className = "text-center text-muted py-3";
                td.textContent = "尚無命令紀錄";
                tr.appendChild(td);
                tbody.appendChild(tr);
                return;
            }

            rows.forEach((r) => {
                const tr = document.createElement("tr");
                const cells = [
                    r.created_at ? new Date(r.created_at).toLocaleString("zh-TW", { hour12: false }) : "--",
                    r.requested_by || "--",
                    r.command_type === "reboot" ? "system/reboot" : r.pin || "--",
                    r.value || "--",
                ];
                cells.forEach((txt, idx) => {
                    const td = document.createElement("td");
                    if (idx === 0) td.className = "tabular-nums small";
                    if (idx === 2) {
                        const code = document.createElement("code");
                        code.textContent = txt;
                        td.appendChild(code);
                    } else {
                        td.textContent = txt;
                    }
                    tr.appendChild(td);
                });

                const tdStatus = document.createElement("td");
                const badge = document.createElement("span");
                const st = r.status || "queued";
                badge.className =
                    st === "ack"
                        ? "badge bg-success"
                        : st === "failed"
                        ? "badge bg-danger"
                        : st === "timeout"
                        ? "badge bg-warning text-dark"
                        : st === "sent"
                        ? "badge bg-primary"
                        : "badge bg-secondary";
                badge.textContent = st.toUpperCase();
                tdStatus.appendChild(badge);
                tr.appendChild(tdStatus);

                const tdResp = document.createElement("td");
                tdResp.className = "small";
                tdResp.textContent = r.ack_message || r.error_message || "--";
                tr.appendChild(tdResp);

                tbody.appendChild(tr);
            });
        }

        store.on("commands", renderCommandsTable);

        function loadFilteredCommands() {
            const stEl = document.getElementById("commandStatusFilter");
            const tpEl = document.getElementById("commandTypeFilter");
            store.refreshCommands({
                status: stEl ? stEl.value : "",
                type: tpEl ? tpEl.value : "",
            }).catch(() => {});
        }

        bindClick("refreshCommandsBtn", loadFilteredCommands);
        ["commandStatusFilter", "commandTypeFilter"].forEach((id) => {
            const el = document.getElementById(id);
            if (el) el.addEventListener("change", loadFilteredCommands);
        });

        // 資料流編輯 Modal
        const editDsModalEl = document.getElementById("editDsModal");
        const editDsModal = editDsModalEl && typeof bootstrap !== "undefined" ? new bootstrap.Modal(editDsModalEl) : null;

        document.addEventListener("click", (e) => {
            const btn = e.target.closest(".btn-edit-ds");
            if (!btn || !editDsModal) return;
            document.getElementById("editDsId").value = btn.dataset.id;
            document.getElementById("modalPin").textContent = btn.dataset.pin;
            document.getElementById("editDsName").value = btn.dataset.name || "";
            document.getElementById("editDsUnit").value = btn.dataset.unit || "";
            document.getElementById("editDsColor").value = btn.dataset.color || "#23C48E";
            document.getElementById("editDsMin").value = btn.dataset.min || 0;
            document.getElementById("editDsMax").value = btn.dataset.max || 100;
            editDsModal.show();
        });

        bindClick("saveDsSettingsBtn", async () => {
            const id = document.getElementById("editDsId").value;
            const payload = {
                name: document.getElementById("editDsName").value,
                unit: document.getElementById("editDsUnit").value,
                color: document.getElementById("editDsColor").value,
                min_value: document.getElementById("editDsMin").value,
                max_value: document.getElementById("editDsMax").value,
            };
            try {
                await ApiClient.json(`/dashboard/datastream/${id}/edit`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                if (editDsModal) editDsModal.hide();
                if (window.showToast) window.showToast("資料流設定已更新", "success");
                await store.refreshDatastreams();
            } catch (err) {
                if (window.showToast) window.showToast(`更新失敗：${err.message}`, "danger");
            }
        });

        // 啟動載入流程
        (async () => {
            await store.refreshDatastreams().catch(() => {});
            await editor.loadDeviceLayout().catch((err) => {
                if (window.showToast) window.showToast(`載入排版失敗：${err.message}`, "danger");
            });
            await editor.refreshTemplateSelect().catch(() => {});
            await loadFilteredCommands();
            store.connectSocket();
        })();

        setInterval(() => {
            if (!document.hidden) {
                store.refreshDatastreams().catch(() => {});
                loadFilteredCommands();
            }
        }, 12000);
    });
})();
