# -*- coding: utf-8 -*-
import base64
import collections
import json
import logging
import re
from urllib.parse import urlparse

import requests
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import View
from django_ses import signals as ses_signals

from mass_mailer.models import SesFeedbackEvent
from mass_mailer.ses_unsubscribe import normalize_email_address, unsubscribe_email

logger = logging.getLogger(__name__)
User = get_user_model()

_SNS_HOST_RE = re.compile(r'^sns\.[a-z0-9-]+\.amazonaws\.com\Z')
_CERT_CACHE = collections.OrderedDict()
_CERT_CACHE_MAX = 32


def is_trusted_sns_url(url):
    if not url or not isinstance(url, str):
        return False
    if any(ord(c) <= 32 or c == '\\' for c in url):
        return False
    parsed = urlparse(url)
    if parsed.scheme != 'https':
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port not in (None, 443):
        return False
    host = (parsed.hostname or '').lower()
    if not _SNS_HOST_RE.match(host):
        return False
    return (parsed.netloc or '').lower() in (host, host + ':443')


def is_trusted_sns_cert_url(url):
    if not is_trusted_sns_url(url):
        return False
    path = urlparse(url).path or ''
    return path.endswith('.pem')


def build_sns_canonical_bytes(notification):
    msg_type = notification.get('Type')
    if msg_type == 'Notification':
        fields = ('Message', 'MessageId', 'Subject', 'Timestamp', 'TopicArn', 'Type')
    elif msg_type in ('SubscriptionConfirmation', 'UnsubscribeConfirmation'):
        fields = ('Message', 'MessageId', 'SubscribeURL', 'Timestamp', 'Token', 'TopicArn', 'Type')
    else:
        return None

    chunks = []
    for field in fields:
        value = notification.get(field)
        if value is None or value == '':
            if field == 'Subject':
                continue
            if value is None:
                continue
        chunks.append(field)
        chunks.append('\n')
        chunks.append(str(value))
        chunks.append('\n')
    return ''.join(chunks).encode('utf-8')


def _load_signing_certificate(cert_url):
    if cert_url in _CERT_CACHE:
        return _CERT_CACHE[cert_url]

    try:
        resp = requests.get(cert_url, timeout=5, allow_redirects=False)
    except requests.RequestException as exc:
        logger.warning('Failed to fetch SNS signing certificate %s: %s', cert_url, exc)
        return None

    if resp.status_code != 200:
        logger.warning('SNS signing certificate HTTP %s from %s', resp.status_code, cert_url)
        return None

    try:
        cert = x509.load_pem_x509_certificate(resp.content, default_backend())
    except ValueError as exc:
        logger.warning('Invalid X.509 certificate from %s: %s', cert_url, exc)
        return None

    if len(_CERT_CACHE) >= _CERT_CACHE_MAX:
        _CERT_CACHE.popitem(last=False)
    _CERT_CACHE[cert_url] = cert
    return cert


def verify_sns_signature(notification):
    cert_url = notification.get('SigningCertURL')
    if not is_trusted_sns_cert_url(cert_url):
        logger.warning('Rejected untrusted SNS SigningCertURL: %s', cert_url)
        return False

    sig_version = str(notification.get('SignatureVersion', ''))
    if sig_version == '1':
        hash_algo = hashes.SHA1()
    elif sig_version == '2':
        hash_algo = hashes.SHA256()
    else:
        logger.warning('Unsupported SNS SignatureVersion: %s', sig_version)
        return False

    raw_sig = notification.get('Signature')
    if not raw_sig:
        return False
    try:
        signature = base64.b64decode(raw_sig)
    except (ValueError, TypeError):
        return False

    canonical = build_sns_canonical_bytes(notification)
    if not canonical:
        return False

    cert = _load_signing_certificate(cert_url)
    if cert is None:
        return False

    try:
        cert.public_key().verify(signature, canonical, padding.PKCS1v15(), hash_algo)
    except InvalidSignature:
        logger.warning('Invalid SNS signature for MessageId=%s', notification.get('MessageId'))
        return False
    return True


