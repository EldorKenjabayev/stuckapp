"""Самостоятельная настройка профиля специалиста в MAX: команда /profile и кнопки под сообщением.

Специалист меняет имя, описание, цену, специализацию и фото. Видимость в каталоге (is_active) — только администратор.
"""
import re
from decimal import Decimal, InvalidOperation

from asgiref.sync import sync_to_async

from maxbot import keyboards, screens, services, texts
from maxbot.api import MaxApi
from maxbot.updates import IncomingMessage, MaxUser

PAYLOAD_SHOW = 'profile'
PAYLOAD_CANCEL = 'profile_cancel'
PAYLOAD_CHOOSE_SPECIALIZATION = 'profile_spec'
EDIT_PAYLOAD_PREFIX = 'profile_edit_'
SPECIALIZATION_PAYLOAD = re.compile(r'^profile_spec_(\d+)$')

FIELD_NAME = 'name'
FIELD_DESCRIPTION = 'description'
FIELD_PRICE = 'price'
FIELD_PHOTO = 'photo'
PROMPTS = {
    FIELD_NAME: texts.PROFILE_ASK_NAME,
    FIELD_DESCRIPTION: texts.PROFILE_ASK_DESCRIPTION,
    FIELD_PRICE: texts.PROFILE_ASK_PRICE,
    FIELD_PHOTO: texts.PROFILE_ASK_PHOTO,
}
NAME_MIN_LENGTH, NAME_MAX_LENGTH = 2, 100
DESCRIPTION_MAX_LENGTH = 2000
MAX_PRICE = Decimal('99999999.99')  # поле price: max_digits=10, decimal_places=2
PRICE_SUFFIX = re.compile(r'(руб\.?|р\.?|₽)$', re.IGNORECASE)


class ProfileFlow:
    def __init__(self, api: MaxApi):
        self.api = api
        # Какое поле специалист сейчас вводит; в памяти, как черновики заявок
        self._editing: dict[int, str] = {}

    def reset(self, user_id: int) -> None:
        self._editing.pop(user_id, None)

    async def show(self, user_id: int) -> None:
        profile = await sync_to_async(services.get_own_profile)(user_id)
        if profile is None:
            await screens.send_text(self.api, user_id, texts.PROFILE_ONLY_SPECIALISTS)
            return
        text = texts.PROFILE_CARD.format(
            name=profile.name,
            specialization=profile.specialization,
            price=profile.price,
            description=profile.description or '—',
            photo=texts.PROFILE_PHOTO_YES if profile.photo_token else texts.PROFILE_PHOTO_NO,
            visible=texts.PROFILE_VISIBLE if profile.is_active else texts.PROFILE_HIDDEN,
        )
        await screens.send_card(self.api, user_id, text, profile.photo_token, _menu_rows())

    async def handle_callback(self, user: MaxUser, payload: str) -> bool:
        """True — нажатие относится к профилю и обработано."""
        user_id = user.user_id
        if payload == PAYLOAD_SHOW:
            self.reset(user_id)
            await self.show(user_id)
            return True
        if payload == PAYLOAD_CANCEL:
            self.reset(user_id)
            await screens.send_text(self.api, user_id, texts.PROFILE_CANCELLED)
            return True
        if payload == PAYLOAD_CHOOSE_SPECIALIZATION:
            await self._ask_specialization(user_id)
            return True
        match = SPECIALIZATION_PAYLOAD.match(payload)
        if match is not None:
            await self._save(user_id, specialization_id=int(match.group(1)))
            return True
        if payload.startswith(EDIT_PAYLOAD_PREFIX) and payload[len(EDIT_PAYLOAD_PREFIX):] in PROMPTS:
            await self._ask_value(user_id, payload[len(EDIT_PAYLOAD_PREFIX):])
            return True
        return False

    async def handle_message(self, message: IncomingMessage) -> bool:
        """True — сообщение было ответом на запрос нового значения профиля."""
        user_id = message.sender.user_id
        field = self._editing.get(user_id)
        if field is None:
            return False
        if not await sync_to_async(services.is_specialist)(user_id):
            self.reset(user_id)  # роль специалиста сняли во время изменения — это обычное сообщение
            return False

        if field == FIELD_PHOTO:
            photo_token = message.first_attachment_token('image')
            if photo_token is None:
                await screens.send_text(self.api, user_id, texts.PROFILE_NEED_PHOTO, _cancel_rows())
                return True
            await self._save(user_id, max_photo_token=photo_token)
            return True

        text = message.text.strip()
        if not text:
            await screens.send_text(self.api, user_id, texts.PROFILE_NEED_TEXT, _cancel_rows())
            return True
        value, error = parse_field(field, text)
        if error:
            await screens.send_text(self.api, user_id, error, _cancel_rows())
            return True
        await self._save(user_id, **{field: value})
        return True

    async def _ask_value(self, user_id: int, field: str) -> None:
        if not await sync_to_async(services.is_specialist)(user_id):
            await screens.send_text(self.api, user_id, texts.PROFILE_ONLY_SPECIALISTS)
            return
        self._editing[user_id] = field
        await screens.send_text(self.api, user_id, PROMPTS[field], _cancel_rows())

    async def _ask_specialization(self, user_id: int) -> None:
        if not await sync_to_async(services.is_specialist)(user_id):
            await screens.send_text(self.api, user_id, texts.PROFILE_ONLY_SPECIALISTS)
            return
        self.reset(user_id)
        items = await sync_to_async(services.list_specializations)()
        buttons = [keyboards.callback_button(name, f'profile_spec_{pk}') for pk, name in items]
        await screens.send_button_list(self.api, user_id, texts.PROFILE_CHOOSE_SPECIALIZATION,
                                       texts.PROFILE_CHOOSE_SPECIALIZATION, buttons,
                                       empty_text=texts.NO_SPECIALISTS_AT_ALL)

    async def _save(self, user_id: int, **fields) -> None:
        self.reset(user_id)
        if not await sync_to_async(services.update_own_profile)(user_id, **fields):
            await screens.send_text(self.api, user_id, texts.PROFILE_ONLY_SPECIALISTS)
            return
        await screens.send_text(self.api, user_id, texts.PROFILE_SAVED)
        await self.show(user_id)


