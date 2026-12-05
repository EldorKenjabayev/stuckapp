import logging
import os
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib import admin
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from maxbot import outbound, staff, texts
from maxbot.api import MaxApiError, upload_payload
from maxbot.bot import MaxBot
from maxbot.forwarding import plan_outgoing
from maxbot.management.commands.startmaxbot import configure_logging
from maxbot.profile import parse_price
from maxbot.web_chat import safe_extension
from tgbot.admin import TelegramUserAdmin, TelegramUserAdminForm
from tgbot.models import Client, Specialist, Specialization, TelegramUser
from webtgbot.models import ChatMessage, ChatSession, UserRequest, WebUser

IN_MEMORY_CHANNEL_LAYER = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}


class FakeMaxApi:
    """Записывает вызовы вместо обращения к MAX API."""

    def __init__(self):
        self.sent = []
        self.answers = []
        self.uploads = []
        self.fail_upload_types = set()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return None

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return {'message': {}}

    async def answer_callback(self, callback_id, notification):
        self.answers.append((callback_id, notification))
        return {'success': True}

    async def upload(self, path, upload_type):
        if upload_type in self.fail_upload_types:
            raise MaxApiError(415, 'unsupported.format', 'Формат не поддерживается')
        self.uploads.append((path, upload_type))
        return {'token': f'tok.{upload_type}'}

    async def download(self, url, destination, max_bytes):
        with open(destination, 'wb') as file_obj:
            file_obj.write(b'fake-jpeg')
        return 'image/jpeg'


def user_payload(user_id, first_name='Иван'):
    return {'user_id': user_id, 'first_name': first_name, 'last_name': None, 'username': None, 'is_bot': False}


def message_update(user_id, text='', attachments=None, chat_type='dialog', first_name='Иван'):
    return {
        'update_type': 'message_created',
        'timestamp': 0,
        'message': {
            'sender': user_payload(user_id, first_name),
            'recipient': {'chat_type': chat_type, 'chat_id': 1, 'user_id': user_id},
            'timestamp': 0,
            'body': {'mid': 'mid.1', 'seq': 1, 'text': text, 'attachments': attachments},
        },
    }


def callback_update(user_id, payload):
    return {
        'update_type': 'message_callback',
        'timestamp': 0,
        'callback': {'timestamp': 0, 'callback_id': 'cb.1', 'payload': payload, 'user': user_payload(user_id)},
        'message': None,
    }


def keyboard_buttons(sent_message):
    for attachment in sent_message.get('attachments') or []:
        if attachment['type'] == 'inline_keyboard':
            return [button for row in attachment['payload']['buttons'] for button in row]
    return []


def media(kind, token):
    return {'type': kind, 'payload': {'token': token, 'url': 'https://example.invalid/file'}}


