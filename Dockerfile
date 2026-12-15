FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken \
    DATA_DIR=/home/user/app/data \
    RATE_LIMIT_QUESTIONS_PER_HOUR=40 \
    RATE_LIMIT_UPLOADS_PER_HOUR=15

RUN useradd -m -u 1000 user && mkdir -p /home/user/app && chown user:user /home/user/app
WORKDIR /home/user/app

COPY requirements.txt .
RUN pip install -r requirements.txt && \
    python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" && chmod -R a+rX /opt/tiktoken

COPY --chown=user . .
USER user
EXPOSE 7860
# Render and other hosts pass the port in $PORT; Hugging Face uses 7860.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips '*'"]
