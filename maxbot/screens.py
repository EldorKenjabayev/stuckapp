"""Экраны бота: приветствие, меню, списки и карточки специалистов."""
import asyncio
import logging
from pathlib import Path

import aiohttp
from asgiref.sync import sync_to_async

from maxbot import keyboards, services, texts
from maxbot.api import MaxApi, MaxApiError
from maxbot.services import SpecialistCard
from maxbot.updates import MaxUser

logger = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 4000
WELCOME_IMAGE = Path(__file__).resolve().parent / 'assets' / 'welcome.jpg'
UPLOAD_ERRORS = (MaxApiError, aiohttp.ClientError, asyncio.TimeoutError, OSError)


class WelcomeCard:
    """Приветственная карточка — как описание бота в Telegram: картинка и текст.

    В MAX нет описания с картинкой до нажатия «Начать», поэтому карточка приходит первым сообщением.
    Картинка загружается в MAX один раз за запуск бота; если загрузка не удалась — карточка уходит без неё.
    """

    def __init__(self, image_path: Path = WELCOME_IMAGE):
        self._image_path = image_path
        self._photo_payload: dict | None = None

    async def send(self, api: MaxApi, user_id: int) -> None:
        photo = await self._photo(api)
        if photo is not None:
            try:
                await api.send_message(user_id=user_id, text=texts.WELCOME_CARD,
                                       attachments=[{'type': 'image', 'payload': photo}])
                return
            except MaxApiError as error:
                logger.warning('Приветственная картинка не отправилась (%s) — отправляю текст', error.code)
                self._photo_payload = None  # при следующем приветствии загрузим заново
        await api.send_message(user_id=user_id, text=texts.WELCOME_CARD)

    async def _photo(self, api: MaxApi) -> dict | None:
        if self._photo_payload is None:
            try:
                self._photo_payload = await api.upload(str(self._image_path), 'image')
            except UPLOAD_ERRORS as error:
                logger.warning('Не удалось загрузить приветственную картинку: %s', error)
                return None
        return self._photo_payload


def stop_session_rows() -> list[list[dict]]:
    return [[keyboards.callback_button(texts.BUTTON_STOP_SESSION, 'stop')]]


def main_menu_rows() -> list[list[dict]]:
    return [[keyboards.callback_button(texts.BUTTON_MAIN_MENU, 'menu')]]


async def send_text(api: MaxApi, user_id: int, text: str, rows: list[list[dict]] | None = None,
                    text_format: str | None = None) -> None:
    attachments = [keyboards.inline_keyboard(rows)] if rows else None
    await api.send_message(user_id=user_id, text=text[:MAX_TEXT_LENGTH], attachments=attachments,
                           text_format=text_format)


async def send_welcome(api: MaxApi, user: MaxUser) -> None:
    """Аналог /start в tgbot: регистрирует пользователя и показывает экран по его роли."""
    profile = await sync_to_async(services.register_user)(user)
    if profile.is_specialist:
        text = texts.GREETING_SPECIALIST.format(name=user.first_name)
        rows = [[keyboards.callback_button(texts.BUTTON_MY_PROFILE, 'profile')]]
        if profile.specialist_in_session:
            text += texts.GREETING_SPECIALIST_IN_SESSION
            rows += stop_session_rows()
        await send_text(api, user.user_id, text, rows)
        return
    if not profile.is_client:
        await send_text(api, user.user_id, texts.GREETING_UNKNOWN.format(name=user.first_name))
        return

    text = texts.GREETING_CLIENT.format(name=user.first_name)
    if profile.current_specialist is not None:
        text += texts.GREETING_CURRENT_SPECIALIST.format(specialist=profile.current_specialist.name)
        rows = [[_specialist_button(profile.current_specialist)], *stop_session_rows()]
    else:
        rows = _menu_rows()
    await send_text(api, user.user_id, text, rows)


async def send_menu(api: MaxApi, user: MaxUser) -> None:
    """Аналог handle_start_for_new_user в tgbot: ответ на сообщение вне сессии."""
    await sync_to_async(services.register_user)(user)
    await send_text(api, user.user_id, texts.GREETING_CLIENT.format(name=user.first_name), _menu_rows())


