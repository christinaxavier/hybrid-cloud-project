FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
USER nobody
# Port 80 on the host network, so the host firewall decides who can connect.
CMD ["gunicorn", "--bind", "0.0.0.0:80", "--workers", "2", "--worker-tmp-dir", "/dev/shm", "app:app"]
