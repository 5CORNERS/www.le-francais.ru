# -*- coding: UTF-8 -*-
import json
from datetime import datetime

from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import login
from django.core.mail import EmailMessage
from django.http import JsonResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import HttpResponse, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from custom_user.consts import MESSAGE_FOR_NOT_PAYED
from custom_user.forms import ForceLoginForm
from custom_user.models import User, LogMessage
from django.utils.translation import ugettext_lazy as _

class SawMessageView(View):
    def dispatch(self, request, *args, **kwargs):
        return super(SawMessageView, self).dispatch(request, *args, **kwargs)

    def post(self, request):
        user = request.user  # type: User
        if request.POST['action'] == 'make_true':
            if user.saw_message:
                return HttpResponse(status=403)
            msg_body = MESSAGE_FOR_NOT_PAYED
            message = EmailMessage(
                to=[request.user.email],
                subject='Активация уроков на сайте le-francais.ru',
                body=msg_body,
                from_email='Le-francais.ru <support@le-francais.ru>',
                reply_to=['support@le-francais.ru']
            )
            if not user.is_staff:
                message.send(fail_silently=True)
            else:
                message.send(fail_silently=False)
            user.saw_message = True
            user.show_tickets = True
            user.saw_message_datetime = datetime.now()
            user.save()
            if user.days_since_joined() > 7 and not user.has_payed():
                user.add_cups(1)
            return HttpResponse(b'OK', status=200)
        elif request.POST['action'] == 'get_state':
            return HttpResponse(json.dumps(user.saw_message),
                                content_type='application/json',
                                status=200)
        else:
            return HttpResponse(status=400)


from home.models import UserLesson


class AdminCommands(View):

    @method_decorator(staff_member_required)
    def dispatch(self, request, *args, **kwargs):
        return super(AdminCommands, self).dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, template_name='custom_user/admin_commands.html')

    def post(self, request):
        action = request.POST['action']
        user = request.user
        if action == 'zero':
            for userlesson in UserLesson.objects.filter(user=user):
                userlesson.delete()
            user.add_cups(-user.cup_amount)
            user.add_credit_cups(-user.cup_credit)
            user.saw_message = False
            user.saw_message_datetime = None
            user.save()
        elif action == 'add_cup':
            user.add_cups(1)
        elif action == 'switch_low_price':
            user.switch_low_price()
        elif action == 'add_minus_cup':
            user.add_cups(-1)
        elif action == 'switch_must_pay':
            if user.must_pay:
                user.must_pay = False
            else:
                user.must_pay = True
            user.save()
        return render(request, template_name='custom_user/admin_commands.html')


class ForceLogin(View):
    @method_decorator(staff_member_required)
    def dispatch(self, request, *args, **kwargs):
        return super(ForceLogin, self).dispatch(request, *args, **kwargs)

    def get(self, request):
        form = ForceLoginForm()
        return render(request, 'custom_user/admin/force_login.html', {'form': form})

    def post(self, request):
        form = ForceLoginForm(request.POST)
        if form.is_valid():
            try:
                user = User.objects.get(email=form.cleaned_data['email'])
                login(request, user, backend='allauth.account.auth_backends.AuthenticationBackend')
                return HttpResponseRedirect('/', request)
            except User.DoesNotExist:
                form.add_error('email', _('User with such email does not exist.'))
                return render(request, 'custom_user/admin/force_login.html', {'form': form})
        else:
            return render(request, 'custom_user/admin/force_login.html', {'form': form})


from allauth.account.views import LogoutView
from django.contrib.auth import logout as auth_logout


class CustomLogoutView(LogoutView):
    def get(self, *args, **kwargs):
        if self.request.GET.get('silent') == '1':
            auth_logout(self.request)
            return render(self.request, 'account/silent_logout.html')
        return super(CustomLogoutView, self).get(*args, **kwargs)

    def post(self, *args, **kwargs):
        if self.request.GET.get('silent') == '1':
            auth_logout(self.request)
            return render(self.request, 'account/silent_logout.html')
        return super(CustomLogoutView, self).post(*args, **kwargs)


logout_view = CustomLogoutView.as_view()


def update_timezone(request):
    if request.user.is_authenticated:
	    request.user.timezone = request.body.decode()
	    request.user.save()
	    return JsonResponse({'success': True})
    else:
        return JsonResponse({'success': False})


