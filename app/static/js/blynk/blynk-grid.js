(function () {
    function createGridManager(gridEl, store, callbacks) {
        const instances = new Map();
        const defsById = new Map();
        let grid = null;
        let editMode = false;
        let selectedId = null;
        let resizeDebounce = null;

        function initGridStack() {
            if (typeof GridStack === "undefined") {
                console.warn("[BlynkGrid] GridStack not loaded; using fallback CSS grid.");
                gridEl.style.display = "grid";
                gridEl.style.gridTemplateColumns = "repeat(12, 1fr)";
                gridEl.style.gap = "12px";
                return;
            }
            grid = GridStack.init(
                {
                    column: 12,
                    cellHeight: 72,
                    margin: 10,
                    float: true,
                    staticGrid: true,
                    handle: ".blynk-widget-header",
                    disableOneColumnMode: false,
                },
                gridEl
            );

            grid.on("change", () => {
                syncGeometryFromGrid();
                if (callbacks && callbacks.onDirty) callbacks.onDirty();
            });

            grid.on("resizestop", (_ev, el) => {
                const wid = el && el.getAttribute("gs-id");
                if (wid && instances.has(wid)) {
                    instances.get(wid).resize();
                }
            });
        }

        function syncGeometryFromGrid() {
            if (!grid) return;
            grid.engine.nodes.forEach((node) => {
                const def = defsById.get(node.id);
                if (def) {
                    def.x = node.x;
                    def.y = node.y;
                    def.w = node.w;
                    def.h = node.h;
                }
            });
        }

        function buildWidgetCard(def) {
            const card = document.createElement("div");
            card.className = "blynk-widget-card";
            card.dataset.widgetId = def.id;

            const header = document.createElement("div");
            header.className = "blynk-widget-header";

            const titleWrap = document.createElement("div");
            titleWrap.className = "d-flex align-items-center gap-1 min-w-0";

            const titleEl = document.createElement("span");
            titleEl.className = "blynk-widget-title";
            titleEl.textContent = def.title || def.pin || def.type;
            titleWrap.appendChild(titleEl);

            if (def.pin) {
                const pinBadge = document.createElement("span");
                pinBadge.className = "badge bg-light text-secondary font-mono";
                pinBadge.style.fontSize = "0.68rem";
                pinBadge.textContent = def.pin;
                titleWrap.appendChild(pinBadge);
            }

            const actions = document.createElement("div");
            actions.className = "blynk-widget-actions d-flex gap-1";
            actions.style.display = editMode ? "flex" : "none";

            const cfgBtn = document.createElement("button");
            cfgBtn.type = "button";
            cfgBtn.className = "btn btn-sm btn-link text-secondary p-0 px-1 btn-widget-config";
            cfgBtn.dataset.widgetId = def.id;
            cfgBtn.setAttribute("aria-label", "設定元件");
            const cfgIcon = document.createElement("i");
            cfgIcon.className = "bi bi-sliders";
            cfgBtn.appendChild(cfgIcon);

            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "btn btn-sm btn-link text-danger p-0 px-1 btn-widget-remove";
            delBtn.dataset.widgetId = def.id;
            delBtn.setAttribute("aria-label", "刪除元件");
            const delIcon = document.createElement("i");
            delIcon.className = "bi bi-trash";
            delBtn.appendChild(delIcon);

            actions.appendChild(cfgBtn);
            actions.appendChild(delBtn);

            header.appendChild(titleWrap);
            header.appendChild(actions);

            const body = document.createElement("div");
            body.className = "blynk-widget-body";

            card.appendChild(header);
            card.appendChild(body);
            return { card, body };
        }

        function mountOne(def) {
            defsById.set(def.id, def);
            const { card, body } = buildWidgetCard(def);

            if (grid) {
                const itemEl = document.createElement("div");
                itemEl.className = "grid-stack-item";
                itemEl.setAttribute("gs-id", def.id);
                itemEl.setAttribute("gs-x", String(def.x));
                itemEl.setAttribute("gs-y", String(def.y));
                itemEl.setAttribute("gs-w", String(def.w));
                itemEl.setAttribute("gs-h", String(def.h));

                const content = document.createElement("div");
                content.className = "grid-stack-item-content";
                content.appendChild(card);
                itemEl.appendChild(content);
                grid.addWidget(itemEl);
            } else {
                const wrap = document.createElement("div");
                wrap.style.gridColumn = `span ${Math.min(12, Math.max(2, def.w || 3))}`;
                wrap.style.minHeight = `${(def.h || 2) * 72}px`;
                wrap.dataset.widgetId = def.id;
                wrap.appendChild(card);
                gridEl.appendChild(wrap);
            }

            const inst = window.BlynkDash.createWidgetInstance(def, store, card);
            inst.mount(body);
            instances.set(def.id, inst);

            // 若已有最新快取值，立即灌入
            if (def.pin && store.state.latestByPin[def.pin]) {
                const latest = store.state.latestByPin[def.pin];
                inst.setLatest(def.pin, latest.value, latest.timestamp);
            }
        }

        function clearAll() {
            instances.forEach((inst) => inst.destroy());
            instances.clear();
            defsById.clear();
            if (grid) {
                grid.removeAll(true);
            } else {
                gridEl.textContent = "";
            }
        }

        function loadLayout(layoutObj) {
            clearAll();
            const list = (layoutObj && layoutObj.widgets) || [];
            list.forEach((w) => mountOne(JSON.parse(JSON.stringify(w))));
            applyEditModeUI();
        }

        function addWidget(def) {
            mountOne(def);
            selectWidget(def.id);
            if (callbacks && callbacks.onDirty) callbacks.onDirty();
        }

        function removeWidget(id) {
            const inst = instances.get(id);
            if (inst) inst.destroy();
            instances.delete(id);
            defsById.delete(id);

            if (grid) {
                const el = gridEl.querySelector(`.grid-stack-item[gs-id="${CSS.escape(id)}"]`);
                if (el) grid.removeWidget(el, true);
            } else {
                const el = gridEl.querySelector(`[data-widget-id="${CSS.escape(id)}"]`);
                if (el) el.remove();
            }

            if (selectedId === id) {
                selectedId = null;
                if (callbacks && callbacks.onSelect) callbacks.onSelect(null);
            }
            if (callbacks && callbacks.onDirty) callbacks.onDirty();
        }

        function updateWidget(id, updatedDef) {
            syncGeometryFromGrid();
            const existing = defsById.get(id);
            if (!existing) return;
            const merged = Object.assign({}, existing, updatedDef, {
                x: existing.x,
                y: existing.y,
                w: existing.w,
                h: existing.h,
            });
            // 重新掛載該單一元件以套用新設定
            removeWidget(id);
            mountOne(merged);
            selectWidget(id);
            if (callbacks && callbacks.onDirty) callbacks.onDirty();
        }

        function selectWidget(id) {
            selectedId = id;
            gridEl.querySelectorAll(".blynk-widget-card").forEach((c) => {
                c.classList.toggle("is-selected", c.dataset.widgetId === id && editMode);
            });
            if (callbacks && callbacks.onSelect) {
                callbacks.onSelect(id ? defsById.get(id) || null : null);
            }
        }

        function applyEditModeUI() {
            if (grid) {
                grid.setStatic(!editMode);
            }
            gridEl.querySelectorAll(".blynk-widget-actions").forEach((el) => {
                el.style.display = editMode ? "flex" : "none";
            });
            if (!editMode) {
                selectWidget(null);
            }
        }

        function setEditMode(enabled) {
            editMode = !!enabled;
            applyEditModeUI();
        }

        function exportLayout() {
            syncGeometryFromGrid();
            return {
                schema_version: 1,
                columns: 12,
                cell_height: 72,
                widgets: Array.from(defsById.values()),
            };
        }

        function notifyDataUpdate(pin, value, timestamp) {
            instances.forEach((inst) => inst.setLatest(pin, value, timestamp));
        }

        // 事件委派：避免每個 widget 重複綁定監聽器
        gridEl.addEventListener("click", (e) => {
            if (!editMode) return;
            const removeBtn = e.target.closest(".btn-widget-remove");
            if (removeBtn) {
                e.stopPropagation();
                removeWidget(removeBtn.dataset.widgetId);
                return;
            }
            const cfgBtn = e.target.closest(".btn-widget-config");
            if (cfgBtn) {
                e.stopPropagation();
                selectWidget(cfgBtn.dataset.widgetId);
                return;
            }
            const card = e.target.closest(".blynk-widget-card");
            if (card) {
                selectWidget(card.dataset.widgetId);
            }
        });

        window.addEventListener("resize", () => {
            if (resizeDebounce) clearTimeout(resizeDebounce);
            resizeDebounce = setTimeout(() => {
                instances.forEach((inst) => inst.resize());
            }, 150);
        });

        initGridStack();

        return {
            loadLayout,
            addWidget,
            removeWidget,
            updateWidget,
            selectWidget,
            setEditMode,
            exportLayout,
            notifyDataUpdate,
        };
    }

    window.BlynkDash = window.BlynkDash || {};
    window.BlynkDash.createGridManager = createGridManager;
})();
