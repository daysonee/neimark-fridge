import json
from typing import Literal

from fastapi import HTTPException, status
from pydantic import ValidationError

from backend.modules.ai.client import (
    generate_from_image,
    generate_text,
)
from backend.modules.ai.prompts import (
    PRODUCT_PHOTO_PROMPT,
    PRODUCT_RECOGNITION_PROMPT,
    RECEIPT_PROMPT,
)
from backend.modules.ai.schemas import (
    ImageRecognitionResponse,
    RecognitionResponse,
)


def extract_json(content: str) -> str:
    """Удаляет Markdown обертку из ответа нейросети"""
    content = content.strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            content = "\n".join(lines[1:-1])
    return content.strip()


async def recognize_products(text: str) -> RecognitionResponse:
    """Преобразует описание покупок в проверяемые черновики"""
    user_data = json.dumps(
        {"purchase_description": text},
        ensure_ascii=False,
    )
    content = await generate_text(
        system_prompt=PRODUCT_RECOGNITION_PROMPT,
        user_text=user_data,
    )
    cleaned_content = extract_json(content)
    try:
        result = RecognitionResponse.model_validate_json(cleaned_content)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось распознать структуру ответа ИИ",
        ) from error
    if not result.items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Не удалось обнаружить продукты питания в сообщении",
        )
    warnings: list[str] = []
    for item in result.items:
        if item.quantity is None or item.unit is None:
            warnings.append(f"Уточните количество и единицу продукта «{item.name}»")
    return RecognitionResponse(items=result.items, warnings=warnings)


async def recognize_image(
    image: bytes, mode: Literal["photo", "receipt"]
) -> ImageRecognitionResponse:
    """Распознаёт продукты по фотографии или кассовому чеку"""

    prompt = PRODUCT_PHOTO_PROMPT if mode == "photo" else RECEIPT_PROMPT
    content = await generate_from_image(
        system_prompt=prompt,
        image=image,
    )
    try:
        result = ImageRecognitionResponse.model_validate_json(extract_json(content))
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось распознать структуру ответа ИИ",
        ) from error
    if not result.items:
        detail = (
            "На фотографии не обнаружены продукты питания"
            if mode == "photo"
            else "В чеке не обнаружены продукты питания"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=detail,
        )
    warnings: list[str] = []

    for item in result.items:
        if mode == "receipt":
            item.expires_on = None
        if mode == "photo":
            item.price = None
        if item.quantity is None or item.unit is None:
            warnings.append(f"Уточните количество и единицу продукта «{item.name}»")

    return ImageRecognitionResponse(
        items=result.items,
        warnings=warnings,
    )
