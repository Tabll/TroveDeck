FROM python:3.14.8-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
COPY services/models/requirements.txt services/models/constraints.txt ./
RUN --mount=type=bind,source=services/models/vendor,target=/wheels,readonly \
    sed 's|https://download.pytorch.org/whl/cpu/torch-|file:///wheels/torch-|' requirements.txt > offline-requirements.txt && \
    pip install --timeout 120 --retries 4 --no-cache-dir --no-deps -r constraints.txt -r offline-requirements.txt && \
    pip check
COPY --chmod=0444 services/models/server.py .
USER 10001:10001
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
