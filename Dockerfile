FROM python:3.12-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV HOST=0.0.0.0 PORT=8000 NO_BROWSER=1 DATA_DIR=/data CONFIG_DIR=/data/config
EXPOSE 8000
CMD ["python", "-m", "app"]
