import json
from app import db
from app.time_utils import now_taipei_naive, format_taipei_iso


class DashboardTemplate(db.Model):
    """可重用的 Blynk 風格設備儀表板樣板（支援依 chip_type 設為預設）"""

    __tablename__ = "dashboard_template"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False, index=True)
    description = db.Column(db.String(255), default="")
    chip_type = db.Column(db.String(20), nullable=True, index=True)
    is_default_for_chip = db.Column(db.Boolean, nullable=False, default=False)
    layout_json = db.Column(db.Text, nullable=False)
    schema_version = db.Column(db.Integer, nullable=False, default=1)
    updated_by = db.Column(db.String(64), default="system")
    created_at = db.Column(db.DateTime, nullable=False, default=now_taipei_naive)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=now_taipei_naive,
        onupdate=now_taipei_naive,
    )

    def get_layout(self):
        try:
            return json.loads(self.layout_json)
        except (TypeError, ValueError):
            return {"schema_version": 1, "columns": 12, "cell_height": 72, "widgets": []}

    def to_dict(self, include_layout=True):
        data = {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",
            "chip_type": self.chip_type,
            "is_default_for_chip": bool(self.is_default_for_chip),
            "schema_version": self.schema_version,
            "updated_by": self.updated_by,
            "created_at": format_taipei_iso(self.created_at),
            "updated_at": format_taipei_iso(self.updated_at),
        }
        if include_layout:
            data["layout"] = self.get_layout()
        return data


class DeviceLayout(db.Model):
    """單一設備專屬的自由拖拉排版（含樂觀鎖 version 防多人覆寫）"""

    __tablename__ = "device_layout"

    id = db.Column(db.Integer, primary_key=True)
    device_mac = db.Column(
        db.String(20),
        db.ForeignKey("device.mac", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    template_id = db.Column(
        db.Integer,
        db.ForeignKey("dashboard_template.id", ondelete="SET NULL"),
        nullable=True,
    )
    layout_json = db.Column(db.Text, nullable=False)
    schema_version = db.Column(db.Integer, nullable=False, default=1)
    version = db.Column(db.Integer, nullable=False, default=1)
    updated_by = db.Column(db.String(64), default="system")
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=now_taipei_naive,
        onupdate=now_taipei_naive,
    )

    def get_layout(self):
        try:
            return json.loads(self.layout_json)
        except (TypeError, ValueError):
            return {"schema_version": 1, "columns": 12, "cell_height": 72, "widgets": []}

    def to_dict(self):
        return {
            "device_mac": self.device_mac,
            "template_id": self.template_id,
            "source": "device",
            "version": self.version,
            "schema_version": self.schema_version,
            "updated_by": self.updated_by,
            "updated_at": format_taipei_iso(self.updated_at),
            "layout": self.get_layout(),
        }
