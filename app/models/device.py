from app import db
from app.time_utils import now_taipei_naive, ensure_taipei_naive


class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    mac = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(50))  # 設備名稱 (自定義)
    ip = db.Column(db.String(20))
    version = db.Column(db.String(20))
    last_seen = db.Column(db.DateTime, default=now_taipei_naive, index=True)
    chip_type = db.Column(db.String(20))
    pending_update = db.Column(db.Boolean, default=False)
    target_version = db.Column(db.String(20), nullable=True)

    def is_online(self, timeout_minutes=5):
        """判斷設備是否在線（預設 5 分鐘內有活動視為在線，統一台灣時間比較）"""
        if not self.last_seen:
            return False
        last_seen = ensure_taipei_naive(self.last_seen)
        now = now_taipei_naive()
        return (now - last_seen).total_seconds() < timeout_minutes * 60

    def __repr__(self):
        return f"<Device {self.mac} @ {self.ip}>"
