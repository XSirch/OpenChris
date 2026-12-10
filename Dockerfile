FROM python:3.13-slim-bookworm AS web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --create-home --uid 10001 openchris \
 && install -d -o openchris -g openchris -m 0700 /var/lib/openchris
COPY openchris/ openchris/
RUN python -m openchris.vendor
USER openchris
ENV OPENCHRIS_STATE=/var/lib/openchris
EXPOSE 8000
CMD ["python", "-m", "openchris"]
