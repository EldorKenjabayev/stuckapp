"""Отправка в MAX из веб-процесса: события веб-чата для специалиста, у которого есть MAX ID.

Каждый вызов открывает короткую сессию MaxApi — веб-процесс не держит постоянного соединения с MAX.
Нужны те же переменные окружения, что и боту: MAX_BOT_TOKEN, MAX_API_URL, MAX_CA_BUNDLE.
"""
import logging

from django.conf import settings

from maxbot import keyboards, texts
from maxbot.api import MaxApi, MaxApiError

logger = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 4000
# Тип сообщения веб-чата → тип загрузки в MAX
UPLOAD_TYPES = {'image': 'image', 'video': 'video', 'audio': 'audio', 'voice': 'audio', 'file': 'file'}


def open_api() -> MaxApi:
    if not settings.MAX_BOT_TOKEN:
        raise MaxApiError(0, 'not.configured', 'MAX_BOT_TOKEN не задан в процессе веб-сервера')
    return MaxApi(settings.MAX_BOT_TOKEN, settings.MAX_API_URL, settings.MAX_CA_BUNDLE)


async def send_text(max_user_id: int, text: str, text_format: str | None = None,
                    with_stop_button: bool = False) -> None:
    """with_stop_button — кнопка «Завершить сессию» (её обрабатывает MAX-бот как /stop)."""
    attachments = None
    if with_stop_button:
        attachments = [keyboards.inline_keyboard([[keyboards.callback_button(texts.BUTTON_STOP_SESSION, 'stop')]])]
    async with open_api() as api:
        await api.send_message(user_id=max_user_id, text=text[:MAX_TEXT_LENGTH], attachments=attachments,
                               text_format=text_format)


async def send_web_message(max_user_id: int, message_type: str, text: str, file_path: str | None) -> None:
    """Сообщение клиента из веб-чата → специалисту в MAX (текст или файл)."""
    async with open_api() as api:
        if not file_path:
            if text:
                await api.send_message(user_id=max_user_id, text=text[:MAX_TEXT_LENGTH])
            return

        upload_type = UPLOAD_TYPES.get(message_type, 'file')
        try:
            await _upload_and_send(api, max_user_id, file_path, upload_type, text)
        except MaxApiError as error:
            if upload_type == 'file':
                raise
            # Например, голосовое из браузера (webm) MAX может не принять как аудио — отправляем файлом
            logger.warning('MAX не принял вложение как %s (%s), отправляю файлом', upload_type, error.code)
            await _upload_and_send(api, max_user_id, file_path, 'file', text)


async def _upload_and_send(api: MaxApi, max_user_id: int, file_path: str, upload_type: str, text: str) -> None:
    payload = await api.upload(file_path, upload_type)
    await api.send_message(user_id=max_user_id, text=text[:MAX_TEXT_LENGTH] or None,
                           attachments=[{'type': upload_type, 'payload': payload}])
