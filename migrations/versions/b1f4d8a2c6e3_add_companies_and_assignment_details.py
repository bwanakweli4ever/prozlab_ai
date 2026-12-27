"""add companies and assignment details

Revision ID: b1f4d8a2c6e3
Revises: a3c9e7d1f5b2
Create Date: 2026-12-27

"""
from alembic import op
import sqlalchemy as sa


revision = "b1f4d8a2c6e3"
down_revision = "a3c9e7d1f5b2"
branch_labels = None
depends_on = None

# MySQL stores UUIDs as varchar(36) (matches PortableUUID in app models)
UUID_COL = sa.String(36)

ASSIGNMENT_COLUMNS = [
    ("brief", sa.Text()),
    ("tools_needed", sa.JSON()),
    ("is_remote", sa.Boolean()),
    ("site_address", sa.String(length=500)),
    ("contact_name", sa.String(length=120)),
    ("contact_phone", sa.String(length=40)),
    ("contact_email", sa.String(length=255)),
    ("starts_at", sa.DateTime()),
    ("ends_at", sa.DateTime()),
    ("time_zone", sa.String(length=64)),
    ("email_status", sa.String(length=20)),
    ("slack_status", sa.String(length=20)),
]


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", UUID_COL, nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("address", sa.String(length=500), nullable=True),
        sa.Column("contact_name", sa.String(length=120), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("contact_phone", sa.String(length=40), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_companies_name"),
        # Must match the tables that point here, or MySQL refuses the foreign keys
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    for table in ("service_requests", "task_assignments"):
        op.add_column(table, sa.Column("company_id", UUID_COL, nullable=True))
        op.create_foreign_key(f"fk_{table}_company_id", table, "companies", ["company_id"], ["id"])
    for name, column_type in ASSIGNMENT_COLUMNS:
        op.add_column("task_assignments", sa.Column(name, column_type, nullable=True))
    # The request form accepts phone numbers of up to 30 characters; the column held only 20
    op.alter_column(
        "service_requests", "client_phone",
        existing_type=sa.String(length=20), type_=sa.String(length=40), existing_nullable=True,
    )


def downgrade() -> None:
    # client_phone stays at 40 characters: shrinking it could cut off saved numbers
    for name, _ in reversed(ASSIGNMENT_COLUMNS):
        op.drop_column("task_assignments", name)
    for table in ("task_assignments", "service_requests"):
        op.drop_constraint(f"fk_{table}_company_id", table, type_="foreignkey")
        op.drop_column(table, "company_id")
    op.drop_table("companies")
