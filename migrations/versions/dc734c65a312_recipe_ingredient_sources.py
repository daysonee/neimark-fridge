"""Store the source of each saved ingredient."""

import sqlalchemy as sa
from alembic import op

revision = "dc734c65a312"
down_revision = "ca40b9a2c153"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recipe_ingredients",
        sa.Column("status", sa.String(20), nullable=False, server_default="own"),
    )
    op.alter_column("recipe_ingredients", "product_id", nullable=True)
    op.create_check_constraint(
        "ck_recipe_ingredients_source",
        "recipe_ingredients",
        "(status = 'purchase' AND product_id IS NULL) OR "
        "(status IN ('own', 'neighbor_request') AND product_id IS NOT NULL)",
    )


def downgrade() -> None:
    # Старый формат не позволяет сохранить покупки и отличить чужие партии.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM recipe_ingredients WHERE status <> 'own') THEN
                RAISE EXCEPTION 'Cannot downgrade recipes with non-owned ingredients';
            END IF;
        END $$;
    """)
    op.drop_constraint(
        "ck_recipe_ingredients_source", "recipe_ingredients", type_="check"
    )
    op.alter_column("recipe_ingredients", "product_id", nullable=False)
    op.drop_column("recipe_ingredients", "status")