@csrf_exempt
def add_log_message(request):
    if request.method != 'POST':
        return HttpResponseBadRequest('POST required')
    if not request.body:
        return HttpResponseBadRequest('Empty request body')
    try:
        data = json.loads(request.body)
    except (ValueError, TypeError):
        return HttpResponseBadRequest('Invalid JSON')
    if not isinstance(data, dict) or 'message' not in data or 'type' not in data:
        return HttpResponseBadRequest('Missing required fields')
    message = data['message']
    type = data['type']
    value = data.get('value')
    if type not in [choice[0] for choice in LogMessage.TYPES_CHOICES]:
        return HttpResponseBadRequest('Invalid type')
    user = None
    if request.user.is_authenticated:
        user = request.user
    LogMessage.objects.create(
        user=user,
        type=type,
        message=message,
        value=value,
        session_key=request.session.session_key
    )
    return JsonResponse({'success': True})


def login_config(request):
    """
    Renders the social login buttons dynamically via AJAX on demand.
    Sets force_render=True to override Russian GeoIP checks.
    """
    next_url = request.GET.get('next')
    return render(request, 'account/oauth-buttons.html', {
        'next': next_url,
        'force_render': True
    })


from custom_user.exercise_texts import (
    get_all_lessons_summary,
    get_lesson_exercises_data,
    save_exercise_text
)


class ExerciseTextEditorView(View):
    @method_decorator(staff_member_required)
    def dispatch(self, request, *args, **kwargs):
        return super(ExerciseTextEditorView, self).dispatch(request, *args, **kwargs)

    def get(self, request):
        lesson = request.GET.get('lesson')
        lessons = get_all_lessons_summary()
        if not lesson and lessons:
            lesson = str(lessons[0]['lesson'])
        elif not lesson:
            lesson = '1'

        exercises = get_lesson_exercises_data(lesson)

        if request.is_ajax() or request.GET.get('format') == 'json':
            return JsonResponse({'lesson': int(lesson), 'exercises': exercises})

        field = request.GET.get('field', '')
        total_sugg_count = sum(l.get('sugg_count', 0) for l in lessons)
        lessons_with_sugg = [l['lesson'] for l in lessons if l.get('sugg_count', 0) > 0]

        return render(request, 'custom_user/exercise_text_editor.html', {
            'lessons': lessons,
            'current_lesson': int(lesson),
            'current_field': field,
            'exercises': exercises,
            'exercises_json': json.dumps(exercises, ensure_ascii=False),
            'total_sugg_count': total_sugg_count,
            'lessons_with_sugg_json': json.dumps(lessons_with_sugg),
        })


class ExerciseTextSaveView(View):
    @method_decorator(staff_member_required)
    def dispatch(self, request, *args, **kwargs):
        return super(ExerciseTextSaveView, self).dispatch(request, *args, **kwargs)

    def post(self, request):
        if request.content_type == 'application/json':
            try:
                payload = json.loads(request.body.decode('utf-8'))
            except Exception:
                payload = {}
        else:
            payload = request.POST

        items = payload.get('items')
        if items and isinstance(items, list):
            try:
                from custom_user.exercise_texts import save_exercise_texts_batch
                res = save_exercise_texts_batch(items)
                return JsonResponse(res)
            except Exception as e:
                return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

        app_id = payload.get('app_id')
        field = payload.get('field')
        value = payload.get('value', '')

        if not app_id or not field:
            return JsonResponse({'status': 'error', 'message': 'Missing app_id or field'}, status=400)

        try:
            res = save_exercise_text(app_id, field, value)
            return JsonResponse(res)
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


from datetime import timedelta as _timedelta
from allauth.account.models import EmailAddress as _AllauthEmailAddress
from allauth.account.views import (
    LoginView as _AllauthLoginView,
    PasswordResetFromKeyView as _AllauthPasswordResetFromKeyView,
    PasswordResetView as _AllauthPasswordResetView,
    RedirectAuthenticatedUserMixin as _RedirectAuthenticatedUserMixin,
    SignupView as _AllauthSignupView,
    sensitive_post_parameters_m as _sensitive_post_parameters_m,
)
from django.conf import settings as _settings
from django.contrib import messages as _django_messages
from django.contrib.auth import get_user as _get_user
from django.http import HttpResponseForbidden as _HttpResponseForbidden
from django.middleware.csrf import (
    REASON_BAD_TOKEN as _CSRF_REASON_BAD_TOKEN,
    REASON_NO_CSRF_COOKIE as _CSRF_REASON_NO_CSRF_COOKIE,
    REASON_NO_REFERER as _CSRF_REASON_NO_REFERER,
)
from django.template.loader import render_to_string as _render_to_string
from django.urls import reverse as _reverse
from django.utils import timezone as _timezone
from django.utils.cache import add_never_cache_headers as _add_never_cache_headers
from django.utils.html import escape as _html_escape
from django.utils.http import urlquote as _urlquote
from django.views.decorators.cache import never_cache as _never_cache
from django.views.decorators.http import require_http_methods as _require_http_methods
from social_django.models import Code as _SocialCode, Partial as _SocialPartial

