from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base


class Recipe(Base):
    """Сохранённый рецепт пользователя"""

    __tablename__ = "recipes"
    __table_args__ = (
        CheckConstraint(
            "servings BETWEEN 1 AND 6",
            name="ck_recipes_servings",
        ),
        CheckConstraint(
            "cooking_minutes BETWEEN 1 AND 180",
            name="ck_recipes_cooking_minutes",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    title: Mapped[str] = mapped_column(String(150))
    servings: Mapped[int] = mapped_column(Integer)
    cooking_minutes: Mapped[int] = mapped_column(Integer)
    steps: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    ingredients: Mapped[list[RecipeIngredient]] = relationship(
        back_populates="recipe",
        cascade="all, delete-orphan",
        order_by="RecipeIngredient.id",
        lazy="raise",
    )


class RecipeIngredient(Base):
    """Ингредиент сохранённого рецепта"""

    __tablename__ = "recipe_ingredients"
    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_recipe_ingredients_quantity",
        ),
        CheckConstraint(
            "unit IN ('g', 'ml', 'pcs')",
            name="ck_recipe_ingredients_unit",
        ),
        CheckConstraint(
            "unit != 'pcs' OR quantity = trunc(quantity)",
            name="ck_recipe_ingredients_whole_pieces",
        ),
        CheckConstraint(
            "(status = 'purchase' AND product_id IS NULL) OR "
            "(status IN ('own', 'neighbor_request') AND product_id IS NOT NULL)",
            name="ck_recipe_ingredients_source",
        ),
        UniqueConstraint(
            "recipe_id",
            "product_id",
            name="uq_recipe_ingredients_product",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    recipe_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("recipes.id", ondelete="CASCADE"),
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), server_default="own")
    product_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
    )
    product_name: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit: Mapped[str] = mapped_column(String(10))
    recipe: Mapped[Recipe] = relationship(
        back_populates="ingredients",
    )


class RecipeCook(Base):
    """Подтверждённое приготовление рецепта"""

    __tablename__ = "recipe_cooks"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    recipe_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("recipes.id"),
        index=True,
    )
    request_id: Mapped[UUID] = mapped_column(
        Uuid,
        unique=True,
    )
    quantities: Mapped[dict[str, str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
