import time

from allauth.account.models import EmailAddress
from django.utils.http import urlquote
from social_core.exceptions import InvalidEmail
from social_core.pipeline.partial import partial_step

from custom_user.social_email import (
    consume_code_for_partial_kwargs,
    get_social_email_prompt_url,
    prune_expired_social_tokens,
)


@partial_step(save_to_session=False)
def require_verified_email(strategy, details, backend, user=None, is_new=False, *args, **kwargs):
    """
    Pause social auth when no user is resolved and the OAuth provider omitted email.
    Resumes only after the user confirms ownership of an email address via link.
    """
    if 'partial_created_at' in kwargs:
        request_data = strategy.request_data()
        verification_code = request_data.get('verification_code')
        partial_token = request_data.get('partial_token')
        if not verification_code:
            if partial_token:
                strategy.clean_partial_pipeline(partial_token)
            raise InvalidEmail(backend)

        pending_email = (kwargs.get('pending_email') or '').strip().lower()
        if user and (not pending_email or (getattr(user, 'email', '') or '').strip().lower() != pending_email):
            if partial_token:
                strategy.clean_partial_pipeline(partial_token)
            raise InvalidEmail(backend)

        verified_email = consume_code_for_partial_kwargs(kwargs, verification_code)
        if not verified_email:
            if partial_token:
                strategy.clean_partial_pipeline(partial_token)
            raise InvalidEmail(backend)

        new_details = dict(details)
        new_details['email'] = verified_email
        return {'details': new_details}

    if user or (details.get('email') or '').strip():
        return None

    request_data = strategy.request_data()
    prune_expired_social_tokens()
    next_url = strategy.session_get('next', '') or request_data.get('next', '') or ''
    current_partial = kwargs.get('current_partial')
    current_partial.extend_kwargs({
        'next_url': next_url,
        'partial_created_at': int(time.time()),
    })
    prompt_url = '{0}?partial_token={1}'.format(
        get_social_email_prompt_url(),
        urlquote(current_partial.token),
    )
    return strategy.redirect(prompt_url)


def create_allauth_email(backend, user, response, *args, **kwargs):
    """
    Pipeline step to create a verified EmailAddress for django-allauth
    if the user signed up via python-social-auth.
    """
    if not user or not user.email:
        return

    email_address = EmailAddress.objects.filter(
        user=user, email__iexact=user.email
    ).first()
    if email_address is None:
        EmailAddress.objects.create(
            user=user,
            email=user.email,
            verified=True,
            primary=True,
        )
    elif not email_address.verified:
        email_address.verified = True
        email_address.save(update_fields=['verified'])
