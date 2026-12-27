"""Blynk 風格自由排版 JSON Schema 嚴格校驗器與自動預設排版生成器。"""

import json
import re

MAX_LAYOUT_BYTES = 65536
MAX_WIDGETS = 50
MAX_SERIES_PER_CHART = 8

ALLOWED_WIDGET_TYPES = {
    "value",
    "gauge",
    "progress",
    "led",
    "switch",
    "slider",
    "button",
    "line",
    "bar",
    "area",
    "superchart",
    "command_terminal",
}

PIN_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{1,20}$")
ID_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{1,48}$")
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
CONTROL_VAL_PATTERN = re.compile(r"^-?\d+(\.\d+)?$")
ALLOWED_CONTROL_STRINGS = {"ON", "OFF", "HIGH", "LOW", "TRUE", "FALSE"}


class LayoutValidationError(ValueError):
    pass


def _validate_control_str(value, field_name):
    text = str(value).strip()
    if not text or len(text) > 32:
        raise LayoutValidationError(f"{field_name} 長度不合法")
    if CONTROL_VAL_PATTERN.match(text) or text.upper() in ALLOWED_CONTROL_STRINGS:
        return text
    raise LayoutValidationError(f"{field_name} 包含不允許的控制值: {text}")


def _to_int(val, field_name, min_v, max_v):
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise LayoutValidationError(f"{field_name} 必須為整數")
    iv = int(val)
    if iv < min_v or iv > max_v:
        raise LayoutValidationError(f"{field_name} 超出允許範圍 ({min_v}..{max_v})")
    return iv


def _to_float(val, default):
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _sanitize_color(val, default="#23C48E"):
    text = str(val or "").strip()
    if COLOR_PATTERN.match(text):
        return text
    return default


def validate_and_normalize_layout(raw_layout):
    """校驗並正規化排版字典，不合規則拋出 LayoutValidationError。"""
    if not isinstance(raw_layout, dict):
        raise LayoutValidationError("layout 必須為 JSON 物件")

    serialized = json.dumps(raw_layout, ensure_ascii=False)
    if len(serialized.encode("utf-8")) > MAX_LAYOUT_BYTES:
        raise LayoutValidationError(f"layout 超過大小上限 ({MAX_LAYOUT_BYTES} bytes)")

    columns = _to_int(raw_layout.get("columns", 12), "columns", 12, 12)
    cell_height = _to_int(raw_layout.get("cell_height", 72), "cell_height", 48, 140)
    raw_widgets = raw_layout.get("widgets", [])

    if not isinstance(raw_widgets, list):
        raise LayoutValidationError("widgets 必須為陣列")
    if len(raw_widgets) > MAX_WIDGETS:
        raise LayoutValidationError(f"widgets 數量不可超過 {MAX_WIDGETS}")

    seen_ids = set()
    normalized_widgets = []

    for idx, item in enumerate(raw_widgets):
        if not isinstance(item, dict):
            raise LayoutValidationError(f"widgets[{idx}] 必須為物件")

        wid = str(item.get("id") or f"w_{idx + 1}").strip()
        if not ID_PATTERN.match(wid):
            raise LayoutValidationError(f"widgets[{idx}].id 格式不合法")
        if wid in seen_ids:
            raise LayoutValidationError(f"重複的 widget id: {wid}")
        seen_ids.add(wid)

        wtype = str(item.get("type") or "").strip().lower()
        if wtype not in ALLOWED_WIDGET_TYPES:
            raise LayoutValidationError(f"不支援的 widget type: {wtype}")

        x = _to_int(item.get("x", 0), f"widgets[{idx}].x", 0, columns - 1)
        y = _to_int(item.get("y", 0), f"widgets[{idx}].y", 0, 200)
        w = _to_int(item.get("w", 3), f"widgets[{idx}].w", 1, columns)
        h = _to_int(item.get("h", 2), f"widgets[{idx}].h", 1, 20)
        if x + w > columns:
            raise LayoutValidationError(f"widgets[{idx}] x + w 超過欄位數 {columns}")

        title = str(item.get("title") or "").strip()[:60]
        pin = str(item.get("pin") or "").strip()
        if pin and not PIN_PATTERN.match(pin):
            raise LayoutValidationError(f"widgets[{idx}].pin 格式不合法")

        raw_cfg = item.get("config") or {}
        if not isinstance(raw_cfg, dict):
            raise LayoutValidationError(f"widgets[{idx}].config 必須為物件")

        cfg = {
            "color": _sanitize_color(raw_cfg.get("color"), "#23C48E"),
            "unit": str(raw_cfg.get("unit") or "").strip()[:20],
            "min": _to_float(raw_cfg.get("min"), 0.0),
            "max": _to_float(raw_cfg.get("max"), 100.0),
            "decimals": _to_int(raw_cfg.get("decimals", 1), f"widgets[{idx}].config.decimals", 0, 4),
        }

        if wtype == "switch":
            cfg["on_value"] = _validate_control_str(raw_cfg.get("on_value", "1"), "on_value")
            cfg["off_value"] = _validate_control_str(raw_cfg.get("off_value", "0"), "off_value")
        elif wtype == "slider":
            cfg["step"] = max(0.1, _to_float(raw_cfg.get("step"), 1.0))
        elif wtype == "button":
            cfg["press_value"] = _validate_control_str(raw_cfg.get("press_value", "1"), "press_value")
            cfg["label"] = str(raw_cfg.get("label") or title or "觸發").strip()[:32]
            cfg["confirm"] = bool(raw_cfg.get("confirm", False))
        elif wtype == "led":
            cfg["on_threshold"] = _to_float(raw_cfg.get("on_threshold"), 0.5)
        elif wtype in ("superchart", "line", "bar", "area"):
            cfg["default_hours"] = _to_int(raw_cfg.get("default_hours", 24), "default_hours", 1, 720)
            source = str(raw_cfg.get("source") or "auto").strip().lower()
            cfg["source"] = source if source in ("auto", "raw", "hourly") else "auto"
            raw_series = raw_cfg.get("series") or []
            if not isinstance(raw_series, list):
                raise LayoutValidationError("superchart.series 必須為陣列")
            if len(raw_series) > MAX_SERIES_PER_CHART:
                raise LayoutValidationError(f"單張圖表最多 {MAX_SERIES_PER_CHART} 條曲線")
            series = []
            for s_idx, s in enumerate(raw_series):
                if not isinstance(s, dict):
                    continue
                s_pin = str(s.get("pin") or "").strip()
                if not s_pin or not PIN_PATTERN.match(s_pin):
                    raise LayoutValidationError(f"series[{s_idx}].pin 格式不合法")
                y_axis = "right" if s.get("y_axis") == "right" else "left"
                series.append(
                    {
                        "pin": s_pin,
                        "label": str(s.get("label") or s_pin).strip()[:40],
                        "color": _sanitize_color(s.get("color"), "#23C48E"),
                        "y_axis": y_axis,
                    }
                )
            cfg["series"] = series

        normalized_widgets.append(
            {
                "id": wid,
                "type": wtype,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "title": title,
                "pin": pin,
                "config": cfg,
            }
        )

    return {
        "schema_version": 1,
        "columns": columns,
        "cell_height": cell_height,
        "widgets": normalized_widgets,
    }


