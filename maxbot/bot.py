"""Маршрутизация обновлений MAX: команды, нажатия кнопок, заявки и пересылка сообщений в сессии."""
import logging
import re
from dataclasses import dataclass
from html import escape

from asgiref.sync import sync_to_async
from django.db import DatabaseError

from maxbot import forwarding, keyboards, screens, services, staff, texts, web_chat
from maxbot.api import MaxApi, MaxApiError
from maxbot.profile import ProfileFlow
from maxbot.updates import IncomingMessage, MaxUser

logger = logging.getLogger(__name__)

ID_CALLBACK = re.compile(r'^(special|specialist|contact)_(\d+)$')
# Кнопка «Старт» в MAX приходит как обычный текст, а не как команда /start
START_TEXTS = frozenset({'старт', 'start', 'начать'})
MAX_TEXT_LENGTH = 4000


@dataclass
class RequestDraft:
    """Черновик заявки /request: сначала имя, затем описание проблемы."""
    name: str | None = None


class MaxBot:
    def __init__(self, api: MaxApi, requests_chat_id: int | None = None):
        self.api = api
        self.requests_chat_id = requests_chat_id
        # Хранится в памяти, как MemoryStorage в aiogram: при перезапуске черновики теряются
        self._request_drafts: dict[int, RequestDraft] = {}
        self.profile = ProfileFlow(api)
        self.welcome = screens.WelcomeCard()
        self._commands = {
            'start': self._start_with_welcome,
            'list': self._show_specializations,
            'tinder': self._show_tinder,
            'groups': self._show_support_groups,
            'request': self._begin_request,
            'stop': self._cmd_stop,
            'profile': self._cmd_profile,
            'help': self._cmd_help,
            'id': self._cmd_id,
        }
        self._simple_callbacks = {
            'list': self._show_specializations,
            'tinder': self._show_tinder,
            'supgroups': self._show_support_groups,
            'leave_query': self._begin_request,
            'stop': self._cmd_stop,
            'menu': self._cmd_start,
        }

    async def handle_update(self, update: dict) -> None:
        handlers = {
            'message_created': self._on_message_created,
            'message_callback': self._on_callback,
            'bot_started': self._on_bot_started,
            'bot_added': self._on_bot_added,
        }
        handler = handlers.get(update.get('update_type'))
        if handler is not None:
            await handler(update)

    # ─── Типы обновлений ──────────────────────────────────

    async def _on_bot_started(self, update: dict) -> None:
        await self._start_with_welcome(MaxUser.from_payload(update['user']))

    async def _start_with_welcome(self, user: MaxUser) -> None:
        """«Начать» и /start: карточка как описание бота в Telegram, затем приветствие с меню.

        Кнопка «Главное меню» показывает только приветствие, без карточки.
        """
        try:
            await self.welcome.send(self.api, user.user_id)
        except MaxApiError as error:  # без карточки приветствие всё равно должно дойти
            logger.error('Не удалось отправить приветственную карточку: %s', error)
        await self._cmd_start(user)

    async def _on_bot_added(self, update: dict) -> None:
        logger.info('MAX-бот добавлен в чат chat_id=%s (его можно указать в MAX_REQUESTS_CHAT_ID)',
                    update.get('chat_id'))

    async def _on_message_created(self, update: dict) -> None:
        message = IncomingMessage.from_payload(update.get('message') or {})
        if message is None or not message.is_dialog:
            return  # как в tgbot: работаем только в личных диалогах

        user_id = message.sender.user_id
        command_handler = self._commands.get(message.command or '')
        if command_handler is not None:
            self.profile.reset(user_id)  # новая команда отменяет незаконченное изменение профиля
            await command_handler(message.sender)
            return

        if await self.profile.handle_message(message):
            return

        if user_id in self._request_drafts:
            if message.text.strip():
                await self._continue_request(message.sender, message.text.strip())
                return
            del self._request_drafts[user_id]  # как в tgbot: не текст — выход из заявки
        await self._forward_or_show_menu(message)

    async def _on_callback(self, update: dict) -> None:
        callback = update.get('callback') or {}
        payload = callback.get('payload') or ''
        user = MaxUser.from_payload(callback['user'])

        if await self.profile.handle_callback(user, payload):
            return
        # Любая другая кнопка — выход из незаконченного изменения профиля и заявки,
        # иначе следующее сообщение собеседнику попадёт в профиль или в заявку
        self.profile.reset(user.user_id)
        self._request_drafts.pop(user.user_id, None)
        simple_handler = self._simple_callbacks.get(payload)
        if simple_handler is not None:
            await simple_handler(user)
            return

        match = ID_CALLBACK.match(payload)
        if match is None:
            logger.warning('Неизвестный callback payload=%r', payload)
            return
        action, object_id = match.group(1), int(match.group(2))
        if action == 'special':
            await screens.send_specialists(self.api, user.user_id, object_id)
        elif action == 'specialist':
            await screens.send_specialist(self.api, user.user_id, object_id)
        else:
            await self._start_session(user, object_id, callback.get('callback_id'))

    # ─── Команды и экраны ─────────────────────────────────

    async def _cmd_start(self, user: MaxUser) -> None:
        self._request_drafts.pop(user.user_id, None)
        await screens.send_welcome(self.api, user)

    async def _show_specializations(self, user: MaxUser) -> None:
        await screens.send_specializations(self.api, user.user_id)

    async def _show_tinder(self, user: MaxUser) -> None:
        await screens.send_tinder(self.api, user.user_id)

    async def _show_support_groups(self, user: MaxUser) -> None:
        await screens.send_support_groups(self.api, user.user_id)

    async def _cmd_profile(self, user: MaxUser) -> None:
        self._request_drafts.pop(user.user_id, None)
        await self.profile.show(user.user_id)

    async def _cmd_help(self, user: MaxUser) -> None:
        await screens.send_text(self.api, user.user_id, texts.HELP, screens.main_menu_rows())

    async def _cmd_id(self, user: MaxUser) -> None:
        await screens.send_text(self.api, user.user_id, texts.YOUR_ID.format(user_id=user.user_id))

    # ─── Сессии ───────────────────────────────────────────

    async def _start_session(self, user: MaxUser, specialist_id: int, callback_id: str | None) -> None:
        result = await sync_to_async(services.start_session)(user.user_id, specialist_id)
        if not result.ok:
            await self._alert(user.user_id, callback_id, result.error)
            return

        await screens.send_text(self.api, user.user_id,
                                texts.SESSION_STARTED.format(specialist=result.specialist_name),
                                screens.stop_session_rows())
        if result.specialist_max_id is not None:
            await self._safe_send(result.specialist_max_id,
                                  texts.SPECIALIST_NOTIFY_SESSION.format(client=escape(result.client_name)),
                                  text_format='html', rows=screens.stop_session_rows())

    async def _cmd_stop(self, user: MaxUser) -> None:
        # Как в tgbot: сначала веб-сессия специалиста, затем сессия внутри бота
        web_session = await sync_to_async(web_chat.end_session_by_specialist)(user.user_id)
        if web_session is not None:
            try:
                await web_chat.push_session_ended(web_session.id, texts.WEB_STOPPED_BY_SPECIALIST)
            except Exception as error:  # сессия уже завершена в БД; клиент увидит это при обновлении
                logger.error('Не удалось уведомить веб-клиента о завершении сессии %s: %s', web_session.id, error)
            await screens.send_text(self.api, user.user_id,
                                    texts.WEB_SESSION_STOPPED.format(client=escape(web_session.client_name)),
                                    screens.main_menu_rows(), text_format='html')
            return

        result = await sync_to_async(services.end_session)(user.user_id)
        if result is None:
            await screens.send_text(self.api, user.user_id, texts.NO_ACTIVE_SESSIONS, screens.main_menu_rows())
            return

        if result.partner_max_id is None:
            logger.info('Сессия завершена, собеседник только в Telegram — уведомление через MAX не отправлено')
        elif result.ended_by == services.ENDED_BY_CLIENT:
            await self._safe_send(result.partner_max_id,
                                  texts.SPECIALIST_NOTIFY_SESSION_ENDED.format(client=escape(result.client_name)),
                                  text_format='html')
        else:
            await self._safe_send(result.partner_max_id, texts.SESSION_ENDED_BY_SPECIALIST)

        rows = screens.main_menu_rows()
        if result.ended_by == services.ENDED_BY_CLIENT:
            rows = [[keyboards.callback_button('Список специальностей', 'list')], *rows]
        await screens.send_text(self.api, user.user_id, texts.SESSION_ENDED_SELF, rows)

    async def _forward_or_show_menu(self, message: IncomingMessage) -> None:
        sender = message.sender
        # Как в tgbot: сначала проверяем веб-сессию специалиста
        web_session = await sync_to_async(web_chat.find_active_session)(sender.user_id)
        if web_session is not None:
            await self._relay_to_web(message, web_session)
            return

        partner = await sync_to_async(services.find_partner)(sender.user_id)
        if partner is not None:
            await self._forward_to_partner(message, partner)
            return
        if message.text.strip().lower() in START_TEXTS:
            # Вне сессии «Старт» = /start; внутри сессии слово остаётся обычным сообщением собеседнику
            await self._start_with_welcome(sender)
            return
        if await sync_to_async(services.is_specialist)(sender.user_id):
            await self._handle_specialist_without_session(message)
            return
        await screens.send_menu(self.api, sender)

    async def _relay_to_web(self, message: IncomingMessage, web_session: web_chat.WebSession) -> None:
        user_id = message.sender.user_id
        if web_session.expired:
            await screens.send_text(self.api, user_id, texts.WEB_SESSION_EXPIRED)
            return
        error_text = await web_chat.relay_to_web(self.api, web_session, message)
        if error_text:
            await screens.send_text(self.api, user_id, error_text)

    async def _forward_to_partner(self, message: IncomingMessage, partner: services.Partner) -> None:
        user_id = message.sender.user_id
        if partner.max_user_id is None:
            await screens.send_text(self.api, user_id, texts.PARTNER_IN_TELEGRAM)
            return
        try:
            forwarded = await forwarding.forward_to(self.api, partner.max_user_id, message)
        except MaxApiError as error:
            logger.error('Не удалось переслать сообщение собеседнику: %s', error)
            await screens.send_text(self.api, user_id, texts.FORWARD_FAILED)
            return
        if not forwarded:
            await screens.send_text(self.api, user_id, texts.FORWARD_UNSUPPORTED)

    async def _handle_specialist_without_session(self, message: IncomingMessage) -> None:
        """Как в tgbot: специалист вне сессии может прислать фото для своей карточки."""
        user_id = message.sender.user_id
        photo_token = message.first_attachment_token('image')
        if photo_token and await sync_to_async(services.save_specialist_photo)(user_id, photo_token):
            await screens.send_text(self.api, user_id, texts.PHOTO_SAVED)
            return
        await screens.send_text(self.api, user_id, texts.SPECIALIST_NO_ACTIVE_SESSIONS)

    # ─── Заявка (/request) ────────────────────────────────

    async def _begin_request(self, user: MaxUser) -> None:
        self._request_drafts[user.user_id] = RequestDraft()
        await screens.send_text(self.api, user.user_id, texts.REQUEST_ASK_NAME)

    async def _continue_request(self, user: MaxUser, text: str) -> None:
        draft = self._request_drafts[user.user_id]
        if draft.name is None:
            draft.name = text
            await screens.send_text(self.api, user.user_id, texts.REQUEST_ASK_PROBLEM)
            return
        del self._request_drafts[user.user_id]
        delivered = await self._deliver_request(user, draft.name, text)
        await screens.send_text(self.api, user.user_id, texts.REQUEST_SENT if delivered else texts.REQUEST_FAILED)

    async def _deliver_request(self, user: MaxUser, name: str, problem: str) -> bool:
        """Как заявки с сайта: сохраняем в «Запросы пользователей» и шлём в Telegram-группу сотрудников.

        Дополнительно — в MAX-чат, если задан MAX_REQUESTS_CHAT_ID. Успех = заявка сохранена в базе.
        """
        user_label = f'{user.first_name} @{user.username}' if user.username else user.first_name
        try:
            await sync_to_async(staff.save_request)(name, f'MAX: {user_label} (ID {user.user_id})', problem)
        except DatabaseError as error:
            logger.error('Не удалось сохранить заявку из MAX: %s', error)
            return False

        report = texts.REQUEST_FOR_STAFF.format(user=user_label, user_id=user.user_id, name=name,
                                                problem=problem)[:MAX_TEXT_LENGTH]
        token = await sync_to_async(staff.telegram_bot_token)()
        notified = await staff.notify_telegram_group(report, token)
        if self.requests_chat_id is not None:
            try:
                await self.api.send_message(chat_id=self.requests_chat_id, text=report)
                notified = True
            except MaxApiError as error:
                logger.error('Не удалось отправить заявку в MAX-чат сотрудников: %s', error)
        if not notified:
            logger.error('Заявка сохранена в «Запросы пользователей», но в чаты сотрудников не доставлена')
        return True

    # ─── Отправка ─────────────────────────────────────────

    async def _alert(self, user_id: int, callback_id: str | None, text: str) -> None:
        """Всплывающее уведомление на нажатие кнопки; если не вышло — обычное сообщение."""
        if callback_id:
            try:
                await self.api.answer_callback(callback_id, text)
                return
            except MaxApiError as error:
                logger.warning('Не удалось ответить на callback: %s', error)
        await screens.send_text(self.api, user_id, text)

    async def _safe_send(self, user_id: int, text: str, text_format: str | None = None,
                         rows: list[list[dict]] | None = None) -> None:
        """Уведомление собеседнику: ошибка логируется, но не ломает основной сценарий."""
        try:
            await screens.send_text(self.api, user_id, text, rows, text_format=text_format)
        except MaxApiError as error:
            logger.error('Не удалось отправить уведомление пользователю %s: %s', user_id, error)
