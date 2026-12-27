from werkzeug.security import generate_password_hash, check_password_hash
from app import db
from app.time_utils import now_taipei_naive, format_taipei_iso


class User(db.Model):
    __tablename__ = "users"

    VALID_ROLES = ("viewer", "operator", "admin")
    ROLE_LEVEL = {
        "viewer": 1,
        "operator": 2,
        "admin": 3,
    }

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="viewer", index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=now_taipei_naive)
    last_login_at = db.Column(db.DateTime, nullable=True)

    def set_password(self, raw_password):
        if not raw_password or len(raw_password) < 8:
            raise ValueError("密碼長度至少需要 8 個字元")
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        if not raw_password or not self.password_hash:
            return False
        return check_password_hash(self.password_hash, raw_password)

    def has_role(self, min_role):
        if not self.is_active:
            return False
        current_level = self.ROLE_LEVEL.get(self.role, 0)
        required_level = self.ROLE_LEVEL.get(min_role, 99)
        return current_level >= required_level

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": format_taipei_iso(self.created_at),
            "last_login_at": format_taipei_iso(self.last_login_at),
        }

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"
