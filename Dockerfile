FROM python:3.14-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ripgrep ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY maru_lang ./maru_lang
RUN pip install . \
    && groupadd --gid 1000 maru \
    && useradd --uid 1000 --gid maru --create-home maru \
    && mkdir -p /var/lib/maru/files /var/log/maru \
    && chown -R maru:maru /var/lib/maru /var/log/maru

USER maru
EXPOSE 7600
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7600/health', timeout=3).read()"
ENTRYPOINT ["maru"]
CMD ["serve", "--host", "0.0.0.0", "--port", "7600"]
