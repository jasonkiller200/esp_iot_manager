"""Initial baseline tables for clean PostgreSQL/SQLite deployment

Revision ID: 0000_initial_tables
Revises:
Create Date: 2026-03-01 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "0000_initial_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "device" not in existing:
        op.create_table(
            "device",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("mac", sa.String(length=20), nullable=False),
            sa.Column("ip", sa.String(length=20), nullable=True),
            sa.Column("version", sa.String(length=20), nullable=True),
            sa.Column("last_seen", sa.DateTime(), nullable=True),
            sa.Column("chip_type", sa.String(length=20), nullable=True),
            sa.Column("pending_update", sa.Boolean(), nullable=True),
            sa.Column("target_version", sa.String(length=20), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("mac"),
        )

    if "firmware" not in existing:
        op.create_table(
            "firmware",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("filename", sa.String(length=128), nullable=False),
            sa.Column("version", sa.String(length=20), nullable=False),
            sa.Column("chip_type", sa.String(length=20), nullable=True),
            sa.Column("description", sa.String(length=200), nullable=True),
            sa.Column("uploaded_at", sa.DateTime(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )

    if "data_stream" not in existing:
        op.create_table(
            "data_stream",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("device_mac", sa.String(length=20), nullable=False),
            sa.Column("pin", sa.String(length=10), nullable=False),
            sa.Column("name", sa.String(length=50), nullable=True),
            sa.Column("data_type", sa.String(length=20), nullable=True),
            sa.Column("min_value", sa.Float(), nullable=True),
            sa.Column("max_value", sa.Float(), nullable=True),
            sa.Column("unit", sa.String(length=20), nullable=True),
            sa.ForeignKeyConstraint(["device_mac"], ["device.mac"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("device_mac", "pin", name="_device_pin_uc"),
        )

    if "data_point" not in existing:
        op.create_table(
            "data_point",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("device_mac", sa.String(length=20), nullable=False),
            sa.Column("pin", sa.String(length=10), nullable=False),
            sa.Column("value", sa.String(length=100), nullable=True),
            sa.Column("timestamp", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["device_mac"], ["device.mac"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "hourly_aggregate" not in existing:
        op.create_table(
            "hourly_aggregate",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("device_mac", sa.String(length=20), nullable=False),
            sa.Column("pin", sa.String(length=10), nullable=False),
            sa.Column("hour_bucket", sa.DateTime(), nullable=False),
            sa.Column("count", sa.Integer(), nullable=True),
            sa.Column("min_value", sa.Float(), nullable=True),
            sa.Column("max_value", sa.Float(), nullable=True),
            sa.Column("avg_value", sa.Float(), nullable=True),
            sa.Column("last_value", sa.String(length=100), nullable=True),
            sa.ForeignKeyConstraint(["device_mac"], ["device.mac"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "device_mac", "pin", "hour_bucket", name="_device_pin_hour_uc"
            ),
        )


def downgrade():
    op.drop_table("hourly_aggregate")
    op.drop_table("data_point")
    op.drop_table("data_stream")
    op.drop_table("firmware")
    op.drop_table("device")
