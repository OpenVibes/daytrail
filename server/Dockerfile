FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 DAYTRAIL_DATA=/data
WORKDIR /src
# The pre-deploy test suite exercises scanner commit discovery in temporary repositories.
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn[standard]>=0.30" "pydantic>=2.7" "httpx>=0.27" \
      "pillow>=10" "mcp<2" "pytest>=8"
COPY pyproject.toml README.md LICENSE ./
COPY daytrail_server ./daytrail_server
COPY tests ./tests
RUN pip install --no-cache-dir --no-deps . \
 && useradd --uid 1000 --create-home daytrail \
 && mkdir -p /data && chown daytrail /data
USER daytrail
EXPOSE 8940
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('DAYTRAIL_PORT','8940'))"
CMD ["daytrail", "serve"]
