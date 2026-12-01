"""Разбор входящих объектов MAX API в простые неизменяемые структуры."""
from dataclasses import dataclass

DIALOG_CHAT_TYPE = 'dialog'
KEYBOARD_ATTACHMENT_TYPE = 'inline_keyboard'


@dataclass(frozen=True)
class MaxUser:
    user_id: int
    first_name: str
    last_name: str
    username: str

    @classmethod
    def from_payload(cls, data: dict) -> 'MaxUser':
        return cls(
            user_id=int(data['user_id']),
            first_name=data.get('first_name') or '',
            last_name=data.get('last_name') or '',
            username=data.get('username') or '',
        )


@dataclass(frozen=True)
class IncomingMessage:
    sender: MaxUser
    chat_type: str
    text: str
    attachments: tuple[dict, ...]

    @classmethod
    def from_payload(cls, message: dict) -> 'IncomingMessage | None':
        """None — если у сообщения нет отправителя (например, пост в канале)."""
        sender = message.get('sender')
        if not sender:
            return None
        body = message.get('body') or {}
        link = message.get('link') or {}
        # У пересланного сообщения содержимое лежит в link.message, а body может быть пустым
        if link.get('type') == 'forward' and not (body.get('text') or body.get('attachments')):
            body = link.get('message') or {}
        attachments = tuple(
            item for item in (body.get('attachments') or []) if item.get('type') != KEYBOARD_ATTACHMENT_TYPE
        )
        recipient = message.get('recipient') or {}
        return cls(
            sender=MaxUser.from_payload(sender),
            chat_type=recipient.get('chat_type') or '',
            text=body.get('text') or '',
            attachments=attachments,
        )

    @property
    def is_dialog(self) -> bool:
        return self.chat_type == DIALOG_CHAT_TYPE

    @property
    def command(self) -> str | None:
        """'/start payload' → 'start'; обычный текст → None."""
        stripped = self.text.strip()
        if not stripped.startswith('/'):
            return None
        first_word = stripped.split(maxsplit=1)[0]
        return first_word[1:].split('@', 1)[0].lower() or None

    def first_attachment_token(self, attachment_type: str) -> str | None:
        for attachment in self.attachments:
            if attachment.get('type') == attachment_type:
                token = (attachment.get('payload') or {}).get('token')
                if token:
                    return token
        return None
