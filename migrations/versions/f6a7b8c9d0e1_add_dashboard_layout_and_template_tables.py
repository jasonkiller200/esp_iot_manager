"""Add dashboard_template and device_layout tables for Blynk-style draggable dashboards

Revision ID: f6a7b8c9d0e1
Revises: e4f5a6b7c8d9
Create Date: 2026-12-27 20:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "f6a7b8c9d0e1"
down_revision = "e4f5a6b7c8d9"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "dashboard_template" not in existing:
        op.create_table(
            "dashboard_template",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=80), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column("chip_type", sa.String(length=20), nullable=True),
            sa.Column("is_default_for_chip", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("layout_json", sa.Text(), nullable=False),
            sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("updated_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("name"),
        )
        op.create_index("ix_dashboard_template_name", "dashboard_template", ["name"], unique=True)
        op.create_index("ix_dashboard_template_chip_type", "dashboard_template", ["chip_type"], unique=False)

    if "device_layout" not in existing:
        op.create_table(
            "device_layout",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("device_mac", sa.String(length=20), nullable=False),
            sa.Column("template_id", sa.Integer(), nullable=True),
            sa.Column("layout_json", sa.Text(), nullable=False),
            sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("updated_by", sa.String(length=64), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["device_mac"], ["device.mac"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["template_id"], ["dashboard_template.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("device_mac"),
        )
        op.create_index("ix_device_layout_device_mac", "device_layout", ["device_mac"], unique=True)


def downgrade():
    op.drop_index("ix_device_layout_device_mac", table_name="device_layout")
    op.drop_table("device_layout")
    op.drop_index("ix_dashboard_template_chip_type", table_name="dashboard_template")
    op.drop_index("ix_dashboard_template_name", table_name="dashboard_template")
    op.drop_table("dashboard_template")
