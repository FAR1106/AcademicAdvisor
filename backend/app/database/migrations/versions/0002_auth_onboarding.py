"""Authentication and onboarding: email domains table, profiles, registration requests,
email verification, password reset, sessions and refresh tokens, demo flags.

Revision ID: 0002
Revises: 0001
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "college_email_domains",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("institution_id", sa.Integer(), sa.ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("domain", sa.String(253), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("domain", name="uq_college_email_domains_domain"),
    )
    op.create_index("ix_college_email_domains_institution_id", "college_email_domains", ["institution_id"])

    op.add_column("institutions", sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("institutions", sa.Column("website", sa.String(300), nullable=True))
    op.create_index("ix_institutions_is_demo", "institutions", ["is_demo"])
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_users_is_demo", "users", ["is_demo"])

    # Existing domains move to their own table; existing accounts were created by administrators, so count as verified.
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, allowed_email_domains, created_at FROM institutions")).fetchall()
    seen: set[str] = set()
    for inst_id, raw, created in rows:
        domains = raw if isinstance(raw, list) else json.loads(raw or "[]")
        for d in domains:
            d = str(d).strip().lower()
            if d and d not in seen:
                seen.add(d)
                conn.execute(sa.text("INSERT INTO college_email_domains (institution_id, domain, created_at) VALUES (:i, :d, :c)"),
                             {"i": inst_id, "d": d, "c": created})
    conn.execute(sa.text("UPDATE users SET email_verified_at = created_at WHERE email_verified_at IS NULL"))
    op.drop_column("institutions", "allowed_email_domains")

    op.create_table(
        "student_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("institution_id", sa.Integer(), sa.ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_number", sa.String(60), nullable=True),
        sa.UniqueConstraint("institution_id", "student_number", name="uq_student_number_per_institution"),
    )
    op.create_index("ix_student_profiles_institution_id", "student_profiles", ["institution_id"])
    op.create_table(
        "college_admin_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("institution_id", sa.Integer(), sa.ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("designation", sa.String(120), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
    )
    op.create_index("ix_college_admin_profiles_institution_id", "college_admin_profiles", ["institution_id"])
    # Profiles for existing accounts.
    conn.execute(sa.text(
        "INSERT INTO student_profiles (user_id, institution_id) SELECT u.id, u.institution_id FROM users u "
        "JOIN roles r ON r.id = u.role_id WHERE r.name = 'student' AND u.institution_id IS NOT NULL"))
    conn.execute(sa.text(
        "INSERT INTO college_admin_profiles (user_id, institution_id) SELECT u.id, u.institution_id FROM users u "
        "JOIN roles r ON r.id = u.role_id WHERE r.name = 'college_admin' AND u.institution_id IS NOT NULL"))

    op.create_table(
        "college_registration_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("institution_name", sa.String(200), nullable=False),
        sa.Column("website", sa.String(300), nullable=True),
        sa.Column("city", sa.String(120), nullable=True),
        sa.Column("country", sa.String(120), nullable=True),
        sa.Column("allowed_email_domains", sa.JSON(), nullable=False),
        sa.Column("admin_full_name", sa.String(200), nullable=False),
        sa.Column("admin_email", sa.String(255), nullable=False),
        sa.Column("designation", sa.String(120), nullable=False),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("verification_notes", sa.Text(), nullable=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column("institution_id", sa.Integer(), sa.ForeignKey("institutions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_college_registration_requests_status", "college_registration_requests", ["status"])
    op.create_index("ix_college_registration_requests_admin_email", "college_registration_requests", ["admin_email"])

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("college_registration_requests.id", ondelete="CASCADE"), nullable=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_email_verification_lookup", "email_verification_tokens", ["email", "purpose"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("user_agent", sa.String(300), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_reason", sa.String(40), nullable=True),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("user_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_refresh_tokens_session_id", "refresh_tokens", ["session_id"])


def downgrade() -> None:
    op.drop_table("refresh_tokens")
    op.drop_table("user_sessions")
    op.drop_table("password_reset_tokens")
    op.drop_table("email_verification_tokens")
    op.drop_table("college_registration_requests")
    op.drop_table("college_admin_profiles")
    op.drop_table("student_profiles")
    op.add_column("institutions", sa.Column("allowed_email_domains", sa.JSON(), nullable=True))
    conn = op.get_bind()
    for inst_id, in conn.execute(sa.text("SELECT id FROM institutions")).fetchall():
        domains = [r[0] for r in conn.execute(sa.text("SELECT domain FROM college_email_domains WHERE institution_id = :i ORDER BY id"), {"i": inst_id})]
        conn.execute(sa.text("UPDATE institutions SET allowed_email_domains = :d WHERE id = :i"), {"d": json.dumps(domains), "i": inst_id})
    op.drop_index("ix_users_is_demo", "users")
    op.drop_column("users", "is_demo")
    op.drop_column("users", "email_verified_at")
    op.drop_index("ix_institutions_is_demo", "institutions")
    op.drop_column("institutions", "website")
    op.drop_column("institutions", "is_demo")
    op.drop_table("college_email_domains")
