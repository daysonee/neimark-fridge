from fastapi import APIRouter

from backend.core.dependencies import CurrentUser
from backend.modules.ai.schemas import (
    RecognitionRequest,
    RecognitionResponse,
)
from backend.modules.ai.service import recognize_products

router = APIRouter(prefix="/recognition", tags=["AI"])


@router.post("/text")
async def recognize_text(
    data: RecognitionRequest, user: CurrentUser
) -> RecognitionResponse:
    """Распознаёт продукты из текстового описания покупок"""
    return await recognize_products(data.text)
