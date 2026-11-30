# LedgerFlow v2 — standalone OCR service image (ADR-0024).
#
# THE BUILD CONTEXT IS THE REPO ROOT:
#   docker build -f services/ocr/Dockerfile -t ledgerflow-ocr .
#
# Run with the shared secret and Google credentials (on Cloud Run the runtime
# service account supplies ADC; elsewhere mount a key file):
#   docker run -p 8100:8000 \
#     -e OCR_SERVICE_SECRET \
#     -e GOOGLE_APPLICATION_CREDENTIALS=/secrets/gcp-key.json \
#     -e GOOGLE_CLOUD_PROJECT \
#     -v /path/to/gcp-key.json:/secrets/gcp-key.json:ro ledgerflow-ocr
# Optional: LEDGERFLOW_LLM_MODEL, LEDGERFLOW_LLM_LOCATION, LEDGERFLOW_LLM.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY services/ocr/requirements.txt services/ocr/requirements.txt
RUN pip install -r services/ocr/requirements.txt

COPY shared/ shared/
COPY services/ocr/reading/ services/ocr/reading/
COPY services/ocr/service/ services/ocr/service/
# Only the domain modules the reader imports (state codes, GSTIN checks, tax
# head patterns). Listed one by one so no classify/accounting code gets in.
COPY server/app/__init__.py server/app/
COPY server/app/domain/__init__.py server/app/domain/config.py \
     server/app/domain/validate.py server/app/domain/tax_heads.py \
     server/app/domain/

ENV PYTHONPATH=/app:/app/server:/app/services/ocr

# Fail the build if the reader grows an import that was not copied above.
RUN python -c "import service.app"

EXPOSE 8000
CMD ["sh", "-c", "uvicorn service.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
