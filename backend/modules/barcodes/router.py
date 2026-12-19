from typing import Annotated

from fastapi import APIRouter, Path

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.barcodes.schemas import BarcodeDraft
from backend.modules.barcodes.service import lookup_barcode

router = APIRouter(
    prefix="/barcodes",
    tags=["Barcodes"],
)

BarcodeCode = Annotated[
    str,
    Path(pattern=r"^(?:[0-9]{8}|[0-9]{12,14})$"),
]


@router.get("/{code}")
async def get_barcode(
    code: BarcodeCode,
    user: CurrentUser,
    session: SessionDep,
) -> BarcodeDraft:
    """Получает предварительную карточку продукта по штрихкоду"""

    await session.rollback()

    return await lookup_barcode(code)
