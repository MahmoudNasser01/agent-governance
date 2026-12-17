# Build from the repository root:  docker build -f server/Dockerfile .
# The image holds server/ and client/: the server builds the client that
# developer machines download from the client folder next to it.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_DEBUG=0
WORKDIR /app

COPY server/requirements.txt server/requirements-base.txt server/
RUN pip install --no-cache-dir -r server/requirements.txt

COPY server/ server/
COPY client/ client/
COPY content/ content/

RUN useradd --system --no-create-home app
USER app
WORKDIR /app/server
EXPOSE 8000

# Migrations run on every start; they do nothing when the database is current.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn governance.wsgi --bind 0.0.0.0:8000 --workers 3 --access-logfile -"]
