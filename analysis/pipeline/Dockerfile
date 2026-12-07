FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY . /app/analysis/pipeline
ENV PYTHONUNBUFFERED=1 RUNTIME__DLTHUB_TELEMETRY=false DATA_WRITER__BUFFER_MAX_ITEMS=250
ENTRYPOINT ["python", "-m", "analysis.pipeline"]
