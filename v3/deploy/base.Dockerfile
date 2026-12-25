FROM python:3.12-slim
COPY requirements.lock /tmp/requirements.lock
RUN python -m pip install --no-cache-dir --no-deps -r /tmp/requirements.lock && ln -s /usr/local /venv