@method_decorator(csrf_exempt, name='dispatch')
class SesSnsWebhookView(View):
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        raw_body = request.body
        try:
            notification = json.loads(raw_body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return HttpResponseBadRequest('Invalid JSON.')

        if not isinstance(notification, dict):
            return HttpResponseBadRequest('Expected JSON object.')

        if not verify_sns_signature(notification):
            return HttpResponseBadRequest('SNS signature verification failed.')

        allowed_arns = getattr(settings, 'AWS_SES_SNS_TOPIC_ARNS', None) or []
        topic_arn = notification.get('TopicArn', '')
        if allowed_arns and topic_arn not in allowed_arns:
            logger.warning('Rejected SNS notification from unapproved TopicArn: %s', topic_arn)
            return HttpResponseForbidden('Unapproved TopicArn.')

        msg_type = notification.get('Type')
        if msg_type == 'SubscriptionConfirmation':
            sub_url = notification.get('SubscribeURL', '')
            if not is_trusted_sns_url(sub_url):
                return HttpResponseBadRequest('Untrusted SubscribeURL.')
            try:
                resp = requests.get(sub_url, timeout=10, allow_redirects=False)
            except requests.RequestException as exc:
                logger.error('Failed to confirm SNS subscription: %s', exc)
                return HttpResponseBadRequest('Subscription confirmation failed.')
            if not (200 <= resp.status_code < 300):
                logger.warning(
                    'SNS subscription confirmation HTTP %s for TopicArn=%s',
                    resp.status_code,
                    topic_arn,
                )
                return HttpResponseBadRequest('Failed to confirm SNS subscription')
            return HttpResponse('OK')

        if msg_type == 'Notification':
            self._process_notification(notification, raw_body)

        return HttpResponse('OK')

    def _process_notification(self, notification, raw_body):
        raw_message = notification.get('Message', '')
        try:
            message = json.loads(raw_message)
        except (ValueError, TypeError):
            logger.info('Ignoring non-JSON SNS Message (MessageId=%s)', notification.get('MessageId'))
            return

        if not isinstance(message, dict):
            return

        sns_message_id = notification.get('MessageId', '')
        mail_obj = message.get('mail') or {}
        ses_message_id = mail_obj.get('messageId', '')
        kind = (message.get('eventType') or message.get('notificationType') or '').strip().lower()

        if kind == 'complaint':
            complaint_obj = message.get('complaint') or {}
            subtype = complaint_obj.get('complaintFeedbackType') or ''
            feedback_id = complaint_obj.get('feedbackId') or ''
            for rec in complaint_obj.get('complainedRecipients') or []:
                addr = rec.get('emailAddress') if isinstance(rec, dict) else ''
                if addr:
                    unsubscribe_email(
                        addr,
                        reason=SesFeedbackEvent.EVENT_COMPLAINT,
                        subtype=subtype,
                        source=SesFeedbackEvent.SOURCE_SNS,
                        sns_message_id=sns_message_id,
                        ses_message_id=ses_message_id,
                        feedback_id=feedback_id,
                    )
            ses_signals.complaint_received.send(
                sender=self.__class__,
                mail_obj=mail_obj,
                complaint_obj=complaint_obj,
                raw_message=raw_body,
            )

        elif kind == 'bounce':
            bounce_obj = message.get('bounce') or {}
            bounce_type = (bounce_obj.get('bounceType') or '').strip()
            subtype = bounce_obj.get('bounceSubType') or ''
            feedback_id = bounce_obj.get('feedbackId') or ''

            if bounce_type.lower() == 'permanent':
                for rec in bounce_obj.get('bouncedRecipients') or []:
                    addr = rec.get('emailAddress') if isinstance(rec, dict) else ''
                    if addr:
                        unsubscribe_email(
                            addr,
                            reason=SesFeedbackEvent.EVENT_BOUNCE_PERMANENT,
                            subtype=subtype,
                            source=SesFeedbackEvent.SOURCE_SNS,
                            sns_message_id=sns_message_id,
                            ses_message_id=ses_message_id,
                            feedback_id=feedback_id,
                        )
            else:
                for rec in bounce_obj.get('bouncedRecipients') or []:
                    addr = normalize_email_address(rec.get('emailAddress') if isinstance(rec, dict) else '')
                    if addr and not (
                        sns_message_id and SesFeedbackEvent.objects.filter(
                            sns_message_id=sns_message_id,
                            email=addr,
                        ).exists()
                    ):
                        matched_user = User.objects.filter(email__iexact=addr).first()
                        SesFeedbackEvent.objects.create(
                            email=addr,
                            user=matched_user,
                            event_type=SesFeedbackEvent.EVENT_BOUNCE_TRANSIENT,
                            subtype=(subtype or bounce_type)[:64],
                            source=SesFeedbackEvent.SOURCE_SNS,
                            sns_message_id=(sns_message_id or '')[:128],
                            ses_message_id=(ses_message_id or '')[:128],
                            feedback_id=(feedback_id or '')[:128],
                            action_taken=False,
                            details={'bounceType': bounce_type, 'bounceSubType': subtype},
                        )

            ses_signals.bounce_received.send(
                sender=self.__class__,
                mail_obj=mail_obj,
                bounce_obj=bounce_obj,
                raw_message=raw_body,
            )
