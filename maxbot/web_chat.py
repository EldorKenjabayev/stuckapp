"""Веб-сессии специалиста в MAX: ответы из MAX сохраняются в веб-чат и отправляются клиенту в реальном времени.

Канал до браузера — Redis channel layer (группа chat_<id>), тот же, что слушает webtgbot.consumers.ChatConsumer.
"""
import asyncio
import logging
import os
import uuid
from dataclasses import dataclass

import aiohttp
from asgiref.sync import sync_to_async
from channels.layers import get_channel_layer
from django.conf import settings
from django.utils import timezone

from maxbot import texts
from maxbot.api import MaxApi, MaxApiError
from maxbot.updates import IncomingMessage
from webtgbot.models import ChatMessage, ChatSession

logger = logging.getLogger(__name__)

MAX_WEB_FILE_BYTES = 20 * 1024 * 1024  # тот же лимит, что у загрузки файлов в веб-чате
# Тип вложения MAX → тип сообщения веб-чата (как его рисует app.js); стикер показываем картинкой
WEB_MESSAGE_TYPES = {'image': 'image', 'video': 'video', 'audio': 'voice', 'file': 'file', 'sticker': 'image'}
EXTENSION_BY_CONTENT_TYPE = {
    'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif', 'image/webp': '.webp',
    'video/mp4': '.mp4', 'video/quicktime': '.mov', 'video/webm': '.webm',
    'audio/ogg': '.ogg', 'audio/mpeg': '.mp3', 'audio/mp4': '.m4a', 'audio/aac': '.aac', 'audio/wav': '.wav',
    'application/pdf': '.pdf',
}
# Только «безопасные» расширения: медиа отдаётся с того же домена, html/svg/js недопустимы
ALLOWED_EXTENSIONS = frozenset(EXTENSION_BY_CONTENT_TYPE.values()) | {
    '.jpeg', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.txt', '.rtf', '.zip', '.rar', '.7z',
}
DOWNLOAD_ERRORS = (MaxApiError, aiohttp.ClientError, asyncio.TimeoutError, OSError)


class WebFileTooLarge(Exception):
    pass


@dataclass(frozen=True)
class WebSession:
    id: int
    client_name: str
    expired: bool = False


# ─── Сессии (ORM, вызываются через sync_to_async) ──────────

def find_active_session(max_user_id: int) -> WebSession | None:
    """Активная веб-сессия специалиста; просроченная сразу завершается (expired=True)."""
    session = _active_session_query(max_user_id).first()
    if session is None:
        return None
    if session.is_expired:
        session.end_session()
        return WebSession(session.id, session.client.name, expired=True)
    return WebSession(session.id, session.client.name)


def end_session_by_specialist(max_user_id: int) -> WebSession | None:
    session = _active_session_query(max_user_id).first()
    if session is None:
        return None
    session.end_session()
    return WebSession(session.id, session.client.name)


def save_specialist_message(session_id: int, message_type: str, content: str, file_path: str | None) -> dict:
    message = ChatMessage.objects.create(
        session_id=session_id, sender_type='specialist', message_type=message_type, content=content,
        file=file_path or None,
    )
    return {
        'id': message.id,
        'content': message.content,
        'sender': message.sender_type,
        'message_type': message.message_type,
        'file_url': message.file.url if message.file else None,
        'time': message.created_at.strftime('%H:%M'),  # формат как в остальном веб-чате
        'is_read': False,
    }


def _active_session_query(max_user_id: int):
    return ChatSession.objects.select_related('client').filter(
        specialist__telegram_user__max_user_id=max_user_id, is_active=True
    )


# ─── Отправка в браузер клиента ────────────────────────────

async def push_message(session_id: int, message: dict) -> None:
    layer = get_channel_layer()
    group = f'chat_{session_id}'
    await layer.group_send(group, {'type': 'typing_indicator', 'sender': 'specialist'})
    await layer.group_send(group, {'type': 'chat_message', 'message': message})


async def push_session_ended(session_id: int, text: str) -> None:
    await get_channel_layer().group_send(f'chat_{session_id}', {'type': 'session_expired_notification',
                                                                'message': text})


async def relay_to_web(api: MaxApi, session: WebSession, message: IncomingMessage) -> str | None:
    """Сообщение специалиста из MAX → веб-чат. Возвращает текст ошибки для специалиста или None."""
    parts = [('text', message.text, None)] if message.text.strip() else []
    for attachment in message.attachments:
        try:
            saved = await _download_attachment(api, attachment)
        except WebFileTooLarge:
            return texts.WEB_FILE_TOO_LARGE
        except DOWNLOAD_ERRORS as error:
            logger.error('Не удалось скачать вложение из MAX для веб-сессии %s: %s', session.id, error)
            return texts.WEB_DELIVERY_FAILED
        if saved is not None:
            parts.append(saved)
    if not parts:
        return texts.FORWARD_UNSUPPORTED

    for message_type, content, file_path in parts:
        payload = await sync_to_async(save_specialist_message)(session.id, message_type, content, file_path)
        try:
            await push_message(session.id, payload)
        except Exception as error:  # Redis недоступен и т.п.: сообщение уже в БД, клиент увидит при обновлении
            logger.error('Сообщение сохранено, но не отправлено в веб-чат %s в реальном времени: %s',
                         session.id, error)
    return None


async def _download_attachment(api: MaxApi, attachment: dict) -> tuple[str, str, str] | None:
    """(тип для веб-чата, подпись, путь относительно MEDIA_ROOT) или None, если тип не поддерживается."""
    web_type = WEB_MESSAGE_TYPES.get(attachment.get('type'))
    payload = attachment.get('payload') or {}
    url = payload.get('url')
    if web_type is None or not url:
        return None
    if (payload.get('size') or 0) > MAX_WEB_FILE_BYTES:
        raise WebFileTooLarge

    relative_dir = os.path.join('chat_media', timezone.now().strftime('%Y/%m/%d'))
    absolute_dir = os.path.join(settings.MEDIA_ROOT, relative_dir)
    os.makedirs(absolute_dir, exist_ok=True)
    base_name = uuid.uuid4().hex
    temp_path = os.path.join(absolute_dir, base_name + '.part')
    try:
        content_type = await api.download(url, temp_path, MAX_WEB_FILE_BYTES)
    except MaxApiError as error:
        _remove_quietly(temp_path)
        if error.code == 'file.too.large':
            raise WebFileTooLarge from error
        raise
    except BaseException:
        _remove_quietly(temp_path)
        raise

    file_name = base_name + safe_extension(payload.get('filename'), content_type)
    os.replace(temp_path, os.path.join(absolute_dir, file_name))
    caption = (payload.get('filename') or '') if web_type == 'file' else ''
    return web_type, caption, os.path.join(relative_dir, file_name)


def safe_extension(original_name: str | None, content_type: str | None) -> str:
    extension = os.path.splitext(original_name or '')[1].lower()
    if extension in ALLOWED_EXTENSIONS:
        return extension
    return EXTENSION_BY_CONTENT_TYPE.get((content_type or '').split(';')[0].strip().lower(), '.bin')


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
