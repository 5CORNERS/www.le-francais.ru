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
    data = json.loads(request.body)
    message = data['message']
    type = data['type']
    if 'value' in data.keys():
        value = data['value']
    else:
        value = None
    if not type in [choice[0] for choice in LogMessage.TYPES_CHOICES]:
        return HttpResponseBadRequest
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
    get_filtered_exercises_page,
    save_exercise_text
)


class ExerciseTextEditorView(View):
    @method_decorator(staff_member_required)
    def dispatch(self, request, *args, **kwargs):
        return super(ExerciseTextEditorView, self).dispatch(request, *args, **kwargs)

    def get(self, request):
        mode = request.GET.get('mode', 'lesson')
        field = request.GET.get('field', 'titel')
        non_empty = request.GET.get('non_empty', '1') in ('1', 'true', 'True')
        page = request.GET.get('page', '1')
        page_size = request.GET.get('page_size', '20')
        query = request.GET.get('q', '')
        lesson_param = request.GET.get('lesson')

        lessons = get_all_lessons_summary()
        known_lessons = [str(l['lesson']) for l in lessons]

        if lesson_param:
            lesson_param_str = str(lesson_param)
            if ' ' in lesson_param_str:
                possible_plus = lesson_param_str.replace(' ', '+').strip()
                if possible_plus in known_lessons:
                    lesson_param = possible_plus
                else:
                    lesson_param = lesson_param_str.strip()
            else:
                lesson_param = lesson_param_str.strip()

        if lesson_param and lesson_param in known_lessons:
            active_lesson = next(l['lesson'] for l in lessons if str(l['lesson']) == lesson_param)
            filter_lesson = active_lesson
        elif lessons:
            active_lesson = lessons[0]['lesson']
            filter_lesson = None
        else:
            active_lesson = 1
            filter_lesson = None

        if request.is_ajax() or request.GET.get('format') == 'json':
            if mode == 'list':
                result = get_filtered_exercises_page(
                    field=field,
                    non_empty=non_empty,
                    page=int(page) if page.isdigit() else 1,
                    page_size=int(page_size) if page_size.isdigit() else 20,
                    lesson=filter_lesson,
                    query=query
                )
                return JsonResponse({
                    'status': 'ok',
                    'exercises': result['exercises'],
                    'pagination': {
                        'page': result['page'],
                        'total_pages': result['total_pages'],
                        'total_items': result['total_items'],
                        'page_size': result['page_size'],
                    }
                })
            else:
                exercises = get_lesson_exercises_data(active_lesson)
                return JsonResponse({
                    'status': 'ok',
                    'lesson': active_lesson,
                    'exercises': exercises
                })

        if mode == 'list':
            p_data = get_filtered_exercises_page(
                field=field,
                non_empty=non_empty,
                page=int(page) if page.isdigit() else 1,
                page_size=int(page_size) if page_size.isdigit() else 20,
                lesson=filter_lesson,
                query=query
            )
            exercises = p_data['exercises']
            pagination_data = {
                'page': p_data['page'],
                'total_pages': p_data['total_pages'],
                'total_items': p_data['total_items'],
                'page_size': p_data['page_size']
            }
        else:
            exercises = get_lesson_exercises_data(active_lesson)
            pagination_data = None

        total_sugg_count = sum(l.get('sugg_count', 0) for l in lessons)
        lessons_with_sugg = [l['lesson'] for l in lessons if l.get('sugg_count', 0) > 0]

        return render(request, 'custom_user/exercise_text_editor.html', {
            'lessons': lessons,
            'current_lesson': active_lesson,
            'current_lesson_json': json.dumps(active_lesson),
            'current_field': field,
            'current_mode': mode,
            'non_empty': non_empty,
            'exercises': exercises,
            'exercises_json': json.dumps(exercises, ensure_ascii=False),
            'pagination_data': pagination_data,
            'pagination_json': json.dumps(pagination_data),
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
