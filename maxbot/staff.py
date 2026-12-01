"""Заявки из MAX попадают туда же, куда заявки с сайта и из Telegram-бота.

1. «Запросы пользователей» в админке (модель webtgbot.UserRequest) — заявка не потеряется.
2. Telegram-группа сотрудников — та же, что в tgbot/handlers/utils.py и webtgbot/views.py.
"""
import asyncio
import logging

import aiohttp

from tgbot.models import TelegramBotToken
from webtgbot.models import UserRequest

logger = logging.getLogger(__name__)

STAFF_TELEGRAM_CHAT_ID = -1002019476345
TELEGRAM_API_URL = 'https://api.telegram.org'
TELEGRAM_TIMEOUT_SECONDS = 15
MAX_FIELD_LENGTH = 255


def save_request(name: str, contact: str, problem: str) -> int:
    return UserRequest.objects.create(
        name=name[:MAX_FIELD_LENGTH], contact=contact[:MAX_FIELD_LENGTH], problem=problem
    ).pk


def telegram_bot_token() -> str:
    """Токен того же Telegram-бота, что отправляет заявки из Telegram и с сайта (хранится в админке)."""
    return TelegramBotToken.objects.values_list('token', flat=True).first() or ''


async def notify_telegram_group(text: str, token: str) -> bool:
    """Обычный текст без parse_mode — пользовательский ввод не интерпретируется как разметка."""
    if not token:
        logger.error('Токен Telegram-бота не найден — заявка не отправлена в группу сотрудников')
        return False
    url = f'{TELEGRAM_API_URL}/bot{token}/sendMessage'
    payload = {'chat_id': STAFF_TELEGRAM_CHAT_ID, 'text': text, 'disable_web_page_preview': True}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload,
                                    timeout=aiohttp.ClientTimeout(total=TELEGRAM_TIMEOUT_SECONDS)) as response:
                if response.status != 200:
                    logger.error('Telegram не принял заявку: HTTP %s', response.status)
                    return False
                return True
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        # Текст исключения может содержать URL с токеном — в лог пишем только тип ошибки
        logger.error('Не удалось отправить заявку в Telegram-группу: %s', type(error).__name__)
        return False
