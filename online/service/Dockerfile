FROM python:3.12-slim AS build
WORKDIR /app
COPY linux.lock split.py ./
RUN pip install --no-cache-dir -i https://mirrors.cloud.tencent.com/pypi/simple uv==0.12.24
RUN uv pip install --system --no-cache --index-url https://mirrors.cloud.tencent.com/pypi/simple --no-deps -r linux.lock && python -m pip check
RUN python split.py
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1 PORT=9000 TLS_API_ONLY=1 TLS_PLANNER=jiuwenswarm TLS_DB=/tmp/tls.sqlite JIUWENSWARM_DATA_DIR=/tmp/jiuwen JIUWENSWARM_CONFIG_URL=off OTEL_ENABLED=false TLS_OCR=off TLS_PUBLIC_LOOKUP=0
WORKDIR /app
COPY --from=build /layers/0/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/1/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/2/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/3/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/4/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/5/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/6/ /usr/local/lib/python3.12/site-packages/
COPY --from=build /layers/7/ /usr/local/lib/python3.12/site-packages/
COPY backend ./backend
RUN useradd -m -u 10001 traveler && chown traveler /app
USER traveler
RUN python -c 'from backend.app import app; from backend.platform_team import Platform; from backend.swarm import AgentBackend; from jiuwenswarm.runtime.service import AgentRuntime'
EXPOSE 9000
CMD ["python","-m","uvicorn","backend.app:app","--host","0.0.0.0","--port","9000","--no-access-log","--workers","1"]
