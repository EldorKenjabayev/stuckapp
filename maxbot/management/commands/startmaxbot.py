import asyncio
import logging

import aiohttp
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from maxbot.api import MaxApi, MaxApiError
from maxbot.bot import MaxBot
from maxbot.polling import notify_admins, poll_forever, prepare_bot

LOG_FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'


def configure_logging() -> None:
    """force=True обязателен: системные проверки Django импортируют tgbot.dispatcher, который вызывает
    logging.info() на уровне модуля. Это неявно создаёт корневой обработчик с уровнем WARNING,
    и без force обычный basicConfig ничего не меняет — INFO-логи бота не видны."""
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, force=True)


class Command(BaseCommand):
    help = 'Запускает MAX-бота (long polling). Токен берётся из переменной окружения MAX_BOT_TOKEN.'

    def handle(self, *args, **options):
        configure_logging()
        if not settings.MAX_BOT_TOKEN:
            raise CommandError('MAX_BOT_TOKEN не задан. Укажите токен в переменных окружения.')
        requests_chat_id = parse_chat_id(settings.MAX_REQUESTS_CHAT_ID)

        self.stdout.write(self.style.SUCCESS('Start MAX bot...'))
        try:
            asyncio.run(self._run(requests_chat_id))
        except (KeyboardInterrupt, asyncio.CancelledError):
            # Ctrl+C во время HTTP-запроса asyncio иногда отдаёт CancelledError вместо KeyboardInterrupt
            self.stdout.write('MAX-бот остановлен')
        except MaxApiError as error:
            raise CommandError(f'MAX API отклонил запрос: {error}') from error
        except aiohttp.ClientConnectorCertificateError as error:
            raise CommandError(
                'Сертификат MAX API не прошёл проверку. Установите корневой сертификат '
                '«Russian Trusted Root CA» в систему или укажите путь к нему в MAX_CA_BUNDLE.'
            ) from error
        except OSError as error:
            raise CommandError(f'Не удалось подготовить соединение с MAX API: {error}') from error

    @staticmethod
    async def _run(requests_chat_id: int | None) -> None:
        async with MaxApi(settings.MAX_BOT_TOKEN, settings.MAX_API_URL, settings.MAX_CA_BUNDLE) as api:
            await prepare_bot(api)
            await notify_admins(api)
            await poll_forever(api, MaxBot(api, requests_chat_id))


def parse_chat_id(raw_value: str) -> int | None:
    if not raw_value:
        return None
    try:
        return int(raw_value)
    except ValueError as error:
        raise CommandError('MAX_REQUESTS_CHAT_ID должен быть числом (chat_id группы в MAX)') from error
