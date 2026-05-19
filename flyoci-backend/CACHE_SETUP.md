After switching Django cache to `DatabaseCache`, create the cache table and apply migrations:

```bash
python manage.py createcachetable
python manage.py migrate
```

Notes:
- This project now uses an in-memory Celery broker for local development. No Redis or Docker is required to process tasks locally.
- If you later want to use Redis for production, revert `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND` and add `redis` back to `requirements.txt`.
