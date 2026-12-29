from django.conf.urls import url
from . import views
from .ses_webhook import SesSnsWebhookView

urlpatterns = [
	url('^unsubscribe/(?P<key>[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/$', views.unsubscribe, name='unsubscribe'),
	url('^subscribe/(?P<key>[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/$', views.subscribe, name='subscribe'),
	url('^subscribe-user/$', views.subscribe_user, name='subscribe_user'),
	url('^ses/event-webhook/$', SesSnsWebhookView.as_view(), name='ses_event_webhook'),
]
