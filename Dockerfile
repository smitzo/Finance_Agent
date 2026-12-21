FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT=8000

WORKDIR /app

COPY requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir --no-deps -r /app/requirements.lock && pip check

RUN addgroup --system app && adduser --system --ingroup app app \
    && chown app:app /app
COPY --chown=app:app . /app
# Precompile bytecode: the app cannot write .pyc at runtime, and recompiling on
# every start is slow on small CPU allocations.
RUN python -m compileall -q /app

USER app

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=5 CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
