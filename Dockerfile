FROM python:3.12-alpine
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.txt
COPY comments.py .
RUN chmod 0644 /app/comments.py && mkdir -p /var/lib/primuse && chown nobody:nogroup /var/lib/primuse
USER nobody
EXPOSE 8080
CMD ["python", "-B", "/app/comments.py"]
