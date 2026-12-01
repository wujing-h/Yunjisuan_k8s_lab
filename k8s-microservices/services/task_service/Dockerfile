FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \\
    && useradd --uid 10001 --create-home appuser \\
    && mkdir -p /data && chown appuser:appuser /data
COPY common ./common
COPY services/__init__.py ./services/__init__.py
COPY services/task_service ./services/task_service
COPY scripts ./scripts
USER 10001:10001
EXPOSE 8000
# 固定单进程、四线程；各轮实验保持相同设置，仅改变 Pod 数量。
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--timeout", "90", "--access-logfile", "-", "services.task_service.app:create_app()"]
