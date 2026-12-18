import json

from fastapi import HTTPException, status
from pydantic import ValidationError

from backend.modules.ai.client import generate_text
from backend.modules.ai.prompts import PRODUCT_RECOGNITION_PROMPT
from backend.modules.ai.schemas import RecognitionResponse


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
