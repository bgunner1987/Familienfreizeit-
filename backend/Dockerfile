FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
COPY --chmod=0444 requirements.txt /app/requirements.txt
COPY --chmod=0444 constraints.txt /app/constraints.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /app/requirements.txt -c /app/constraints.txt
COPY --chmod=0555 ff_core /app/ff_core
COPY --chmod=0555 ff_probe /app/ff_probe
COPY --chmod=0555 ff_select /app/ff_select
COPY --chmod=0555 ff_app /app/ff_app
COPY --chmod=0444 sources.json market_sources.json destinations.json healthcheck.py /app/
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD ["python","/app/healthcheck.py"]
CMD ["python","-m","ff_app"]
