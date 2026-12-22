"""Remember the creator without guessing who created existing fridges."""

import sqlalchemy as sa
from alembic import op

revision = "ca40b9a2c153"
down_revision = "d5cd10d2952c"


def upgrade() -> None:
    op.add_column("fridges", sa.Column("creator_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_fridge_creator",
        "fridges",
        "users",
        ["creator_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_fridge_creator", "fridges", type_="foreignkey")
    op.drop_column("fridges", "creator_id")
