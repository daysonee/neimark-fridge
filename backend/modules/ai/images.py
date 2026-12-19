import asyncio
from io import BytesIO

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_SIDE = 2400

SUPPORTED_FORMATS = ("JPEG", "PNG", "WEBP")


def prepare_image(raw: bytes) -> bytes:
    """Проверяет изображение и преобразует его в JPEG"""

    try:
        with Image.open(
            BytesIO(raw),
            formats=SUPPORTED_FORMATS,
        ) as image:
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Слишком высокое разрешение изображения",
                )
            if getattr(image, "is_animated", False):
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail="Анимированные изображения не поддерживаются",
                )

            image.load()
            prepared = ImageOps.exif_transpose(image).convert("RGB")
            prepared.thumbnail(
                (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE),
                Image.Resampling.LANCZOS,
            )

            prepared.info.clear()
            buffer = BytesIO()
            prepared.save(
                buffer,
                format="JPEG",
                quality=90,
                optimize=True,
            )
            return buffer.getvalue()

    except Image.DecompressionBombError as error:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Слишком высокое разрешение изображения",
        ) from error

    except (UnidentifiedImageError, OSError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Ожидается корректное изображение JPEG, PNG или WebP",
        ) from error


async def read_image(file: UploadFile) -> bytes:
    """Читает загруженное изображение с ограничением размера"""

    try:
        raw = await file.read(MAX_FILE_SIZE + 1)
    finally:
        await file.close()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Загружен пустой файл",
        )
    if len(raw) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Размер изображения не должен превышать 10 МБ",
        )
    return await asyncio.to_thread(prepare_image, raw)