from custom_user.pipeline import create_allauth_email as _create_allauth_email
from le_francais.adapter import AccountAdapter as _AccountAdapter

from custom_user.social_email import (
    SOCIAL_EMAIL_TOKEN_TTL_SECONDS,
    SocialEmailForm,
    get_provider_label,
    is_code_valid_for_partial,
    is_partial_valid,
    issue_confirmation_code_and_send_email,
)


class SocialAuthAwareLoginView(_AllauthLoginView):
    """
    Allow authenticated users redirected here by SocialAuthExceptionMiddleware
    (e.g. AuthAlreadyAssociated) to see the Russian social-auth error banner
    instead of being silently redirected away to /.
    """
    @method_decorator(_never_cache)
    @_sensitive_post_parameters_m
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.method == 'GET':
            storage = _django_messages.get_messages(request)
            has_social_error = any(
                'social-auth' in (getattr(m, 'extra_tags', '') or '')
                for m in storage
            )
            if hasattr(storage, 'used'):
                storage.used = False
            if has_social_error:
                return super(_RedirectAuthenticatedUserMixin, self).dispatch(
                    request, *args, **kwargs
                )
        return super(SocialAuthAwareLoginView, self).dispatch(request, *args, **kwargs)


class NeverCacheSignupView(_AllauthSignupView):
    @method_decorator(_never_cache)
    @_sensitive_post_parameters_m
    def dispatch(self, request, *args, **kwargs):
        return super(NeverCacheSignupView, self).dispatch(request, *args, **kwargs)


class NeverCachePasswordResetView(_AllauthPasswordResetView):
    @method_decorator(_never_cache)
    def dispatch(self, request, *args, **kwargs):
        return super(NeverCachePasswordResetView, self).dispatch(request, *args, **kwargs)


class NeverCachePasswordResetFromKeyView(_AllauthPasswordResetFromKeyView):
    @method_decorator(_never_cache)
    @_sensitive_post_parameters_m
    def dispatch(self, request, *args, **kwargs):
        return super(NeverCachePasswordResetFromKeyView, self).dispatch(
            request, *args, **kwargs
        )

    def form_valid(self, form):
        user = getattr(self, 'reset_user', None)
        if user is not None and getattr(user, 'email', None):
            has_verified = _AllauthEmailAddress.objects.filter(
                user=user, verified=True
            ).exists()
            if not has_verified:
                has_other_email = _AllauthEmailAddress.objects.filter(
                    user=user
                ).exclude(email__iexact=user.email).exists()
                if not has_other_email:
                    _create_allauth_email(None, user, {})
        return super(NeverCachePasswordResetFromKeyView, self).form_valid(form)


def _get_safe_next_url(request, default_url='/'):
    candidate = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if not candidate:
        return default_url
    if any(
        candidate.startswith(prefix)
        for prefix in ('/accounts/login', '/accounts/signup', '/accounts/password/reset')
    ):
        return default_url
    if _AccountAdapter(request).is_safe_url(candidate):
        return candidate
    return default_url


