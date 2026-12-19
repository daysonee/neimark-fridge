from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.core.database import engine
from backend.modules.ai.router import router as ai_router
from backend.modules.auth.router import router as auth_router
from backend.modules.barcodes.router import router as barcodes_router
from backend.modules.bot.router import router as bot_router
from backend.modules.deals.router import router as deals_router
from backend.modules.debts.router import router as debts_router
from backend.modules.fridges.router import router as fridges_router
from backend.modules.history.router import router as history_router
from backend.modules.presets.router import router as presets_router
from backend.modules.products.router import router as products_router
from backend.modules.recipes.router import router as recipes_router
from backend.modules.shopping.router import router as shopping_router
from backend.modules.statistics.router import router as statistics_router
from backend.modules.users.router import router as users_router
from frontend.router import STATIC_DIR
from frontend.router import router as miniapp_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Управляет жизненным циклом приложения"""
    try:
        yield
    finally:
        await engine.dispose()


app: FastAPI = FastAPI(
    title="Neimark Fridge API",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(fridges_router, prefix="/api/v1")
app.include_router(products_router, prefix="/api/v1")
app.include_router(history_router, prefix="/api/v1")
app.include_router(ai_router, prefix="/api/v1")
app.include_router(recipes_router, prefix="/api/v1")
app.include_router(deals_router, prefix="/api/v1")
app.include_router(debts_router, prefix="/api/v1")
app.include_router(shopping_router, prefix="/api/v1")
app.include_router(statistics_router, prefix="/api/v1")
app.include_router(barcodes_router, prefix="/api/v1")
app.include_router(presets_router, prefix="/api/v1")
app.include_router(bot_router, prefix="/api/v1")
app.include_router(miniapp_router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health", tags=["System"])
def health_check() -> dict[str, str]:
    """Проверяет доступность приложения"""
    return {"status": "ok"}
