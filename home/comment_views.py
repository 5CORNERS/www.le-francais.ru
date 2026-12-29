# -*- coding: utf-8 -*-
from django_comments.views.comments import post_comment
from django_comments_xtd.api import views as xtd_api_views

from home.comment_forms import comment_request_user


def post_comment_with_captcha(request, next=None, using=None):
    with comment_request_user(request.user):
        return post_comment(request, next=next, using=using)


class CommentCreateWithCaptcha(xtd_api_views.CommentCreate):
    def post(self, request, *args, **kwargs):
        with comment_request_user(request.user):
            return super(CommentCreateWithCaptcha, self).post(request, *args, **kwargs)
