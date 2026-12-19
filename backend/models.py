from backend.core.database import Base
from backend.modules.deals.models import Deal, DealItem
from backend.modules.debts.models import Debt, DebtReturn
from backend.modules.fridges.models import Fridge
from backend.modules.history.models import HistoryEvent
from backend.modules.notifications.models import Notification
from backend.modules.presets.models import Preset, PresetItem
from backend.modules.products.models import Product
from backend.modules.recipes.models import (
    Recipe,
    RecipeCook,
    RecipeIngredient,
)
from backend.modules.shopping.models import ShoppingItem
from backend.modules.users.models import User, UserSettings

__all__ = [
    "Base",
    "Deal",
    "DealItem",
    "Debt",
    "DebtReturn",
    "Fridge",
    "HistoryEvent",
    "Product",
    "Recipe",
    "RecipeCook",
    "RecipeIngredient",
    "User",
    "UserSettings",
    "ShoppingItem",
    "Preset",
    "PresetItem",
    "Notification",
]
