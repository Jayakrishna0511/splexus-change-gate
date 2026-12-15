FROM python:3.12-slim

# Standard library only: nothing to pip install.
WORKDIR /srv
COPY app ./app

ENV PORT=8080 \
    DATA_DIR=/data \
    PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8080

CMD ["python", "-m", "app.server"]
