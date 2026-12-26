# Runs the ERP on this computer, faster than plain "runserver":   .\run_local.ps1
# One database connection is kept open for every page, and rows are kept until an entry changes (core/querycache.py).
# --nothreading: with threads each one would keep its own connection, and Supabase allows only 15.
$env:ERP_REPORT_CACHE_SECONDS = "14400"
$env:ERP_DB_CONN_MAX_AGE = "600"
python "$PSScriptRoot\manage.py" runserver 127.0.0.1:8000 --nothreading
