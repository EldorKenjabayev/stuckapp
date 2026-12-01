"""Куда доставлять события веб-чата специалисту.

Правило: есть MAX ID → MAX-бот; иначе есть Telegram ID → Telegram-бот.
Если отправка в MAX не удалась, а Telegram ID есть — запасной путь через Telegram.
Ответы специалиста приходят в веб-чат из того бота, где он пишет (tgbot/handlers/utils.py, maxbot/web_chat.py).
"""
import asyncio
import logging
from dataclasses import dataclass
from html import escape

import aiohttp
from channels.db import database_sync_to_async

from maxbot import outbound
from maxbot import texts as max_texts
from maxbot.api import MaxApiError
from tgbot.logics.notify import notify_session_ended as notify_telegram_session_ended
from tgbot.logics.notify import notify_web_session as notify_telegram_web_session
from webtgbot.models import ChatMessage
from webtgbot.utils import forward_web_message_to_telegram

logger = logging.getLogger(__name__)

PLATFORM_MAX = 'max'
PLATFORM_TELEGRAM = 'telegram'
MAX_DELIVERY_ERRORS = (MaxApiError, aiohttp.ClientError, asyncio.TimeoutError, OSError)


@dataclass(frozen=True)
class SpecialistAddress:
    telegram_id: int | None
    max_user_id: int | None

    @classmethod
    def of(cls, specialist) -> 'SpecialistAddress':
        """specialist.telegram_user должен быть уже загружен (вызывать в синхронном коде)."""
        return cls(specialist.telegram_user.telegram_id, specialist.telegram_user.max_user_id)

    @property
    def platform(self) -> str | None:
        if self.max_user_id is not None:
            return PLATFORM_MAX
        if self.telegram_id is not None:
            return PLATFORM_TELEGRAM
        return None


async def notify_session_started(address: SpecialistAddress, client_name: str, session_id: int) -> None:
    async def via_max():
        await outbound.send_text(address.max_user_id,
                                 max_texts.WEB_SESSION_STARTED.format(client=escape(client_name)), 'html',
                                 with_stop_button=True)

    async def via_telegram():
        await notify_telegram_web_session(specialist_telegram_id=address.telegram_id, client_name=client_name,
                                          session_id=session_id)

    await _deliver(address, via_max, via_telegram, f'новая веб-сессия #{session_id}')


async def notify_session_ended(address: SpecialistAddress, client_name: str) -> None:
    async def via_max():
        await outbound.send_text(address.max_user_id,
                                 max_texts.SPECIALIST_NOTIFY_SESSION_ENDED.format(client=escape(client_name)),
                                 'html')

    async def via_telegram():
        await notify_telegram_session_ended(specialist_telegram_id=address.telegram_id, client_name=client_name)

    await _deliver(address, via_max, via_telegram, 'завершение веб-сессии')


async def deliver_client_message(message_id: int) -> None:
    """Сообщение клиента из веб-чата → специалисту в его мессенджер."""
    message = await _load_client_message(message_id)
    if message is None:
        return
    address, message_type, content, file_path = message

    async def via_max():
        await outbound.send_web_message(address.max_user_id, message_type, content, file_path)

    async def via_telegram():
        await forward_web_message_to_telegram(message_id)

    await _deliver(address, via_max, via_telegram, f'сообщение #{message_id}')


async def _deliver(address: SpecialistAddress, via_max, via_telegram, what: str) -> None:
    """Ошибки доставки только логируются: веб-чат клиента не должен из-за них ломаться."""
    if address.platform == PLATFORM_MAX:
        try:
            await via_max()
            return
        except MAX_DELIVERY_ERRORS as error:
            logger.error('MAX: не удалось доставить %s специалисту: %s', what, error)
            if address.telegram_id is None:
                return
            logger.warning('Отправляю %s через Telegram (запасной путь)', what)
    elif address.platform is None:
        logger.error('У специалиста нет ни Telegram ID, ни MAX ID — %s не доставлено', what)
        return

    try:
        await via_telegram()
    except Exception as error:  # aiogram и сеть бросают разные исключения — фиксируем любое
        logger.error('Telegram: не удалось доставить %s специалисту: %s', what, error)


@database_sync_to_async
def _load_client_message(message_id: int):
    message = (ChatMessage.objects.select_related('session__specialist__telegram_user')
               .filter(id=message_id, sender_type='client').first())
    if message is None:
        return None
    file_path = message.file.path if message.file and message.file.name else None
    return SpecialistAddress.of(message.session.specialist), message.message_type, message.content, file_path
