"""Add users RBAC table, firmware sha256/file_size, and performance indexes

Revision ID: e4f5a6b7c8d9
Revises: d3cd6889471b
Create Date: 2026-12-27 19:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "e4f5a6b7c8d9"
down_revision = "d3cd6889471b"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "users" not in existing_tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("password_hash", sa.String(length=256), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False, server_default="viewer"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("last_login_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("username"),
        )
        op.create_index("ix_users_username", "users", ["username"], unique=True)
        op.create_index("ix_users_role", "users", ["role"], unique=False)

    fw_cols = {c["name"] for c in inspector.get_columns("firmware")}
    with op.batch_alter_table("firmware", schema=None) as batch_op:
        if "sha256" not in fw_cols:
            batch_op.add_column(sa.Column("sha256", sa.String(length=64), nullable=True))
        if "file_size" not in fw_cols:
            batch_op.add_column(sa.Column("file_size", sa.Integer(), nullable=True))
        batch_op.create_index("idx_firmware_chip_active", ["chip_type", "is_active"], unique=False)

    dev_indexes = {idx["name"] for idx in inspector.get_indexes("device")}
    if "ix_device_last_seen" not in dev_indexes:
        op.create_index("ix_device_last_seen", "device", ["last_seen"], unique=False)


def downgrade():
    op.drop_index("ix_device_last_seen", table_name="device")
    with op.batch_alter_table("firmware", schema=None) as batch_op:
        batch_op.drop_index("idx_firmware_chip_active")
        batch_op.drop_column("file_size")
        batch_op.drop_column("sha256")
    op.drop_index("ix_users_role", table_name="users")
    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")