def csrf_failure_view(request, reason=''):
    user = getattr(request, 'user', None)
    if user is None and hasattr(request, 'session'):
        user = _get_user(request)
    is_authenticated = bool(user is not None and user.is_authenticated)
    is_ajax = request.is_ajax()
    path = request.path or ''

    # Branch 1: Already-authenticated user hit a stale CSRF token on an
    # anonymous auth endpoint (e.g. double-tap during slow redirect or
    # submitting an already-open login tab after logging in elsewhere).
    if not is_ajax and request.method == 'POST' and is_authenticated:
        if (
            path in ('/accounts/login/', '/accounts/signup/')
            or path.startswith('/accounts/password/reset/key/')
        ):
            default_target = getattr(_settings, 'LOGIN_REDIRECT_URL', '/')
            resp = HttpResponseRedirect(_get_safe_next_url(request, default_target))
            _add_never_cache_headers(resp)
            return resp

    # Branch 2: Unauthenticated user submitted a stale token to /accounts/login/
    # (cookies & Referer are valid). Refresh once with a clear Russian message.
    referer = request.META.get('HTTP_REFERER', '') or ''
    if (
        not is_ajax
        and request.method == 'POST'
        and path == '/accounts/login/'
        and reason == _CSRF_REASON_BAD_TOKEN
        and 'csrf_retry=1' not in referer
        and request.GET.get('csrf_retry') != '1'
    ):
        try:
            _django_messages.error(
                request,
                'Форма входа устарела и была обновлена. Пожалуйста, введите пароль ещё раз.',
            )
        except Exception:
            pass
        safe_next = _get_safe_next_url(request, '')
        login_url = _reverse('account_login')
        if safe_next:
            login_url = '{0}?next={1}&csrf_retry=1'.format(
                login_url, _urlquote(safe_next)
            )
        else:
            login_url = '{0}?csrf_retry=1'.format(login_url)
        resp = HttpResponseRedirect(login_url)
        _add_never_cache_headers(resp)
        return resp

    # Branch 3: Branded HTTP 403 CSRF error page matching 404.html style.
    if path.startswith('/accounts/login'):
        safe_next = _get_safe_next_url(request, '')
        retry_url = _reverse('account_login')
        if safe_next:
            retry_url = '{0}?next={1}'.format(retry_url, _urlquote(safe_next))
    elif path.startswith('/accounts/signup'):
        safe_next = _get_safe_next_url(request, '')
        retry_url = _reverse('account_signup')
        if safe_next:
            retry_url = '{0}?next={1}'.format(retry_url, _urlquote(safe_next))
    elif path.startswith('/accounts/password/reset'):
        retry_url = _reverse('account_reset_password')
    elif referer and 'csrf_retry=1' not in referer and _AccountAdapter(request).is_safe_url(referer):
        retry_url = referer
    elif path:
        retry_url = request.get_full_path() or path
    else:
        retry_url = '/'

    try:
        html = _render_to_string(
            '403_csrf.html',
            {
                'no_cookie': reason == _CSRF_REASON_NO_CSRF_COOKIE,
                'no_referer': reason == _CSRF_REASON_NO_REFERER,
                'retry_url': retry_url,
                'is_authenticated': is_authenticated,
            },
            request=request,
        )
    except Exception:
        safe_href = _html_escape(retry_url)
        html = (
            '<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Ошибка 403 — Сессия страницы устарела</title></head>'
            '<body style="font-family:sans-serif;max-width:560px;margin:48px auto;padding:0 16px;">'
            '<h1>Ошибка 403.</h1>'
            '<h4>Упс! Сессия этой страницы устарела :(</h4>'
            '<p>Защитный токен формы больше не совпадает с текущей сессией. '
            'Нажмите кнопку ниже, чтобы загрузить свежую страницу.</p>'
            '<p><a href="{0}">Обновить страницу</a> | <a href="/">На главную</a></p>'
            '<p>Если ошибка повторяется, <a href="/forum/forum/30/">сообщите нам</a> на форуме.</p>'
            '</body></html>'
        ).format(safe_href)
    resp = _HttpResponseForbidden(html, content_type='text/html; charset=utf-8')
    _add_never_cache_headers(resp)
    return resp