def parse_field(field: str, text: str) -> tuple[object, str | None]:
    """(значение, текст ошибки) для имени, описания и цены."""
    if field == FIELD_NAME:
        if not NAME_MIN_LENGTH <= len(text) <= NAME_MAX_LENGTH:
            return None, texts.PROFILE_BAD_NAME
        return text, None
    if field == FIELD_DESCRIPTION:
        if len(text) > DESCRIPTION_MAX_LENGTH:
            return None, texts.PROFILE_BAD_DESCRIPTION
        return text, None
    if field == FIELD_PRICE:
        price = parse_price(text)
        return (price, None) if price is not None else (None, texts.PROFILE_BAD_PRICE)
    raise ValueError(f'Неизвестное поле профиля: {field}')


def parse_price(text: str) -> Decimal | None:
    """'1500', '1 500', '1500,50', '1500 руб' → Decimal; иначе None."""
    normalized = PRICE_SUFFIX.sub('', text.strip()).replace(' ', '').replace(' ', '').replace(',', '.')
    try:
        price = Decimal(normalized)
    except InvalidOperation:
        return None
    if not price.is_finite() or price < 0 or price > MAX_PRICE:
        return None
    return price.quantize(Decimal('0.01'))


def _menu_rows() -> list[list[dict]]:
    return [
        [keyboards.callback_button(texts.PROFILE_BUTTON_NAME, f'{EDIT_PAYLOAD_PREFIX}{FIELD_NAME}'),
         keyboards.callback_button(texts.PROFILE_BUTTON_PRICE, f'{EDIT_PAYLOAD_PREFIX}{FIELD_PRICE}')],
        [keyboards.callback_button(texts.PROFILE_BUTTON_DESCRIPTION, f'{EDIT_PAYLOAD_PREFIX}{FIELD_DESCRIPTION}')],
        [keyboards.callback_button(texts.PROFILE_BUTTON_SPECIALIZATION, PAYLOAD_CHOOSE_SPECIALIZATION)],
        [keyboards.callback_button(texts.PROFILE_BUTTON_PHOTO, f'{EDIT_PAYLOAD_PREFIX}{FIELD_PHOTO}')],
    ]


def _cancel_rows() -> list[list[dict]]:
    return [[keyboards.callback_button(texts.PROFILE_BUTTON_CANCEL, PAYLOAD_CANCEL)]]