def build_auto_layout(datastreams):
    """當設備尚未自訂排版與樣板時，依現有 DataStream 自動產生美觀的 Blynk 預設看板。"""
    widgets = []
    palette = ["#23C48E", "#3B82F6", "#F59E0B", "#8B5CF6", "#EC4899", "#06B6D4"]

    # 上排：每個 DataStream 放一張 Value / Gauge 卡（每列 4 張，每張 w=3）
    cursor_x = 0
    cursor_y = 0
    for idx, ds in enumerate(datastreams[:8]):
        color = _sanitize_color(ds.color, palette[idx % len(palette)])
        wtype = "gauge" if idx < 2 and ds.data_type in ("double", "integer", None) else "value"
        h = 3 if wtype == "gauge" else 2
        if cursor_x + 3 > 12:
            cursor_x = 0
            cursor_y += 3
        widgets.append(
            {
                "id": f"auto_{ds.pin.lower()}_{idx}",
                "type": wtype,
                "x": cursor_x,
                "y": cursor_y,
                "w": 3,
                "h": h,
                "title": ds.name or ds.pin,
                "pin": ds.pin,
                "config": {
                    "color": color,
                    "unit": ds.unit or "",
                    "min": float(ds.min_value) if ds.min_value is not None else 0.0,
                    "max": float(ds.max_value) if ds.max_value is not None else 100.0,
                    "decimals": 1 if ds.data_type != "integer" else 0,
                },
            }
        )
        cursor_x += 3

    chart_y = cursor_y + 3 if datastreams else 0

    # 中排：若有多個 DataStream，自動放一張多曲線 SuperChart
    if datastreams:
        series = []
        for idx, ds in enumerate(datastreams[:4]):
            series.append(
                {
                    "pin": ds.pin,
                    "label": ds.name or ds.pin,
                    "color": _sanitize_color(ds.color, palette[idx % len(palette)]),
                    "y_axis": "right" if idx == 1 else "left",
                }
            )
        widgets.append(
            {
                "id": "auto_superchart",
                "type": "superchart",
                "x": 0,
                "y": chart_y,
                "w": 8,
                "h": 4,
                "title": "即時趨勢總覽 (SuperChart)",
                "pin": datastreams[0].pin,
                "config": {
                    "color": "#23C48E",
                    "unit": "",
                    "min": 0.0,
                    "max": 100.0,
                    "decimals": 1,
                    "default_hours": 24,
                    "source": "auto",
                    "series": series,
                },
            }
        )
        # 右側放 Command Terminal
        widgets.append(
            {
                "id": "auto_terminal",
                "type": "command_terminal",
                "x": 8,
                "y": chart_y,
                "w": 4,
                "h": 4,
                "title": "遠端控制終端",
                "pin": "",
                "config": {
                    "color": "#23C48E",
                    "unit": "",
                    "min": 0.0,
                    "max": 100.0,
                    "decimals": 0,
                },
            }
        )
    else:
        widgets.append(
            {
                "id": "auto_terminal",
                "type": "command_terminal",
                "x": 0,
                "y": 0,
                "w": 6,
                "h": 4,
                "title": "遠端控制終端",
                "pin": "",
                "config": {
                    "color": "#23C48E",
                    "unit": "",
                    "min": 0.0,
                    "max": 100.0,
                    "decimals": 0,
                },
            }
        )

    return {
        "schema_version": 1,
        "columns": 12,
        "cell_height": 72,
        "widgets": widgets,
    }