@_never_cache
@_require_http_methods(['GET', 'POST'])
def social_email_prompt(request):
    partial_token = (
        request.POST.get('partial_token') or request.GET.get('partial_token') or ''
    ).strip()
    partial = _SocialPartial.load(partial_token) if partial_token else None
    if not is_partial_valid(partial):
        _django_messages.error(
            request,
            'Сессия авторизации истекла или недействительна. Пожалуйста, войдите через соцсеть ещё раз.',
            extra_tags='social-auth',
        )
        return HttpResponseRedirect(_reverse('account_login'))

    provider_label = get_provider_label(partial.backend)
    pending_email = (partial.kwargs or {}).get('pending_email', '')
    error_message = None

    if request.method == 'POST':
        action = request.POST.get('action', '')
        if action == 'resend' and pending_email:
            ok, err = issue_confirmation_code_and_send_email(request, partial, pending_email)
            if ok:
                return HttpResponseRedirect(
                    '{0}?partial_token={1}&sent=1'.format(
                        _reverse('custom_user:social_email_prompt'),
                        _urlquote(partial.token),
                    )
                )
            error_message = (
                'Превышено количество отправок. Пожалуйста, начните вход через соцсеть заново.'
                if err == 'max_sends'
                else 'Письмо уже отправлено. Подождите минуту перед повторной отправкой.'
            )
            return render(request, 'account/social_email_prompt.html', {
                'partial_token': partial.token,
                'provider_label': provider_label,
                'pending_email': pending_email,
                'sent': True,
                'error_message': error_message,
                'form': SocialEmailForm(initial={'email': pending_email}),
            })

        form = SocialEmailForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            ok, err = issue_confirmation_code_and_send_email(request, partial, email)
            if ok:
                return HttpResponseRedirect(
                    '{0}?partial_token={1}&sent=1'.format(
                        _reverse('custom_user:social_email_prompt'),
                        _urlquote(partial.token),
                    )
                )
            error_message = (
                'Превышено количество отправок. Пожалуйста, начните вход через соцсеть заново.'
                if err == 'max_sends'
                else 'Письмо уже отправлено. Подождите минуту перед повторной отправкой.'
            )
            return render(request, 'account/social_email_prompt.html', {
                'partial_token': partial.token,
                'provider_label': provider_label,
                'pending_email': pending_email or email,
                'sent': False,
                'error_message': error_message,
                'form': form,
            })
        return render(request, 'account/social_email_prompt.html', {
            'partial_token': partial.token,
            'provider_label': provider_label,
            'pending_email': pending_email,
            'sent': False,
            'error_message': error_message,
            'form': form,
        })

    show_sent = (request.GET.get('sent') == '1') and bool(pending_email) and (request.GET.get('change') != '1')
    form = SocialEmailForm(initial={'email': pending_email} if pending_email else None)
    return render(request, 'account/social_email_prompt.html', {
        'partial_token': partial.token,
        'provider_label': provider_label,
        'pending_email': pending_email,
        'sent': show_sent,
        'error_message': None,
        'form': form,
    })


@_never_cache
@_require_http_methods(['GET', 'HEAD', 'POST'])
def social_email_confirm(request):
    if request.method == 'HEAD':
        return HttpResponse('', status=200)

    partial_token = (
        request.POST.get('partial_token') or request.GET.get('partial_token') or ''
    ).strip()
    code = (
        request.POST.get('code') or request.GET.get('code') or ''
    ).strip()

    partial = _SocialPartial.load(partial_token) if partial_token else None
    valid, _code_obj, pending_email = is_code_valid_for_partial(partial, code)

    if valid:
        if request.user.is_authenticated and (request.user.email or '').strip().lower() != pending_email:
            return render(request, 'account/social_email_confirm.html', {
                'already_verified': False,
                'wrong_user_logged_in': True,
                'current_user_email': request.user.email,
                'email': pending_email,
                'provider_label': get_provider_label(partial.backend),
            })

        if request.method == 'POST':
            complete_url = '{0}?partial_token={1}&verification_code={2}'.format(
                _reverse('social:complete', args=[partial.backend]),
                _urlquote(partial.token),
                _urlquote(code),
            )
            next_url = (partial.kwargs or {}).get('next_url') or ''
            if next_url:
                complete_url += '&next=' + _urlquote(next_url)
            return HttpResponseRedirect(complete_url)

        return render(request, 'account/social_email_confirm.html', {
            'already_verified': False,
            'partial_token': partial.token,
            'code': code,
            'email': pending_email,
            'provider_label': get_provider_label(partial.backend),
        })

    existing_code = _SocialCode.get_code(code) if code else None
    if (
        existing_code is not None
        and existing_code.verified
        and (_timezone.now() - existing_code.timestamp) <= _timedelta(seconds=SOCIAL_EMAIL_TOKEN_TTL_SECONDS)
    ):
        if request.user.is_authenticated and (request.user.email or '').strip().lower() == existing_code.email.strip().lower():
            return HttpResponseRedirect('/')
        return render(request, 'account/social_email_confirm.html', {
            'already_verified': True,
            'email': existing_code.email,
        })

    _django_messages.error(
        request,
        'Ссылка для подтверждения e-mail недействительна или устарела. Пожалуйста, войдите через соцсеть ещё раз.',
        extra_tags='social-auth',
    )
    return HttpResponseRedirect(_reverse('account_login'))
