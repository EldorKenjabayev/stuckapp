"""Пересылка сообщений собеседнику.

MAX позволяет повторно отправить полученное вложение по его токену, поэтому файлы не скачиваются.
Ограничения MAX: аудио, файл и стикер — только по одному в сообщении; всего не более 12 вложений.
"""
from dataclasses import dataclass

from maxbot.api import MaxApi
from maxbot.updates import IncomingMessage

GROUPABLE_TYPES = frozenset({'image', 'video'})
STANDALONE_TYPES = frozenset({'audio', 'file', 'sticker'})
MAX_ATTACHMENTS_PER_MESSAGE = 12


@dataclass(frozen=True)
class OutgoingPart:
    text: str | None
    attachments: list[dict]


def to_request_attachment(attachment: dict) -> dict | None:
    """Входящее вложение → вложение для отправки; None — тип не поддерживается."""
    attachment_type = attachment.get('type')
    payload = attachment.get('payload') or {}
    if attachment_type == 'sticker':
        code = payload.get('code')
        return {'type': 'sticker', 'payload': {'code': code}} if code else None
    if attachment_type in GROUPABLE_TYPES | STANDALONE_TYPES:
        token = payload.get('token')
        return {'type': attachment_type, 'payload': {'token': token}} if token else None
    return None


def plan_outgoing(text: str, attachments: tuple[dict, ...]) -> list[OutgoingPart]:
    """Разбивает содержимое на сообщения, которые MAX примет: текст идёт вместе с фото/видео."""
    grouped, standalone = [], []
    for attachment in attachments:
        request = to_request_attachment(attachment)
        if request is not None:
            (grouped if request['type'] in GROUPABLE_TYPES else standalone).append(request)

    chunks = [grouped[start:start + MAX_ATTACHMENTS_PER_MESSAGE]
              for start in range(0, len(grouped), MAX_ATTACHMENTS_PER_MESSAGE)] or [[]]
    parts = []
    pending_text = text or None
    for chunk in chunks:
        if pending_text or chunk:
            parts.append(OutgoingPart(pending_text, chunk))
        pending_text = None
    parts.extend(OutgoingPart(None, [item]) for item in standalone)
    return parts


async def forward_to(api: MaxApi, user_id: int, message: IncomingMessage) -> bool:
    """False — в сообщении нет ничего, что можно переслать."""
    parts = plan_outgoing(message.text, message.attachments)
    for part in parts:
        await api.send_message(user_id=user_id, text=part.text, attachments=part.attachments or None)
    return bool(parts)