async def send_specializations(api: MaxApi, user_id: int) -> None:
    items = await sync_to_async(services.list_specializations)()
    buttons = [keyboards.callback_button(name, f'special_{pk}') for pk, name in items]
    await send_button_list(api, user_id, texts.CHOOSE_SPECIALIZATION, texts.CHOOSE_SPECIALIZATION, buttons,
                           empty_text=texts.NO_SPECIALISTS_AT_ALL)


async def send_specialists(api: MaxApi, user_id: int, specialization_id: int) -> None:
    cards = await sync_to_async(services.list_specialists)(specialization_id)
    buttons = [_specialist_button(card) for card in cards]
    await send_button_list(api, user_id, texts.CHOOSE_SPECIALIST, texts.CHOOSE_SPECIALIST_CONTINUED, buttons,
                           empty_text=texts.NO_SPECIALISTS)


async def send_specialist(api: MaxApi, user_id: int, specialist_id: int) -> None:
    card = await sync_to_async(services.get_specialist_card)(specialist_id)
    if card is None:
        await send_text(api, user_id, texts.SPECIALIST_NOT_FOUND)
        return
    await send_specialist_card(api, user_id, card, with_next_button=False)


async def send_tinder(api: MaxApi, user_id: int) -> None:
    card = await sync_to_async(services.random_specialist)()
    if card is None:
        await send_text(api, user_id, texts.NO_SPECIALISTS_AT_ALL)
        return
    await send_specialist_card(api, user_id, card, with_next_button=True)


async def send_support_groups(api: MaxApi, user_id: int) -> None:
    rows = [[keyboards.link_button(title, url)] for title, url in texts.SUPPORT_GROUPS]
    await send_text(api, user_id, texts.SUPPORT_GROUPS_TITLE, [*rows, *main_menu_rows()])


async def send_specialist_card(api: MaxApi, user_id: int, card: SpecialistCard, with_next_button: bool) -> None:
    text = texts.SPECIALIST_CARD.format(
        name=card.name, description=card.description, price=card.price, rating=card.rating
    )
    row = [keyboards.callback_button(texts.BUTTON_CHAT, f'contact_{card.id}')]
    if with_next_button:
        row.append(keyboards.callback_button(texts.BUTTON_NEXT, 'tinder'))
    await send_card(api, user_id, text, card.photo_token, [row, *main_menu_rows()])


async def send_card(api: MaxApi, user_id: int, text: str, photo_token: str | None,
                    rows: list[list[dict]]) -> None:
    """Карточка с фото (если оно есть) и кнопками; если MAX не принял фото — без него."""
    text = text[:MAX_TEXT_LENGTH]
    keyboard = keyboards.inline_keyboard(rows)
    if photo_token:
        photo = {'type': 'image', 'payload': {'token': photo_token}}
        try:
            await api.send_message(user_id=user_id, text=text, attachments=[photo, keyboard])
            return
        except MaxApiError as error:
            logger.warning('Фото не отправлено (%s) — показываю карточку без фото', error.code)
    await api.send_message(user_id=user_id, text=text, attachments=[keyboard])


def _menu_rows() -> list[list[dict]]:
    return [
        [keyboards.callback_button(texts.MENU_SPECIALIZATIONS, 'list')],
        [keyboards.callback_button(texts.MENU_TINDER, 'tinder')],
        [keyboards.callback_button(texts.MENU_GROUPS, 'supgroups')],
        [keyboards.callback_button(texts.MENU_REQUEST, 'leave_query')],
    ]


def _specialist_button(card: SpecialistCard) -> dict:
    return keyboards.callback_button(card.name, f'specialist_{card.id}')


async def send_button_list(api: MaxApi, user_id: int, title: str, continued_title: str, buttons: list[dict],
                           empty_text: str) -> None:
    """MAX принимает не более 30 рядов кнопок — длинный список уходит несколькими сообщениями.

    Под последним сообщением — кнопка «Главное меню» (если на странице есть место, иначе отдельным рядом-сообщением).
    """
    pages = keyboards.one_per_row(buttons)
    if not pages:
        await send_text(api, user_id, empty_text, main_menu_rows())
        return
    if len(pages[-1]) < keyboards.MAX_KEYBOARD_ROWS:
        pages[-1] = [*pages[-1], *main_menu_rows()]
    else:
        pages.append(main_menu_rows())
    for index, rows in enumerate(pages):
        await send_text(api, user_id, title if index == 0 else continued_title, rows)
