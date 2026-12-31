# Build from the repository root: docker build -f checker/Dockerfile -t uae-einvoice-checker .
FROM python:3.12-slim
WORKDIR /srv
COPY checker/requirements.txt checker/requirements.txt
RUN pip install --no-cache-dir -r checker/requirements.txt
COPY uae_einvoice uae_einvoice
COPY checker checker
COPY LICENSE NOTICE ./
ENV PYTHONPATH=/srv HOST=0.0.0.0 PORT=8030
USER nobody
EXPOSE 8030
CMD ["python", "checker/app.py"]
