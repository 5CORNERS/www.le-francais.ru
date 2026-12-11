import json

from unittest import mock
from django.test import Client
from django.test import TestCase
from django.urls import reverse
from custom_user.models import User
from .consts import PAYMENT_STATUS_CONFIRMED
from .models import Payment, Receipt, ReceiptItem
from .services import MerchantAPI

TEST_TERMINAL_KEY = '1508852342226'
TEST_SECRET_KEY = '123456'
TEST_CHECK_TOKEN = 'fb3a88515c7be9439a4eceac6c08b679c640d34e78899848edfab1adf10f9bb0'


def get_test_merchant_api():
    return MerchantAPI(terminal_key='1525120204909DEMO', secret_key='r8wft99b2dgje74c')


class PaymentsTestCase(TestCase):
    @mock.patch('tinkoff_merchant.views.Notification._merchant_api', get_test_merchant_api())
    def test_notification(self):
        User.objects.create_user(id=763, username='testuser763', email='test763@example.com')
        payment, is_created = Payment.objects.get_or_create(order_id='12', amount=35000, payment_id='22461408', customer_key='763')
        receipt = Receipt.objects.create(payment=payment, email='test763@example.com', taxation='usn_income')
        ReceiptItem.objects.create(receipt=receipt, name='Coffee Cups', price=35000, quantity=1, amount=35000, tax='none', category='coffee_cups', site_quantity=5)

        notification = {
            'Success': True,
            'TerminalKey': '1525120204909DEMO',
            'Status': 'CONFIRMED',
            'ExpDate': '1122',
            'CardId': 4842090,
            'Pan': '430000******0777',
            'Amount': 35000,
            'PaymentId': 22461408,
            'OrderId': '12',
            'Token': 'a4a2fb3deb915437e4df09669f66d7cf69e61af84e4805c01200f62589c02922',
            'ErrorCode': '0',
        }

        resp = Client().post(
            reverse('tinkoff_payment:notification'), json.dumps(notification), content_type='application/json')

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b'OK')

        payment.refresh_from_db()

        self.assertEqual(payment.status, PAYMENT_STATUS_CONFIRMED)
        self.assertTrue(payment.success)


class SSLVerificationTestCase(TestCase):
    def test_get_ca_bundle_path(self):
        from .services import get_ca_bundle_path
        import os

        path = get_ca_bundle_path()
        self.assertTrue(os.path.exists(path))
        self.assertTrue(path.endswith('combined_ca.pem') or path.endswith('russiantrustedca.pem'))

        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()

        self.assertIn('-----BEGIN CERTIFICATE-----', content)
        self.assertIn('-----END CERTIFICATE-----', content)



class GetLogTestCase(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser(
            username='admin_test', email='admin_test@example.com', password='password123'
        )
        self.client = Client()
        self.client.force_login(self.superuser)

    def _create_payment(self, order_id, payment_id, amount, dt, status='CONFIRMED'):
        p = Payment.objects.create(
            order_id=order_id,
            payment_id=payment_id,
            amount=amount,
            status=status,
            customer_key=str(self.superuser.pk)
        )
        receipt = Receipt.objects.create(payment=p, email='admin_test@example.com', taxation='usn_income')
        ReceiptItem.objects.create(
            receipt=receipt, name='Lesson', price=amount, quantity=1, amount=amount,
            tax='none', category='lesson_ticket'
        )
        Payment.objects.filter(pk=p.pk).update(update_date=dt)
        p.refresh_from_db()
        return p

    def test_get_log_annual_with_zero_month(self):
        import datetime
        from django.utils import timezone
        tz = timezone.get_current_timezone()
        dt1 = timezone.make_aware(datetime.datetime(2026, 3, 10, 12, 0), tz)
        dt2 = timezone.make_aware(datetime.datetime(2026, 8, 15, 14, 0), tz)
        dt3 = timezone.make_aware(datetime.datetime(2025, 8, 15, 14, 0), tz)

        p1 = self._create_payment('ord-1', 'pay-1', 10000, dt1)
        p2 = self._create_payment('ord-2', 'pay-2', 20000, dt2)
        p3 = self._create_payment('ord-3', 'pay-3', 30000, dt3)

        # Monthly check for month 03
        resp_m = self.client.get(reverse('tinkoff_payment:get_log', args=['2026', '03']))
        self.assertEqual(resp_m.status_code, 200)
        self.assertEqual(len(resp_m.context['rows']), 1)
        self.assertEqual(resp_m.context['total'], 100)

        # Annual check for month 00
        resp_y = self.client.get(reverse('tinkoff_payment:get_log', args=['2026', '00']))
        self.assertEqual(resp_y.status_code, 200)
        self.assertEqual(len(resp_y.context['rows']), 2)
        self.assertEqual(resp_y.context['total'], 300)
        self.assertEqual(resp_y.context['year'], 2026)
        self.assertEqual(resp_y.context['month'], 0)
        self.assertContains(resp_y, 'Tinkoff Log 2026 00')
