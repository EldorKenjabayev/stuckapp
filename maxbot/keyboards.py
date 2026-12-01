"""Inline-клавиатуры MAX (вложение типа inline_keyboard)."""

MAX_BUTTON_TEXT_LENGTH = 128
MAX_KEYBOARD_ROWS = 30


def callback_button(text: str, payload: str) -> dict:
    return {'type': 'callback', 'text': text[:MAX_BUTTON_TEXT_LENGTH], 'payload': payload}


def link_button(text: str, url: str) -> dict:
    return {'type': 'link', 'text': text[:MAX_BUTTON_TEXT_LENGTH], 'url': url}


def inline_keyboard(rows: list[list[dict]]) -> dict:
    return {'type': 'inline_keyboard', 'payload': {'buttons': rows}}


def one_per_row(buttons: list[dict]) -> list[list[list[dict]]]:
    """Кнопки по одной в ряд, разбитые на клавиатуры по MAX_KEYBOARD_ROWS рядов (лимит MAX)."""
    rows = [[button] for button in buttons]
    return [rows[start:start + MAX_KEYBOARD_ROWS] for start in range(0, len(rows), MAX_KEYBOARD_ROWS)]
