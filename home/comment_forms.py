# -*- coding: utf-8 -*-
from contextlib import contextmanager
import threading

from captcha.fields import CaptchaField
from django.utils.translation import ugettext_lazy as _
from django_comments_xtd.forms import XtdCommentForm

_comment_ctx = threading.local()


def comment_requires_captcha(user):
    """Require captcha whenever the comment form requires an email input."""
    return not (
        user is not None
        and getattr(user, 'is_authenticated', False)
        and bool((getattr(user, 'email', '') or '').strip())
    )


def get_current_comment_user():
    return getattr(_comment_ctx, 'user', None)


@contextmanager
def comment_request_user(user):
    previous = getattr(_comment_ctx, 'user', None)
    _comment_ctx.user = user
    try:
        yield
    finally:
        _comment_ctx.user = previous


class CaptchaXtdCommentForm(XtdCommentForm):
    captcha = CaptchaField(
        label=_('Проверочный код'),
        help_text=_('Введите символы с картинки'),
        error_messages={
            'invalid': _('Неверный код с картинки, попробуйте ещё раз.'),
            'required': _('Пожалуйста, введите символы с картинки.'),
        },
    )

    def __init__(self, *args, **kwargs):
        super(CaptchaXtdCommentForm, self).__init__(*args, **kwargs)
        user = get_current_comment_user()
        if not comment_requires_captcha(user):
            self.fields.pop('captcha', None)
        elif 'captcha' in self.fields:
            widgets = getattr(self.fields['captcha'].widget, 'widgets', None)
            if widgets and len(widgets) > 1:
                existing_cls = widgets[1].attrs.get('class', '')
                widgets[1].attrs['class'] = (existing_cls + ' form-control d-inline-block w-auto ml-2').strip()
                widgets[1].attrs['placeholder'] = _('код с картинки')
