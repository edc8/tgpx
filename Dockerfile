FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scripts/pool.py scripts/probe_agent.py ./scripts/
WORKDIR /app/scripts
EXPOSE 8787
USER 10001:10001
CMD ["python", "probe_agent.py"]
