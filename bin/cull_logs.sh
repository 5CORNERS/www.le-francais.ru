#!/bin/bash
status=0
/app/.heroku/python/bin/python3 /app/manage.py ads_clean_sessions
/app/.heroku/python/bin/python3 /app/manage.py cull_logs 30 || status=1
/app/.heroku/python/bin/python3 /app/manage.py sync_coverbe_articles || status=1
exit $status
