from app import db
from app.time_utils import now_taipei_naive


class Firmware(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(128), nullable=False)
    version = db.Column(db.String(20), nullable=False)
    chip_type = db.Column(db.String(20), nullable=False, default="ESP8266")
    description = db.Column(db.String(200))
    sha256 = db.Column(db.String(64), nullable=True)
    file_size = db.Column(db.Integer, nullable=True)
    uploaded_at = db.Column(db.DateTime, default=now_taipei_naive)
    is_active = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.Index("idx_firmware_chip_active", "chip_type", "is_active"),
    )

    def __repr__(self):
        return f"<Firmware {self.version} ({self.chip_type})>"
