command = '/home/www/venv/bin/gunicorn'
pythonpath = '/home/www'
# Faqat lokal: nginx web.stuckapp.ru → 127.0.0.1:8001. 0.0.0.0 bo'lsa sayt HTTPS'siz to'g'ridan-to'g'ri ochiq bo'ladi
bind = '127.0.0.1:8001'
# 1 GB RAM uchun: 2 ta asinxron (Uvicorn) worker yetarli, har biri ~130–200 MB
workers = 2
user = 'www'
limit_request_fields = 32000
limit_request_field_size = 0
raw_env = 'DJANGO_SETTINGS_MODULE=Fenix.settings'
errorlog = '/home/www/gunicorn_error.log'
accesslog = '/home/www/gunicorn_access.log'
# DEBUG darajasi diskni tez to'ldiradi (gunicorn_error.log 120 MB bo'lgan)
loglevel = 'info'
timeout = 0
keepalive = 120
worker_class = "uvicorn.workers.UvicornWorker"
