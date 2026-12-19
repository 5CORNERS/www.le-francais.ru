from django.conf.urls import url
from . import views

urlpatterns = [
	url('^/account/saw_message/$', views.SawMessageView.as_view(), name='saw_message'),
	url('admin_commands/exercise-texts/$', views.ExerciseTextEditorView.as_view(), name='exercise_texts_editor'),
	url('admin_commands/exercise-texts/save/$', views.ExerciseTextSaveView.as_view(), name='exercise_texts_save'),
	url('admin_commands/$', views.AdminCommands.as_view(), name='admin_commands'),
	url('update_timezone/$', views.update_timezone, name='update_timezone'),
	url('^add-log-message/$', views.add_log_message, name='add_log_message'),
	url('^force_login/$', views.ForceLogin.as_view(), name='force_login'),
	url('^login/config/$', views.login_config, name='login_config'),
	url(r'^login/$', views.SocialAuthAwareLoginView.as_view(), name='social_aware_login'),
	url(r'^signup/$', views.NeverCacheSignupView.as_view(), name='never_cache_signup'),
	url(r'^password/reset/$', views.NeverCachePasswordResetView.as_view(), name='never_cache_password_reset'),
	url(r'^password/reset/key/(?P<uidb36>[0-9A-Za-z]+)-(?P<key>.+)/$', views.NeverCachePasswordResetFromKeyView.as_view(), name='never_cache_password_reset_from_key'),
	url(r'^social/email/$', views.social_email_prompt, name='social_email_prompt'),
	url(r'^social/confirm-email/$', views.social_email_confirm, name='social_email_confirm'),
]
