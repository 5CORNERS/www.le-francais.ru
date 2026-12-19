#!/bin/bash
/app/.heroku/python/bin/python3 /app/manage.py ads_clean_sessions
/app/.heroku/python/bin/python3 /app/manage.py cull_logs 30