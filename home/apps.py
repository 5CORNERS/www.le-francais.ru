# -*- coding: utf-8 -*-
from django.apps import AppConfig


class HomeConfig(AppConfig):
    name = 'home'

    def ready(self):
        from home.nav_trees import connect_nav_tree_signals

        connect_nav_tree_signals()
