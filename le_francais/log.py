# -*- coding: utf-8 -*-
import sys
from django.utils.log import AdminEmailHandler


class SafeAdminEmailHandler(AdminEmailHandler):
    """AdminEmailHandler that never lets email backend errors crash request handling."""

    def send_mail(self, subject, message, *args, **kwargs):
        try:
            super(SafeAdminEmailHandler, self).send_mail(
                subject, message, *args, **kwargs
            )
        except Exception as exc:
            sys.stderr.write(
                'SafeAdminEmailHandler failed to send admin email: %r\n' % (exc,)
            )
