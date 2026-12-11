# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import time
from datetime import timedelta

from django import forms
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.http import urlquote
from social_core.utils import constant_time_compare
from social_django.models import Code, Partial

SOCIAL_EMAIL_TOKEN_TTL_SECONDS = 86400
SOCIAL_EMAIL_PRUNE_AGE_SECONDS = 172800
SOCIAL_EMAIL_RESEND_COOLDOWN_SECONDS = 60
SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL = 5

PROVIDER_LABELS = {
    'vk-oauth2': 'ВКонтакте',
    'facebook': 'Facebook',
    'mailru-oauth2': 'Mail.ru',
    'yandex-oauth2': 'Яндекс',
    'odnoklassniki-oauth2': 'Одноклассники',
    'google-oauth2': 'Google',
}


class SocialEmailForm(forms.Form):
    email = forms.EmailField(
        max_length=254,
        error_messages={
            'required': 'Пожалуйста, укажите адрес электронной почты.',
            'invalid': 'Пожалуйста, введите корректный адрес электронной почты.',
        },
    )

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()


def get_provider_label(backend_name):
    return PROVIDER_LABELS.get(backend_name, 'социальную сеть')


def get_social_email_prompt_url():
    try:
        return reverse('custom_user:social_email_prompt')
    except NoReverseMatch:
        return '/accounts/social/email/'


def get_social_email_confirm_url():
    try:
        return reverse('custom_user:social_email_confirm')
    except NoReverseMatch:
        return '/accounts/social/confirm-email/'


def prune_expired_social_tokens():
    cutoff = timezone.now() - timedelta(seconds=SOCIAL_EMAIL_PRUNE_AGE_SECONDS)
    Partial.objects.filter(timestamp__lt=cutoff).delete()
    Code.objects.filter(timestamp__lt=cutoff).delete()


def is_partial_valid(partial):
    if partial is None:
        return False
    now = timezone.now()
    if partial.timestamp is not None:
        if now - partial.timestamp > timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS):
            return False
    created_at = (partial.kwargs or {}).get('partial_created_at')
    if created_at is not None:
        try:
            if int(time.time()) - int(created_at) > SOCIAL_EMAIL_TOKEN_TTL_SECONDS:
                return False
        except (TypeError, ValueError):
            return False
    return True


def is_code_valid_for_partial(partial, code_str):
    if not code_str or not is_partial_valid(partial):
        return False, None, None
    kwargs = partial.kwargs or {}
    pending_email = kwargs.get('pending_email')
    pending_code = kwargs.get('pending_code')
    if not pending_email or not pending_code:
        return False, None, None
    if not constant_time_compare(code_str, pending_code):
        return False, None, None
    code_obj = Code.get_code(code_str)
    if code_obj is None or code_obj.verified:
        return False, None, None
    if code_obj.email.strip().lower() != pending_email.strip().lower():
        return False, None, None
    if timezone.now() - code_obj.timestamp > timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS):
        return False, None, None
    return True, code_obj, pending_email.strip().lower()


def consume_code_for_partial_kwargs(kwargs_dict, verification_code):
    if not verification_code or not isinstance(kwargs_dict, dict):
        return None
    pending_email = kwargs_dict.get('pending_email')
    pending_code = kwargs_dict.get('pending_code')
    created_at = kwargs_dict.get('partial_created_at')
    if not pending_email or not pending_code or created_at is None:
        return None
    try:
        if int(time.time()) - int(created_at) > SOCIAL_EMAIL_TOKEN_TTL_SECONDS:
            return None
    except (TypeError, ValueError):
        return None
    if not constant_time_compare(verification_code, pending_code):
        return None
    code_obj = Code.get_code(verification_code)
    if code_obj is None or code_obj.verified:
        return None
    if code_obj.email.strip().lower() != pending_email.strip().lower():
        return None
    if timezone.now() - code_obj.timestamp > timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS):
        return None
    updated = Code.objects.filter(pk=code_obj.pk, verified=False).update(verified=True)
    if updated != 1:
        return None
    return pending_email.strip().lower()


def issue_confirmation_code_and_send_email(request, partial, email):
    normalized_email = email.strip().lower()
    now_ts = int(time.time())
    data = dict(partial.data or {})
    kwargs = dict(data.get('kwargs') or {})

    send_count = int(kwargs.get('email_send_count') or 0)
    last_sent = kwargs.get('last_email_sent_at')
    if send_count >= SOCIAL_EMAIL_MAX_SENDS_PER_PARTIAL:
        return False, 'max_sends'
    if last_sent is not None and (now_ts - int(last_sent)) < SOCIAL_EMAIL_RESEND_COOLDOWN_SECONDS:
        return False, 'cooldown'

    code_obj = Code.make_code(normalized_email)
    kwargs['pending_email'] = normalized_email
    kwargs['pending_code'] = code_obj.code
    kwargs['last_email_sent_at'] = now_ts
    kwargs['email_send_count'] = send_count + 1
    data['kwargs'] = kwargs
    partial.data = data
    partial.save(update_fields=['data'])

    confirm_path = '{0}?partial_token={1}&code={2}'.format(
        get_social_email_confirm_url(),
        urlquote(partial.token),
        urlquote(code_obj.code),
    )
    confirm_url = request.build_absolute_uri(confirm_path)
    context = {
        'provider_label': get_provider_label(partial.backend),
        'confirm_url': confirm_url,
        'email': normalized_email,
    }
    subject = render_to_string(
        'account/email/social_email_confirmation_subject.txt', context
    ).strip()
    text_body = render_to_string(
        'account/email/social_email_confirmation_message.txt', context
    )
    html_body = render_to_string(
        'account/email/social_email_confirmation_message.html', context
    )

    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[normalized_email],
    )
    msg.attach_alternative(html_body, 'text/html')
    msg.send(fail_silently=False)
    return True, None
