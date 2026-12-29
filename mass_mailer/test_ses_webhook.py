# -*- coding: utf-8 -*-
import base64
import datetime
import json
from unittest.mock import MagicMock, patch

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from django.test import TestCase, override_settings
from pybb.models import Category, Forum, Topic

from custom_user.models import User
from mass_mailer import ses_webhook
from mass_mailer.models import PROFILE_STATUS_COMPLAINED, Profile, SesFeedbackEvent


def _generate_test_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u'sns.eu-west-1.amazonaws.com')])
    now = datetime.datetime.utcnow()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=7))
        .sign(key, hashes.SHA256(), default_backend())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    return key, pem


class SesSnsWebhookTests(TestCase):
    CERT_URL = 'https://sns.eu-west-1.amazonaws.com/SimpleNotificationService-test.pem'
    TOPIC_ARN = 'arn:aws:sns:eu-west-1:123456789012:le-francais-ses-feedback'

    @classmethod
    def setUpClass(cls):
        super(SesSnsWebhookTests, cls).setUpClass()
        cls.priv_key, cls.cert_pem = _generate_test_cert()

    def setUp(self):
        ses_webhook._CERT_CACHE.clear()
        self.user = User.objects.create_user(
            username='hookuser',
            email='hookuser@example.com',
            password='pw',
        )
        cat = Category.objects.create(name='Cat')
        forum = Forum.objects.create(name='Forum', category=cat)
        self.topic = Topic.objects.create(forum=forum, name='Topic', user=self.user)
        self.topic.subscribers.add(self.user)

    def _sign_envelope(self, payload, sig_version='1'):
        env = dict(payload)
        env.setdefault('SigningCertURL', self.CERT_URL)
        env.setdefault('SignatureVersion', sig_version)
        env.setdefault('TopicArn', self.TOPIC_ARN)
        env.setdefault('Timestamp', '2026-12-29T12:00:00.000Z')
        env.setdefault('MessageId', 'msg-001')

        canonical = ses_webhook.build_sns_canonical_bytes(env)
        algo = hashes.SHA1() if sig_version == '1' else hashes.SHA256()
        sig = self.priv_key.sign(canonical, padding.PKCS1v15(), algo)
        env['Signature'] = base64.b64encode(sig).decode('ascii')
        return env

    def _mock_cert_response(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.content = self.cert_pem
        return resp

    def test_rejects_s3_or_http_signing_cert_urls_without_network_fetch(self):
        for bad_url in (
            'https://attacker.s3.eu-west-1.amazonaws.com/cert.pem',
            'http://sns.eu-west-1.amazonaws.com/SimpleNotificationService-1.pem',
            'https://sns.eu-west-1.amazonaws.com.evil.org/SimpleNotificationService-1.pem',
            'https://sns.eu-west-1.amazonaws.com/not-a-pem.txt',
            'https://evil.example\\@sns.eu-west-1.amazonaws.com/cert.pem',
            'https://user:pass@sns.eu-west-1.amazonaws.com/cert.pem',
            'https://sns.eu-west-1.amazonaws.com:8443/cert.pem',
            'https://sns.eu-west-1.amazonaws.com\n/cert.pem',
        ):
            self.assertFalse(ses_webhook.is_trusted_sns_cert_url(bad_url), bad_url)

        env = self._sign_envelope({
            'Type': 'Notification',
            'SigningCertURL': 'https://attacker.s3.eu-west-1.amazonaws.com/cert.pem',
            'Message': json.dumps({'notificationType': 'Complaint'}),
        })
        with patch('mass_mailer.ses_webhook.requests.get') as mock_get:
            resp = self.client.post(
                '/ses/event-webhook/',
                data=json.dumps(env),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400)
            mock_get.assert_not_called()
        self.assertEqual(self.topic.subscribers.count(), 1)

    def test_subscription_confirmation_fetches_subscribe_url(self):
        sub_url = 'https://sns.eu-west-1.amazonaws.com/?Action=ConfirmSubscription&Token=abc'
        env = self._sign_envelope({
            'Type': 'SubscriptionConfirmation',
            'Token': 'abc',
            'Message': 'Confirm subscription',
            'SubscribeURL': sub_url,
        })
        with patch('mass_mailer.ses_webhook.requests.get') as mock_get:
            confirm_resp = MagicMock(status_code=200)
            mock_get.side_effect = [self._mock_cert_response(), confirm_resp]
            resp = self.client.post(
                '/ses/event-webhook/',
                data=json.dumps(env),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(mock_get.call_count, 2)
            self.assertEqual(
                mock_get.call_args_list[0],
                ((self.CERT_URL,), {'timeout': 5, 'allow_redirects': False}),
            )
            self.assertEqual(
                mock_get.call_args_list[1],
                ((sub_url,), {'timeout': 10, 'allow_redirects': False}),
            )

    def test_subscription_confirmation_returns_400_on_non_2xx_status(self):
        sub_url = 'https://sns.eu-west-1.amazonaws.com/?Action=ConfirmSubscription&Token=abc'
        env = self._sign_envelope({
            'Type': 'SubscriptionConfirmation',
            'Token': 'abc',
            'Message': 'Confirm subscription',
            'SubscribeURL': sub_url,
        })
        with patch('mass_mailer.ses_webhook.requests.get') as mock_get:
            confirm_resp = MagicMock(status_code=500)
            mock_get.side_effect = [self._mock_cert_response(), confirm_resp]
            resp = self.client.post(
                '/ses/event-webhook/',
                data=json.dumps(env),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(mock_get.call_count, 2)
            self.assertEqual(
                mock_get.call_args_list[1],
                ((sub_url,), {'timeout': 10, 'allow_redirects': False}),
            )

    def test_identity_complaint_without_subject_and_configset_complaint_with_subject(self):
        # 1) Identity notification (`notificationType`, no Subject key, SHA1 SignatureVersion 1)
        msg1 = {
            'notificationType': 'Complaint',
            'mail': {'messageId': 'ses-id-1'},
            'complaint': {
                'feedbackId': 'fb-1',
                'complaintFeedbackType': 'abuse',
                'complainedRecipients': [{'emailAddress': 'hookuser@example.com'}],
            },
        }
        env1 = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-1', 'Message': json.dumps(msg1)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp1 = self.client.post('/ses/event-webhook/', data=json.dumps(env1), content_type='application/json')
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 0)
        self.assertEqual(Profile.objects.get(user=self.user).status, PROFILE_STATUS_COMPLAINED)

        # 2) Configuration Set event (`eventType`, non-empty Subject, SHA256 SignatureVersion 2)
        other = User.objects.create_user(username='otheruser', email='other@example.com', password='pw')
        self.topic.subscribers.add(other)
        msg2 = {
            'eventType': 'Complaint',
            'mail': {'messageId': 'ses-id-2'},
            'complaint': {
                'feedbackId': 'fb-2',
                'complaintFeedbackType': 'abuse',
                'complainedRecipients': [{'emailAddress': 'other@example.com'}],
            },
        }
        env2 = self._sign_envelope(
            {
                'Type': 'Notification',
                'MessageId': 'sns-2',
                'Subject': 'Amazon SES Email Event Notification',
                'Message': json.dumps(msg2),
            },
            sig_version='2',
        )
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp2 = self.client.post('/ses/event-webhook/', data=json.dumps(env2), content_type='application/json')
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=other.pk).count(), 0)

    def test_permanent_bounce_unsubscribes_but_transient_bounce_does_not(self):
        transient_msg = {
            'notificationType': 'Bounce',
            'mail': {'messageId': 'ses-t1'},
            'bounce': {
                'bounceType': 'Transient',
                'bounceSubType': 'MailboxFull',
                'feedbackId': 'fb-t1',
                'bouncedRecipients': [{'emailAddress': 'hookuser@example.com'}],
            },
        }
        env_t = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-t1', 'Message': json.dumps(transient_msg)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp_t = self.client.post('/ses/event-webhook/', data=json.dumps(env_t), content_type='application/json')
        self.assertEqual(resp_t.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 1)
        ev = SesFeedbackEvent.objects.get(sns_message_id='sns-t1')
        self.assertFalse(ev.action_taken)
        self.assertEqual(ev.event_type, SesFeedbackEvent.EVENT_BOUNCE_TRANSIENT)

        perm_msg = {
            'notificationType': 'Bounce',
            'mail': {'messageId': 'ses-p1'},
            'bounce': {
                'bounceType': 'Permanent',
                'bounceSubType': 'General',
                'feedbackId': 'fb-p1',
                'bouncedRecipients': [{'emailAddress': 'hookuser@example.com'}],
            },
        }
        env_p = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-p1', 'Message': json.dumps(perm_msg)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp_p = self.client.post('/ses/event-webhook/', data=json.dumps(env_p), content_type='application/json')
        self.assertEqual(resp_p.status_code, 200)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 0)

    @override_settings(AWS_SES_SNS_TOPIC_ARNS=['arn:aws:sns:eu-west-1:999999999999:allowed-topic'])
    def test_rejects_tampered_signature_and_disallowed_topic_arn(self):
        msg = {
            'notificationType': 'Complaint',
            'mail': {'messageId': 'ses-x'},
            'complaint': {'complainedRecipients': [{'emailAddress': 'hookuser@example.com'}]},
        }
        env = self._sign_envelope({'Type': 'Notification', 'MessageId': 'sns-x', 'Message': json.dumps(msg)})
        with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
            resp_forbidden = self.client.post('/ses/event-webhook/', data=json.dumps(env), content_type='application/json')
        self.assertEqual(resp_forbidden.status_code, 403)
        self.assertEqual(self.topic.subscribers.filter(pk=self.user.pk).count(), 1)

        env_tampered = dict(env)
        env_tampered['Message'] = json.dumps({'notificationType': 'Delivery'})
        with override_settings(AWS_SES_SNS_TOPIC_ARNS=[]):
            with patch('mass_mailer.ses_webhook.requests.get', return_value=self._mock_cert_response()):
                resp_bad = self.client.post('/ses/event-webhook/', data=json.dumps(env_tampered), content_type='application/json')
        self.assertEqual(resp_bad.status_code, 400)
