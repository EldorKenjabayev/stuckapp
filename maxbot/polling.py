"""Long polling MAX: получение обновлений и их последовательная обработка."""
import asyncio
import logging

import aiohttp
from asgiref.sync import sync_to_async

from maxbot import services, texts
from maxbot.api import MaxApi, MaxApiError
from maxbot.bot import MaxBot

logger = logging.getLogger(__name__)

HANDLED_UPDATE_TYPES = ['message_created', 'message_callback', 'bot_started', 'bot_added']
POLL_TIMEOUT_SECONDS = 30
MAX_BACKOFF_SECONDS = 60
HTTP_UNAUTHORIZED = 401


async def prepare_bot(api: MaxApi) -> None:
    """Проверяет токен (GET /me) и публикует список команд."""
    me = await api.get_me()
    logger.info('MAX-бот подключён: @%s (id=%s)', me.get('username'), me.get('user_id'))
    try:
        await api.set_commands(texts.BOT_COMMANDS)
    except MaxApiError as error:
        logger.warning('Не удалось установить команды бота: %s', error)


async def notify_admins(api: MaxApi) -> None:
    for admin_id in await sync_to_async(services.admin_max_ids)():
        try:
            await api.send_message(user_id=admin_id, text=texts.BOT_STARTED_FOR_ADMIN)
        except MaxApiError as error:
            logger.error('Не удалось уведомить админа %s о запуске: %s', admin_id, error)


async def poll_forever(api: MaxApi, bot: MaxBot) -> None:
    """Сетевые сбои — повтор с экспоненциальной паузой; неверный токен (401) — остановка."""
    marker = None
    backoff = 1
    while True:
        try:
            data = await api.get_updates(marker, timeout=POLL_TIMEOUT_SECONDS, types=HANDLED_UPDATE_TYPES)
        except MaxApiError as error:
            if error.status == HTTP_UNAUTHORIZED:
                raise
            logger.warning('MAX API вернул ошибку при получении обновлений: %s', error)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            logger.warning('Сеть недоступна при получении обновлений: %r', error)
        else:
            backoff = 1
            for update in data.get('updates') or []:
                await handle_safely(bot, update)
            if data.get('marker') is not None:
                marker = data['marker']
            continue

        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)


async def handle_safely(bot: MaxBot, update: dict) -> None:
    """Ошибка в одном обновлении логируется и не останавливает бота."""
    try:
        await bot.handle_update(update)
    except Exception:
        logger.exception('Ошибка при обработке обновления %s', update.get('update_type'))
