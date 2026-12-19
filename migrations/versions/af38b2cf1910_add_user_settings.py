import sqlalchemy as sa
from alembic import op

revision: str = "af38b2cf1910"
down_revision: str = "b53fc2312173"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "user_settings",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "default_visibility",
            sa.String(10),
            server_default="private",
            nullable=False,
        ),
        sa.Column("default_expiry_days", sa.Integer(), nullable=True),
        sa.Column(
            "allow_neighbor_products",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "allow_extra_purchases",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "prioritize_expiring", sa.Boolean(), server_default="true", nullable=False
        ),
        sa.Column("servings", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "max_cooking_minutes", sa.Integer(), server_default="60", nullable=False
        ),
        sa.Column("notify_expiry", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("notify_deals", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "notify_debt_returns", sa.Boolean(), server_default="true", nullable=False
        ),
        sa.Column(
            "expiry_notification_days", sa.Integer(), server_default="2", nullable=False
        ),
        sa.CheckConstraint(
            "default_visibility IN ('private', 'public')",
            name="ck_user_settings_default_visibility",
        ),
        sa.CheckConstraint(
            "default_expiry_days BETWEEN 1 AND 365",
            name="ck_user_settings_default_expiry_days",
        ),
        sa.CheckConstraint(
            "servings BETWEEN 1 AND 6", name="ck_user_settings_servings"
        ),
        sa.CheckConstraint(
            "max_cooking_minutes BETWEEN 5 AND 180",
            name="ck_user_settings_max_cooking_minutes",
        ),
        sa.CheckConstraint(
            "expiry_notification_days BETWEEN 0 AND 30",
            name="ck_user_settings_expiry_notification_days",
        ),
    )


def downgrade() -> None:
    op.drop_table("user_settings")
