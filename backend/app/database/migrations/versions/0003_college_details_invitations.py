"""College details (type, country, address) and administrator invitations.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("institutions", sa.Column("institution_type", sa.String(60), nullable=True))
    op.add_column("institutions", sa.Column("country", sa.String(120), nullable=True))
    op.add_column("institutions", sa.Column("address", sa.String(300), nullable=True))
    op.add_column("college_registration_requests", sa.Column("institution_type", sa.String(60), nullable=True))
    op.add_column("college_registration_requests", sa.Column("address", sa.String(300), nullable=True))
    op.add_column("password_reset_tokens", sa.Column("is_invitation", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("password_reset_tokens", "is_invitation")
    op.drop_column("college_registration_requests", "address")
    op.drop_column("college_registration_requests", "institution_type")
    op.drop_column("institutions", "address")
    op.drop_column("institutions", "country")
    op.drop_column("institutions", "institution_type")
