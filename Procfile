web: python manage.py migrate --noinput && python manage.py collectstatic --noinput && waitress-serve --listen=0.0.0.0:$PORT aakavi_erp.wsgi:application
