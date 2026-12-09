from custom_user.models import User
from django.contrib.auth.views import logout_then_login
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import NoReverseMatch, reverse
from django.views import generic
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from pure_pagination import Paginator
from pybb import defaults
from pybb.models import Post, Topic
from pybb.views import UserView as PybbUserView


class ForumUserView(PybbUserView):
    def get_object(self, queryset=None):
        return get_object_or_404(User, username=self.kwargs['username'])

    def get(self, request, *args, **kwargs):
        username = self.kwargs.get('username', '')
        exact_user = User.objects.filter(username=username).first()
        if exact_user is None:
            ci_matches = list(User.objects.filter(username__iexact=username)[:2]) if username else []
            if len(ci_matches) == 1:
                try:
                    canonical_url = reverse('pybb:user', kwargs={'username': ci_matches[0].username})
                except NoReverseMatch:
                    raise Http404('No User matches the given query.')
                query_string = request.META.get('QUERY_STRING', '')
                if query_string:
                    canonical_url = '%s?%s' % (canonical_url, query_string)
                return redirect(canonical_url, permanent=True)
            raise Http404('No User matches the given query.')
        self.object = exact_user
        context = self.get_context_data(object=self.object)
        return self.render_to_response(context)


class UserPosts(generic.ListView):
    model = Post
    paginate_by = defaults.PYBB_TOPIC_PAGE_SIZE
    paginator_class = Paginator
    template_name = 'pybb/user_posts.html'

    def dispatch(self, request, username, *args, **kwargs):
        self.user = get_object_or_404(User, username=username)
        return super(UserPosts, self).dispatch(request, *args, **kwargs)

    def get_queryset(self):
        qs = super(UserPosts, self).get_queryset()
        qs = qs.filter(user=self.user)
        qs = qs.filter(on_moderation=False)
        qs = qs.filter(topic__forum__hidden=False)
        qs = qs.order_by('-created', '-updated')
        return qs

    def get_context_data(self, **kwargs):
        context = super(UserPosts, self).get_context_data(**kwargs)
        context['target'] = self.user
        return context


class UserTopics(generic.ListView):
    model = Topic
    paginate_by = defaults.PYBB_FORUM_PAGE_SIZE
    paginator_class = Paginator
    template_name = 'pybb/user_topics.html'

    def dispatch(self, request, username, *args, **kwargs):
        self.user = get_object_or_404(User, username=username)
        return super(UserTopics, self).dispatch(request, *args, **kwargs)

    def get_queryset(self):
        qs = super(UserTopics, self).get_queryset()
        qs = qs.filter(user=self.user)
        qs = qs.filter(on_moderation=False)
        qs = qs.filter(forum__hidden=False)
        qs = qs.order_by('-updated', '-created')
        return qs

    def get_context_data(self, **kwargs):
        context = super(UserTopics, self).get_context_data(**kwargs)
        context['target'] = self.user
        return context


@csrf_protect
@require_POST
@never_cache
def safe_logout(request):
    return logout_then_login(request, request.POST.get('next'))