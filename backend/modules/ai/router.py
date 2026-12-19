from fastapi import APIRouter, UploadFile

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.ai.images import read_image
from backend.modules.ai.schemas import (
    ImageRecognitionResponse,
    RecognitionRequest,
    RecognitionResponse,
)
from backend.modules.ai.service import (
    recognize_image,
    recognize_products,
)

router = APIRouter(prefix="/recognition", tags=["AI"])


@router.post("/text")
async def recognize_text(
    data: RecognitionRequest,
    user: CurrentUser,
    session: SessionDep,
) -> RecognitionResponse:
    """Распознаёт продукты из текстового описания покупок"""

    await session.rollback()
    return await recognize_products(data.text)


@router.post("/photo")
async def recognize_photo(
    file: UploadFile,
    user: CurrentUser,
    session: SessionDep,
) -> ImageRecognitionResponse:
    """Распознаёт продукты по фотографии"""

    await session.rollback()
    image = await read_image(file)
    return await recognize_image(
        image=image,
        mode="photo",
    )


@router.post("/receipt")
async def recognize_receipt(
    file: UploadFile,
    user: CurrentUser,
    session: SessionDep,
) -> ImageRecognitionResponse:
    """Распознаёт продукты по фотографии кассового чека"""

    await session.rollback()
    image = await read_image(file)
    return await recognize_image(
        image=image,
        mode="receipt",
    )
