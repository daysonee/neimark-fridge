import asyncio
import logging

from fastapi import HTTPException, status
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole

from backend.core.config import settings

logger = logging.getLogger(__name__)


async def generate_text(
    system_prompt: str,
    user_text: str,
) -> str:
    """Отправляет системную инструкцию и пользовательские данные в GigaChat"""
    credentials = settings.llm_api_key.get_secret_value()

    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Сервис искусственного интеллекта не настроен",
        )

    payload = Chat(
        messages=[
            Messages(
                role=MessagesRole.SYSTEM,
                content=system_prompt,
            ),
            Messages(
                role=MessagesRole.USER,
                content=user_text,
            ),
        ],
        temperature=0.1,
        max_tokens=1200,
    )

    try:
        async with asyncio.timeout(settings.gigachat_timeout):
            async with GigaChat(
                credentials=credentials,
                scope=settings.gigachat_scope,
                model=settings.gigachat_model,
                verify_ssl_certs=True,
                ca_bundle_file=settings.gigachat_ca_bundle,
                timeout=settings.gigachat_timeout,
            ) as client:
                response = await client.achat(payload)
                content = response.choices[0].message.content
    except TimeoutError as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Превышено время ожидания ответа ИИ",
        ) from error
    except Exception as error:
        logger.error("GigaChat request failed: %s", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось получить ответ от GigaChat",
        ) from error
    if not isinstance(content, str) or not content.strip():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GigaChat вернул пустой ответ",
        )
    return content.strip()


async def generate_from_image(system_prompt: str, image: bytes) -> str:
    """Распознаёт изображение с помощью мультимодальной модели"""

    credentials = settings.llm_api_key.get_secret_value()
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Сервис искусственного интеллекта не настроен",
        )
    try:
        async with GigaChat(
            credentials=credentials,
            scope=settings.gigachat_scope,
            model=settings.gigachat_image_model,
            verify_ssl_certs=True,
            ca_bundle_file=settings.gigachat_ca_bundle,
            timeout=settings.gigachat_timeout,
        ) as client:
            file_id: str | None = None
            try:
                async with asyncio.timeout(settings.gigachat_timeout):
                    uploaded = await client.aupload_file(
                        file=("image.jpg", image, "image/jpeg"),
                        purpose="general",
                    )

                    file_id = uploaded.id_

                    payload = Chat(
                        messages=[
                            Messages(
                                role=MessagesRole.SYSTEM,
                                content=system_prompt,
                            ),
                            Messages(
                                role=MessagesRole.USER,
                                content=(
                                    "Проанализируй приложенное изображение. "
                                    "Верни результат строго в формате JSON."
                                ),
                                attachments=[file_id],
                            ),
                        ],
                        temperature=0.1,
                        max_tokens=3000,
                    )

                    response = await client.achat(payload)

                    content = response.choices[0].message.content
            finally:
                if file_id is not None:
                    try:
                        async with asyncio.timeout(5):
                            await client.adelete_file(file_id)

                    except Exception as error:
                        logger.warning(
                            "GigaChat file cleanup failed: %s",
                            type(error).__name__,
                        )
    except TimeoutError as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Превышено время распознавания изображения",
        ) from error
    except Exception as error:
        logger.error(
            "GigaChat image recognition failed: %s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось распознать изображение",
        ) from error
    if not isinstance(content, str) or not content.strip():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GigaChat вернул пустой ответ",
        )
    return content.strip()