class MaxBotFlowTests(TestCase):
    def setUp(self):
        self.api = FakeMaxApi()
        self.bot = MaxBot(self.api)
        self.specialization = Specialization.objects.create(name='Психолог')

    def handle(self, update):
        async_to_sync(self.bot.handle_update)(update)

    def make_specialist(self, name, max_user_id=None, telegram_id=None):
        user = TelegramUser.objects.create(first_name=name, telegram_id=telegram_id, max_user_id=max_user_id)
        return Specialist.objects.create(telegram_user=user, specialization=self.specialization, name=name, price=1500)

    def make_client(self, name, max_user_id=None, telegram_id=None, **fields):
        user = TelegramUser.objects.create(first_name=name, telegram_id=telegram_id, max_user_id=max_user_id)
        return Client.objects.create(telegram_user=user, **fields)

    def link(self, client, specialist):
        client.specialist = specialist
        client.save()
        specialist.client = client
        specialist.save()

    def sent_to(self, user_id):
        return [message for message in self.api.sent if message.get('user_id') == user_id]

    # ─── Регистрация и меню ───────────────────────────────

    def test_bot_started_registers_client_and_shows_menu(self):
        self.handle({'update_type': 'bot_started', 'chat_id': 5, 'user': user_payload(100)})

        self.assertTrue(Client.objects.filter(telegram_user__max_user_id=100).exists())
        payloads = [button['payload'] for button in keyboard_buttons(self.api.sent[-1])]
        self.assertEqual(payloads, ['list', 'tinder', 'supgroups', 'leave_query'])

    # ─── Приветствие и кнопки ─────────────────────────────

    def test_bot_started_sends_welcome_card_with_image_first(self):
        self.handle({'update_type': 'bot_started', 'chat_id': 5, 'user': user_payload(100)})
        self.handle({'update_type': 'bot_started', 'chat_id': 6, 'user': user_payload(101)})

        card = self.api.sent[0]
        self.assertEqual(card['text'], texts.WELCOME_CARD)
        self.assertIn('https://max.ru/channel_stuck', card['text'])
        self.assertEqual(card['attachments'], [{'type': 'image', 'payload': {'token': 'tok.image'}}])
        self.assertEqual(len(self.api.uploads), 1)  # картинка загружается один раз

    def test_welcome_card_is_sent_without_image_if_upload_fails(self):
        self.api.fail_upload_types = {'image'}

        self.handle({'update_type': 'bot_started', 'chat_id': 5, 'user': user_payload(100)})

        self.assertEqual(self.api.sent[0]['text'], texts.WELCOME_CARD)
        self.assertNotIn('attachments', self.api.sent[0])
        self.assertIn('Привет', self.api.sent[-1]['text'])

    def test_start_command_also_shows_welcome_card(self):
        self.handle(message_update(100, '/start'))

        self.assertEqual(self.api.sent[0]['text'], texts.WELCOME_CARD)
        self.assertIn('Привет', self.api.sent[-1]['text'])

    def test_session_messages_have_stop_button_and_it_ends_session(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        client = self.make_client('Иван', max_user_id=100)

        self.handle(callback_update(100, f'contact_{specialist.id}'))
        self.assertIn(texts.BUTTON_STOP_SESSION, self.sent_to(100)[-1]['text'])  # текст ведёт к кнопке, а не только к /stop
        self.assertIn('stop', [b['payload'] for b in keyboard_buttons(self.sent_to(100)[-1])])
        self.assertIn('stop', [b['payload'] for b in keyboard_buttons(self.sent_to(300)[-1])])

        self.handle(callback_update(100, 'stop'))

        client.refresh_from_db()
        self.assertIsNone(client.specialist_id)
        self.assertIn('menu', [b['payload'] for b in keyboard_buttons(self.sent_to(100)[-1])])

    def test_client_menu_during_session_offers_stop_button(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        self.link(self.make_client('Иван', max_user_id=100), specialist)

        self.handle(callback_update(100, 'menu'))

        greeting = self.sent_to(100)[-1]
        self.assertIn(texts.BUTTON_STOP_SESSION, greeting['text'])
        self.assertEqual([b['payload'] for b in keyboard_buttons(greeting)], [f'specialist_{specialist.id}', 'stop'])

    def test_specialist_menu_offers_stop_button_only_during_session(self):
        specialist = self.make_specialist('Анна', max_user_id=300)

        self.handle(callback_update(300, 'menu'))
        self.assertEqual([b['payload'] for b in keyboard_buttons(self.sent_to(300)[-1])], ['profile'])

        self.link(self.make_client('Иван', max_user_id=100), specialist)
        self.handle(callback_update(300, 'menu'))

        greeting = self.sent_to(300)[-1]
        self.assertIn(texts.GREETING_SPECIALIST_IN_SESSION, greeting['text'])
        self.assertEqual([b['payload'] for b in keyboard_buttons(greeting)], ['profile', 'stop'])

    def test_start_button_text_shows_greeting_for_specialist(self):
        # В MAX кнопка «Старт» отправляет обычный текст «Старт», а не команду /start
        self.make_specialist('Анна', max_user_id=300)

        self.handle(message_update(300, 'Старт'))

        self.assertIn('Вы вошли как специалист', self.sent_to(300)[-1]['text'])
        self.assertEqual([b['payload'] for b in keyboard_buttons(self.sent_to(300)[-1])], ['profile'])

    def test_start_button_text_shows_menu_for_client(self):
        self.handle(message_update(100, 'Start'))

        self.assertEqual([b['payload'] for b in keyboard_buttons(self.api.sent[-1])],
                         ['list', 'tinder', 'supgroups', 'leave_query'])

    def test_start_word_during_session_is_forwarded_not_intercepted(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        self.make_client('Иван', max_user_id=100)
        self.handle(callback_update(100, f'contact_{specialist.id}'))

        self.handle(message_update(100, 'старт'))

        self.assertEqual(self.sent_to(300)[-1]['text'], 'старт')

    def test_main_menu_button_shows_menu_without_welcome_card(self):
        self.handle(callback_update(100, 'menu'))

        payloads = [button['payload'] for button in keyboard_buttons(self.api.sent[-1])]
        self.assertEqual(payloads, ['list', 'tinder', 'supgroups', 'leave_query'])
        self.assertNotIn(texts.WELCOME_CARD, [message['text'] for message in self.api.sent])

    def test_specialist_card_has_main_menu_button(self):
        specialist = self.make_specialist('Анна', max_user_id=300)

        self.handle(callback_update(100, f'specialist_{specialist.id}'))

        self.assertEqual([b['payload'] for b in keyboard_buttons(self.api.sent[-1])],
                         [f'contact_{specialist.id}', 'menu'])

    def test_start_does_not_overwrite_telegram_profile_names(self):
        specialist = self.make_specialist('Анна', max_user_id=200, telegram_id=1)

        self.handle(message_update(200, '/start', first_name='MaxName'))

        specialist.telegram_user.refresh_from_db()
        self.assertEqual(specialist.telegram_user.first_name, 'Анна')
        self.assertIn('Вы вошли как специалист', self.api.sent[-1]['text'])

    def test_group_chat_messages_are_ignored(self):
        self.handle(message_update(100, '/start', chat_type='chat'))

        self.assertEqual(self.api.sent, [])

    # ─── Каталог ──────────────────────────────────────────

    def test_specialist_list_shows_only_max_reachable_specialists(self):
        reachable = self.make_specialist('В MAX', max_user_id=300)
        self.make_specialist('Только Telegram', telegram_id=301)

        self.handle(callback_update(100, f'special_{self.specialization.id}'))

        payloads = [button['payload'] for button in keyboard_buttons(self.api.sent[-1])]
        self.assertEqual(payloads, [f'specialist_{reachable.id}', 'menu'])

    def test_long_specialist_list_is_split_into_pages(self):
        for index in range(31):
            self.make_specialist(f'Спец {index}', max_user_id=1000 + index)

        self.handle(callback_update(100, f'special_{self.specialization.id}'))

        # 30 специалистов, затем последний + кнопка «Главное меню»
        self.assertEqual([len(keyboard_buttons(message)) for message in self.api.sent], [30, 2])
        self.assertEqual(keyboard_buttons(self.api.sent[-1])[-1]['payload'], 'menu')

    # ─── Сессии ───────────────────────────────────────────

    def test_contact_starts_session_and_notifies_specialist(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        client = self.make_client('Иван', max_user_id=100)

        self.handle(callback_update(100, f'contact_{specialist.id}'))

        client.refresh_from_db()
        specialist.refresh_from_db()
        self.assertEqual(client.specialist_id, specialist.id)
        self.assertEqual(specialist.client_id, client.id)
        self.assertIn('Начато общение со специалистом', self.sent_to(100)[-1]['text'])
        self.assertEqual(self.sent_to(300)[-1]['text_format'], 'html')

    def test_client_can_start_session_again_with_same_specialist(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        client = self.make_client('Иван', max_user_id=100)
        client.connected_specialists.add(specialist)  # уже общались раньше — это не мешает

        self.handle(callback_update(100, f'contact_{specialist.id}'))

        specialist.refresh_from_db()
        self.assertEqual(specialist.client_id, client.id)
        self.assertIn('Начато общение со специалистом', self.sent_to(100)[-1]['text'])

    def test_session_history_is_kept_per_specialist(self):
        used = self.make_specialist('Анна', max_user_id=300)
        other = self.make_specialist('Мария', max_user_id=301)
        client = self.make_client('Иван', max_user_id=100)
        client.connected_specialists.add(used)

        self.handle(callback_update(100, f'contact_{other.id}'))

        client.refresh_from_db()
        self.assertEqual(client.specialist_id, other.id)
        self.assertEqual(set(client.connected_specialists.values_list('id', flat=True)), {used.id, other.id})

    def test_stale_relation_older_than_a_day_is_released(self):
        specialist = self.make_specialist('Анна', max_user_id=300, telegram_id=3)
        stale_client = self.make_client('Клиент TG', telegram_id=4)
        self.link(stale_client, specialist)
        Client.objects.filter(pk=stale_client.pk).update(updated_at=timezone.now() - timedelta(hours=25))
        self.make_client('Иван', max_user_id=100)

        self.handle(callback_update(100, f'contact_{specialist.id}'))

        stale_client.refresh_from_db()
        specialist.refresh_from_db()
        self.assertIsNone(stale_client.specialist_id)
        self.assertEqual(specialist.client.telegram_user.max_user_id, 100)

    def test_missing_client_record_is_created_on_contact(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        TelegramUser.objects.create(first_name='Иван', max_user_id=100)  # клиентскую запись удалили

        self.handle(callback_update(100, f'contact_{specialist.id}'))

        specialist.refresh_from_db()
        self.assertEqual(specialist.client.telegram_user.max_user_id, 100)

    def test_specialist_start_does_not_create_client_record(self):
        specialist = self.make_specialist('Анна', max_user_id=300)

        self.handle(message_update(300, '/start'))

        self.assertFalse(Client.objects.filter(telegram_user=specialist.telegram_user).exists())

    def test_contact_rejected_when_specialist_busy_in_telegram(self):
        specialist = self.make_specialist('Анна', max_user_id=300, telegram_id=3)
        self.link(self.make_client('Клиент TG', telegram_id=4), specialist)
        self.make_client('Иван', max_user_id=100)

        self.handle(callback_update(100, f'contact_{specialist.id}'))

        self.assertEqual(self.api.answers, [('cb.1', texts.SPECIALIST_BUSY)])

    def test_session_messages_are_forwarded_by_attachment_token(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        self.link(self.make_client('Иван', max_user_id=100), specialist)

        self.handle(message_update(100, 'Привет', attachments=[media('image', 'img.1'), media('file', 'file.1')]))

        forwarded = self.sent_to(300)
        self.assertEqual(forwarded[0]['text'], 'Привет')
        self.assertEqual(forwarded[0]['attachments'], [{'type': 'image', 'payload': {'token': 'img.1'}}])
        self.assertEqual(forwarded[1]['attachments'], [{'type': 'file', 'payload': {'token': 'file.1'}}])

    def test_partner_only_in_telegram_gets_hint_instead_of_forward(self):
        specialist = self.make_specialist('Анна', max_user_id=300, telegram_id=3)
        self.link(self.make_client('Клиент TG', telegram_id=4), specialist)

        self.handle(message_update(300, 'Здравствуйте'))

        self.assertEqual([message['text'] for message in self.api.sent], [texts.PARTNER_IN_TELEGRAM])

    def test_stop_ends_session_and_client_can_start_again(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        client = self.make_client('Иван', max_user_id=100)
        self.handle(callback_update(100, f'contact_{specialist.id}'))

        self.handle(message_update(100, '/stop'))

        client.refresh_from_db()
        specialist.refresh_from_db()
        self.assertIsNone(client.specialist_id)
        self.assertIsNone(specialist.client_id)
        self.assertTrue(client.connected_specialists.filter(pk=specialist.pk).exists())
        self.assertIn('Сессия завершена', self.sent_to(300)[-1]['text'])
        self.assertEqual(self.sent_to(100)[-1]['text'], texts.SESSION_ENDED_SELF)

        self.handle(callback_update(100, f'contact_{specialist.id}'))

        specialist.refresh_from_db()
        self.assertEqual(specialist.client_id, client.id)

    def test_message_reaches_specialist_after_role_was_removed_mid_profile_edit(self):
        # Случай из production: бывший специалист начал менять имя, роль сняли, затем он открыл сессию как клиент
        former = self.make_specialist('Тёма', max_user_id=200)
        specialist = self.make_specialist('Тема', max_user_id=300)
        self.handle(callback_update(200, 'profile_edit_name'))
        former.delete()

        self.handle(callback_update(200, f'contact_{specialist.id}'))
        self.handle(message_update(200, 'Привет'))

        self.assertEqual(self.sent_to(300)[-1]['text'], 'Привет')
        self.assertNotIn(texts.PROFILE_ONLY_SPECIALISTS, [message['text'] for message in self.sent_to(200)])

    def test_message_after_role_removed_is_not_taken_as_profile_value(self):
        former = self.make_specialist('Тёма', max_user_id=200)
        self.handle(callback_update(200, 'profile_edit_name'))
        former.delete()

        self.handle(message_update(200, 'Привет'))

        self.assertEqual([b['payload'] for b in keyboard_buttons(self.api.sent[-1])],
                         ['list', 'tinder', 'supgroups', 'leave_query'])

    def test_button_press_cancels_unfinished_request(self):
        specialist = self.make_specialist('Анна', max_user_id=300)
        self.make_client('Иван', max_user_id=100)
        self.handle(callback_update(100, 'leave_query'))

        self.handle(callback_update(100, f'contact_{specialist.id}'))
        self.handle(message_update(100, 'Привет'))

        self.assertEqual(self.sent_to(300)[-1]['text'], 'Привет')
        self.assertFalse(UserRequest.objects.exists())

    def test_specialist_photo_is_saved_outside_session(self):
        specialist = self.make_specialist('Анна', max_user_id=300)

        self.handle(message_update(300, attachments=[media('image', 'photo.1')]))

        specialist.refresh_from_db()
        self.assertEqual(specialist.max_photo_token, 'photo.1')
        self.assertEqual(self.api.sent[-1]['text'], texts.PHOTO_SAVED)

    # ─── Заявка ───────────────────────────────────────────

    def send_request(self, notified=True):
        with mock.patch('maxbot.staff.notify_telegram_group', return_value=notified) as notify:
            for text in ('/request', 'Иван', 'Не могу спать'):
                self.handle(message_update(100, text))
        return notify

    def test_request_is_saved_and_sent_to_telegram_staff_group(self):
        notify = self.send_request()

        saved = UserRequest.objects.get()
        self.assertEqual((saved.name, saved.problem), ('Иван', 'Не могу спать'))
        self.assertIn('MAX', saved.contact)
        self.assertIn('Не могу спать', notify.await_args.args[0])
        self.assertEqual(self.sent_to(100)[-1]['text'], texts.REQUEST_SENT)

    def test_request_is_kept_even_if_telegram_group_is_unavailable(self):
        self.send_request(notified=False)

        self.assertEqual(UserRequest.objects.count(), 1)
        self.assertEqual(self.sent_to(100)[-1]['text'], texts.REQUEST_SENT)

    def test_request_also_goes_to_max_chat_when_configured(self):
        self.bot.requests_chat_id = -555

        self.send_request()

        self.assertIn('Не могу спать', [m for m in self.api.sent if m.get('chat_id') == -555][-1]['text'])

    def test_telegram_notification_is_skipped_without_token(self):
        self.assertFalse(async_to_sync(staff.notify_telegram_group)('текст', ''))


@override_settings(CHANNEL_LAYERS=IN_MEMORY_CHANNEL_LAYER)
class WebChatBridgeTests(TestCase):
    """Специалист в MAX ↔ клиент в веб-чате."""

    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        media_override = override_settings(MEDIA_ROOT=media_root)
        media_override.enable()
        self.addCleanup(media_override.disable)

        self.api = FakeMaxApi()
        self.bot = MaxBot(self.api)
        specialization = Specialization.objects.create(name='Психолог')
        user = TelegramUser.objects.create(first_name='Анна', max_user_id=300)
        self.specialist = Specialist.objects.create(telegram_user=user, specialization=specialization, name='Анна')
        self.session = ChatSession.objects.create(client=WebUser.objects.create(name='Веб-клиент'),
                                                  specialist=self.specialist)
        self.layer = get_channel_layer()
        self.channel = async_to_sync(self.layer.new_channel)()
        async_to_sync(self.layer.group_add)(f'chat_{self.session.id}', self.channel)

    def handle(self, update):
        async_to_sync(self.bot.handle_update)(update)

    def next_event(self):
        return async_to_sync(self.layer.receive)(self.channel)

    def test_specialist_text_goes_to_web_chat(self):
        self.handle(message_update(300, 'Здравствуйте!'))

        saved = ChatMessage.objects.get(session=self.session)
        self.assertEqual((saved.sender_type, saved.message_type, saved.content),
                         ('specialist', 'text', 'Здравствуйте!'))
        self.assertEqual(self.next_event()['type'], 'typing_indicator')
        event = self.next_event()
        self.assertEqual((event['type'], event['message']['content']), ('chat_message', 'Здравствуйте!'))
        self.assertEqual(self.api.sent, [])

    def test_specialist_photo_is_saved_for_web_chat(self):
        self.handle(message_update(300, attachments=[media('image', 'img.1')]))

        saved = ChatMessage.objects.get(session=self.session)
        self.assertEqual(saved.message_type, 'image')
        self.assertTrue(saved.file.name.endswith('.jpg'))
        self.assertTrue(os.path.exists(saved.file.path))

    def test_specialist_stop_ends_web_session_and_notifies_client(self):
        self.handle(message_update(300, '/stop'))

        self.session.refresh_from_db()
        self.assertFalse(self.session.is_active)
        self.assertEqual(self.next_event()['type'], 'session_expired_notification')
        self.assertIn('Веб-сессия с клиентом', self.api.sent[-1]['text'])

    def test_expired_web_session_is_closed(self):
        ChatSession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now() - timedelta(minutes=1))

        self.handle(message_update(300, 'Вы тут?'))

        self.session.refresh_from_db()
        self.assertFalse(self.session.is_active)
        self.assertEqual(self.api.sent[-1]['text'], texts.WEB_SESSION_EXPIRED)

    def test_specialist_menu_offers_stop_button_during_web_session(self):
        self.handle(callback_update(300, 'menu'))

        self.assertEqual([b['payload'] for b in keyboard_buttons(self.api.sent[-1])], ['profile', 'stop'])

    def test_menu_ignores_expired_web_session_without_closing_it(self):
        # Закрывает её первое сообщение специалиста — с уведомлением WEB_SESSION_EXPIRED
        ChatSession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now() - timedelta(minutes=1))

        self.handle(callback_update(300, 'menu'))

        self.assertEqual([b['payload'] for b in keyboard_buttons(self.api.sent[-1])], ['profile'])
        self.session.refresh_from_db()
        self.assertTrue(self.session.is_active)

    def test_max_client_cannot_take_specialist_busy_in_web_chat(self):
        Client.objects.create(telegram_user=TelegramUser.objects.create(first_name='Иван', max_user_id=100))

        self.handle(callback_update(100, f'contact_{self.specialist.id}'))

        self.assertIn('занят в веб-чате', self.api.answers[-1][1])
        self.specialist.refresh_from_db()
        self.assertIsNone(self.specialist.client_id)


class SpecialistProfileTests(TestCase):
    """Специалист сам меняет профиль через /profile и кнопки."""

    def setUp(self):
        self.api = FakeMaxApi()
        self.bot = MaxBot(self.api)
        self.psychology = Specialization.objects.create(name='Психолог')
        self.coaching = Specialization.objects.create(name='Коуч')
        user = TelegramUser.objects.create(first_name='Анна', max_user_id=300)
        self.specialist = Specialist.objects.create(telegram_user=user, specialization=self.psychology,
                                                    name='Анна', price=1000)

    def handle(self, update):
        async_to_sync(self.bot.handle_update)(update)

    def payloads(self, message):
        return [button['payload'] for button in keyboard_buttons(message)]

    def test_profile_command_shows_card_with_edit_buttons(self):
        self.handle(message_update(300, '/profile'))

        card = self.api.sent[-1]
        self.assertIn('Ваш профиль специалиста', card['text'])
        self.assertIn('Цена сеанса: 1000 руб.', card['text'])
        self.assertIn('profile_edit_name', self.payloads(card))
        self.assertIn('profile_spec', self.payloads(card))

    def test_profile_is_only_for_specialists(self):
        self.handle(message_update(100, '/profile'))

        self.assertEqual(self.api.sent[-1]['text'], texts.PROFILE_ONLY_SPECIALISTS)

    def test_specialist_changes_name_and_price(self):
        self.handle(callback_update(300, 'profile_edit_name'))
        self.handle(message_update(300, 'Анна Петрова'))
        self.handle(callback_update(300, 'profile_edit_price'))
        self.handle(message_update(300, '2 500,50 руб'))

        self.specialist.refresh_from_db()
        self.assertEqual(self.specialist.name, 'Анна Петрова')
        self.assertEqual(self.specialist.price, Decimal('2500.50'))

    def test_invalid_price_keeps_waiting_for_a_value(self):
        self.handle(callback_update(300, 'profile_edit_price'))
        self.handle(message_update(300, 'дорого'))

        self.assertEqual(self.api.sent[-1]['text'], texts.PROFILE_BAD_PRICE)
        self.handle(message_update(300, '900'))
        self.specialist.refresh_from_db()
        self.assertEqual(self.specialist.price, Decimal('900.00'))

    def test_specialist_changes_specialization_and_photo(self):
        self.handle(callback_update(300, 'profile_spec'))
        self.assertIn(f'profile_spec_{self.coaching.id}', self.payloads(self.api.sent[-1]))

        self.handle(callback_update(300, f'profile_spec_{self.coaching.id}'))
        self.handle(callback_update(300, 'profile_edit_photo'))
        self.handle(message_update(300, attachments=[media('image', 'photo.9')]))

        self.specialist.refresh_from_db()
        self.assertEqual(self.specialist.specialization_id, self.coaching.id)
        self.assertEqual(self.specialist.max_photo_token, 'photo.9')

    def test_new_command_cancels_unfinished_edit(self):
        self.handle(callback_update(300, 'profile_edit_name'))
        self.handle(message_update(300, '/help'))
        self.handle(message_update(300, 'Это не имя'))

        self.specialist.refresh_from_db()
        self.assertEqual(self.specialist.name, 'Анна')

    def test_button_press_cancels_unfinished_edit(self):
        self.handle(callback_update(300, 'profile_edit_name'))
        self.handle(callback_update(300, 'menu'))
        self.handle(message_update(300, 'Это не имя'))

        self.specialist.refresh_from_db()
        self.assertEqual(self.specialist.name, 'Анна')

    def test_specialist_start_screen_has_profile_button(self):
        self.handle(message_update(300, '/start'))

        self.assertEqual(self.payloads(self.api.sent[-1]), ['profile'])


class ParsePriceTests(SimpleTestCase):
    def test_accepts_common_formats(self):
        self.assertEqual(parse_price('1500'), Decimal('1500.00'))
        self.assertEqual(parse_price('1 500,5'), Decimal('1500.50'))
        self.assertEqual(parse_price('1500₽'), Decimal('1500.00'))

    def test_rejects_invalid_values(self):
        for text in ('дорого', '-5', 'NaN', '1e12', ''):
            with self.subTest(text=text):
                self.assertIsNone(parse_price(text))


class UploadAndOutboundTests(SimpleTestCase):
    def test_upload_token_is_taken_from_the_right_response(self):
        self.assertEqual(upload_payload({'url': 'u', 'token': 'audio.1'}, ''), {'token': 'audio.1'})
        self.assertEqual(upload_payload({'url': 'u'}, '{"token": "file.1"}'), {'token': 'file.1'})
        photos = {'p1': {'token': 'img.1'}}
        self.assertEqual(upload_payload({'url': 'u'}, '{"photos": {"p1": {"token": "img.1"}}}'),
                         {'photos': photos})
        with self.assertRaises(MaxApiError):
            upload_payload({'url': 'u'}, '<retval>1</retval>')

    def test_unsafe_file_extensions_are_replaced(self):
        self.assertEqual(safe_extension('page.html', 'text/html'), '.bin')
        self.assertEqual(safe_extension('report.PDF', None), '.pdf')
        self.assertEqual(safe_extension(None, 'image/jpeg; charset=binary'), '.jpg')

    def test_web_session_notification_has_stop_button(self):
        fake = FakeMaxApi()

        with mock.patch('maxbot.outbound.open_api', return_value=fake):
            async_to_sync(outbound.send_text)(300, 'Новая веб-сессия', 'html', with_stop_button=True)

        buttons = fake.sent[-1]['attachments'][0]['payload']['buttons']
        self.assertEqual(buttons[0][0]['payload'], 'stop')

    def test_web_voice_rejected_by_max_is_sent_as_file(self):
        fake = FakeMaxApi()
        fake.fail_upload_types = {'audio'}

        with mock.patch('maxbot.outbound.open_api', return_value=fake):
            async_to_sync(outbound.send_web_message)(300, 'voice', '', '/media/voice.webm')

        self.assertEqual(fake.uploads, [('/media/voice.webm', 'file')])
        self.assertEqual(fake.sent[-1]['attachments'], [{'type': 'file', 'payload': {'token': 'tok.file'}}])


class LoggingSetupTests(SimpleTestCase):
    def test_info_logs_enabled_even_if_root_logger_was_configured_earlier(self):
        root = logging.getLogger()
        saved_handlers, saved_level = root.handlers[:], root.level
        root.handlers = [logging.NullHandler()]  # как после неявного basicConfig() из tgbot.dispatcher
        root.setLevel(logging.WARNING)

        def restore():
            for handler in root.handlers:
                handler.close()
            root.handlers = saved_handlers
            root.setLevel(saved_level)
        self.addCleanup(restore)

        configure_logging()

        self.assertEqual(root.level, logging.INFO)
        self.assertEqual(len(root.handlers), 1)
        self.assertNotIsInstance(root.handlers[0], logging.NullHandler)


class PlanOutgoingTests(SimpleTestCase):
    def test_text_goes_with_media_and_sticker_is_sent_alone(self):
        parts = plan_outgoing('Привет', (media('image', 'img.1'), {'type': 'sticker', 'payload': {'code': 'st.1'}}))

        self.assertEqual([(part.text, len(part.attachments)) for part in parts], [('Привет', 1), (None, 1)])
        self.assertEqual(parts[1].attachments, [{'type': 'sticker', 'payload': {'code': 'st.1'}}])

    def test_unsupported_attachments_produce_nothing(self):
        self.assertEqual(plan_outgoing('', ({'type': 'location', 'latitude': 1, 'longitude': 2},)), [])

    def test_more_than_twelve_images_are_split(self):
        parts = plan_outgoing('Фото', tuple(media('image', f'img.{index}') for index in range(13)))

        self.assertEqual([(part.text, len(part.attachments)) for part in parts], [('Фото', 12), (None, 1)])


class AdminMaxLinkingTests(TestCase):
    def form_for(self, telegram_user, max_id):
        data = {'telegram_id': telegram_user.telegram_id or '', 'first_name': telegram_user.first_name,
                'token': telegram_user.token, 'max_id': max_id}
        return TelegramUserAdminForm(data=data, instance=telegram_user)

    def test_linking_releases_profile_created_by_max_bot(self):
        stub_user = TelegramUser.objects.create(first_name='Анна MAX', max_user_id=300)
        Client.objects.create(telegram_user=stub_user)
        main_user = TelegramUser.objects.create(first_name='Анна', telegram_id=10)

        form = self.form_for(main_user, 300)
        self.assertTrue(form.is_valid(), form.errors)
        TelegramUserAdmin(TelegramUser, admin.site).save_model(None, form.save(commit=False), form, change=True)

        stub_user.refresh_from_db()
        main_user.refresh_from_db()
        self.assertIsNone(stub_user.max_user_id)
        self.assertEqual(main_user.max_user_id, 300)

    def test_linking_rejected_when_id_belongs_to_telegram_profile(self):
        TelegramUser.objects.create(first_name='Другой', telegram_id=11, max_user_id=400)
        main_user = TelegramUser.objects.create(first_name='Анна', telegram_id=10)

        form = self.form_for(main_user, 400)

        self.assertFalse(form.is_valid())
        self.assertIn('max_id', form.errors)
