from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import TestCase

from tgbot.logics.order import create_relation, get_specialist_dict, get_specialists_dict
from tgbot.models import Client, Specialist, Specialization, TelegramUser


class AdminSectionsTests(TestCase):
    """Разделы «Telegram бот» и «MAX бот» в админке показывают только записи своей платформы."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser('admin', 'admin@example.invalid', 'test-pass'))
        self.telegram_only = TelegramUser.objects.create(first_name='TG', telegram_id=1)
        self.max_only = TelegramUser.objects.create(first_name='MAX', max_user_id=2)
        self.both = TelegramUser.objects.create(first_name='Both', telegram_id=3, max_user_id=4)
        self.specialization = Specialization.objects.create(name='Психолог')

    def changelist(self, path, **params):
        response = self.client.get(f'/admin/{path}/', params)
        self.assertEqual(response.status_code, 200)
        return set(response.context['cl'].result_list)

    def test_users_are_split_between_sections(self):
        self.assertEqual(self.changelist('tgbot/telegramuser'), {self.telegram_only, self.both})
        self.assertEqual({user.pk for user in self.changelist('maxbot/maxbotuser')},
                         {self.max_only.pk, self.both.pk})

    def test_clients_and_specialists_are_split_between_sections(self):
        telegram_client = Client.objects.create(telegram_user=self.telegram_only)
        max_client = Client.objects.create(telegram_user=self.max_only)
        both_specialist = Specialist.objects.create(telegram_user=self.both, specialization=self.specialization)

        self.assertEqual(self.changelist('tgbot/client'), {telegram_client})
        self.assertEqual({client.pk for client in self.changelist('maxbot/maxbotclient')}, {max_client.pk})
        self.assertEqual(self.changelist('tgbot/specialist'), {both_specialist})
        self.assertEqual({item.pk for item in self.changelist('maxbot/maxbotspecialist')}, {both_specialist.pk})

    def test_max_section_filter_by_telegram_presence(self):
        self.assertEqual({user.pk for user in self.changelist('maxbot/maxbotuser', in_telegram='no')},
                         {self.max_only.pk})

    def test_telegram_section_has_no_max_column(self):
        response = self.client.get('/admin/tgbot/telegramuser/')

        self.assertNotContains(response, 'Есть в MAX')

    def test_max_only_user_is_not_reachable_from_telegram_section(self):
        response = self.client.get(f'/admin/tgbot/telegramuser/{self.max_only.pk}/change/')

        self.assertEqual(response.status_code, 302)  # админка перенаправляет: объекта нет в этом разделе

    def form_choices(self, path, field_name):
        response = self.client.get(f'/admin/{path}/')
        self.assertEqual(response.status_code, 200)
        return {item.pk for item in response.context['adminform'].form.fields[field_name].queryset}

    def test_specialist_form_offers_only_users_of_its_section(self):
        self.assertEqual(self.form_choices('maxbot/maxbotspecialist/add', 'telegram_user'),
                         {self.max_only.pk, self.both.pk})
        self.assertEqual(self.form_choices('tgbot/specialist/add', 'telegram_user'),
                         {self.telegram_only.pk, self.both.pk})

    def test_user_field_is_labelled_by_section(self):
        max_form = self.client.get('/admin/maxbot/maxbotspecialist/add/').context['adminform'].form
        telegram_form = self.client.get('/admin/tgbot/specialist/add/').context['adminform'].form

        self.assertEqual(max_form.fields['telegram_user'].label, 'Пользователь MAX')
        self.assertEqual(telegram_form.fields['telegram_user'].label, 'Пользователь Telegram')
        Specialist.objects.create(telegram_user=self.both, specialization=self.specialization)  # пустой список без шапки
        self.assertContains(self.client.get('/admin/maxbot/maxbotspecialist/'), 'Пользователь MAX')

    def test_client_choice_of_other_platform_is_kept_when_already_selected(self):
        specialist = Specialist.objects.create(telegram_user=self.both, specialization=self.specialization)
        telegram_client = Client.objects.create(telegram_user=self.telegram_only, specialist=specialist)
        specialist.client = telegram_client
        specialist.save()

        choices = self.form_choices(f'maxbot/maxbotspecialist/{specialist.pk}/change', 'client')

        self.assertIn(telegram_client.pk, choices)

    def test_making_a_client_specialist_shows_form_error_instead_of_crash(self):
        Client.objects.create(telegram_user=self.max_only)

        response = self.client.post('/admin/maxbot/maxbotspecialist/add/', {
            'telegram_user': self.max_only.pk, 'specialization': self.specialization.pk, 'price': '0',
            'is_active': 'on',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn('telegram_user', response.context['adminform'].form.errors)
        self.assertFalse(Specialist.objects.filter(telegram_user=self.max_only).exists())

    def test_admin_index_has_separate_sections(self):
        response = self.client.get('/admin/')

        self.assertContains(response, 'Telegram бот')
        self.assertContains(response, 'MAX бот')
        self.assertContains(response, 'Пользователи MAX')


class MaxOnlySpecialistsHiddenInTelegramTests(TestCase):
    """Специалиста без telegram_id Telegram-бот не может уведомить — в TG-списках его быть не должно."""

    def setUp(self):
        self.specialization = Specialization.objects.create(name='Психолог')
        self.telegram_specialist = self._make_specialist('TG', telegram_id=1)
        self._make_specialist('Только MAX', max_user_id=2)

    def _make_specialist(self, name, **ids):
        user = TelegramUser.objects.create(first_name=name, **ids)
        return Specialist.objects.create(telegram_user=user, specialization=self.specialization)

    def test_specialization_list_excludes_max_only_specialists(self):
        specialists = async_to_sync(get_specialist_dict)(self.specialization.id)

        self.assertEqual([item['id'] for item in specialists], [self.telegram_specialist.id])

    def test_tinder_never_picks_max_only_specialist(self):
        for _ in range(5):
            self.assertEqual(async_to_sync(get_specialists_dict)()['id'], self.telegram_specialist.id)


class RepeatSessionTests(TestCase):
    """Ограничения на повторную сессию с тем же специалистом нет."""

    def test_client_can_start_session_again_with_same_specialist(self):
        specialization = Specialization.objects.create(name='Психолог')
        specialist = Specialist.objects.create(
            telegram_user=TelegramUser.objects.create(first_name='Анна', telegram_id=1),
            specialization=specialization, name='Анна')
        client = Client.objects.create(telegram_user=TelegramUser.objects.create(first_name='Иван', telegram_id=2))
        client.connected_specialists.add(specialist)  # уже общались раньше

        ok, error = async_to_sync(create_relation)(client.id, specialist.id)

        self.assertTrue(ok, error)
        specialist.refresh_from_db()
        self.assertEqual(specialist.client_id, client.id)
