import json
from unittest import mock

from asgiref.sync import async_to_sync
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from maxbot.api import MaxApiError
from tgbot.models import Specialist, Specialization, TelegramUser
from webtgbot import delivery
from webtgbot.delivery import SpecialistAddress
from webtgbot.models import ChatMessage, ChatSession, WebUser


class SpecialistAddressTests(SimpleTestCase):
    def test_max_has_priority_over_telegram(self):
        self.assertEqual(SpecialistAddress(telegram_id=1, max_user_id=2).platform, 'max')
        self.assertEqual(SpecialistAddress(telegram_id=None, max_user_id=2).platform, 'max')
        self.assertEqual(SpecialistAddress(telegram_id=1, max_user_id=None).platform, 'telegram')
        self.assertIsNone(SpecialistAddress(telegram_id=None, max_user_id=None).platform)


class DeliverClientMessageTests(TestCase):
    """Сообщение клиента из веб-чата уходит специалисту в его мессенджер."""

    def make_client_message(self, telegram_id=None, max_user_id=None):
        specialization = Specialization.objects.create(name='Психолог')
        user = TelegramUser.objects.create(first_name='Анна', telegram_id=telegram_id, max_user_id=max_user_id)
        specialist = Specialist.objects.create(telegram_user=user, specialization=specialization)
        session = ChatSession.objects.create(client=WebUser.objects.create(name='Веб'), specialist=specialist)
        return ChatMessage.objects.create(session=session, sender_type='client', content='Привет')

    def deliver(self, message, max_error=None):
        with mock.patch('maxbot.outbound.send_web_message', side_effect=max_error) as send_max, \
                mock.patch('webtgbot.delivery.forward_web_message_to_telegram') as send_telegram:
            async_to_sync(delivery.deliver_client_message)(message.id)
        return send_max, send_telegram

    def test_specialist_linked_to_both_bots_gets_it_in_max(self):
        message = self.make_client_message(telegram_id=1, max_user_id=2)

        send_max, send_telegram = self.deliver(message)

        send_max.assert_awaited_once_with(2, 'text', 'Привет', None)
        send_telegram.assert_not_awaited()

    def test_telegram_only_specialist_gets_it_in_telegram(self):
        message = self.make_client_message(telegram_id=1)

        send_max, send_telegram = self.deliver(message)

        send_max.assert_not_awaited()
        send_telegram.assert_awaited_once_with(message.id)

    def test_max_failure_falls_back_to_telegram(self):
        message = self.make_client_message(telegram_id=1, max_user_id=2)

        _, send_telegram = self.deliver(message, max_error=MaxApiError(0, 'not.configured', 'нет токена'))

        send_telegram.assert_awaited_once_with(message.id)


class CreateSessionTests(TestCase):
    """Ограничения на повторную сессию с тем же специалистом нет."""

    def test_client_can_start_session_again_with_same_specialist(self):
        specialization = Specialization.objects.create(name='Психолог')
        specialist = Specialist.objects.create(
            telegram_user=TelegramUser.objects.create(first_name='Анна', telegram_id=1),
            specialization=specialization, name='Анна')
        web_user = WebUser.objects.create(name='Иван')
        ChatSession.objects.create(client=web_user, specialist=specialist, is_active=False)  # прошлая сессия

        with mock.patch('webtgbot.views.notify_session_started', new=mock.AsyncMock()):
            response = self.client.post(
                reverse('webtgbot:create_session'),
                data=json.dumps({'token': web_user.session_token, 'specialist_id': specialist.id}),
                content_type='application/json')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(ChatSession.objects.filter(client=web_user, specialist=specialist, is_active=True).exists())
