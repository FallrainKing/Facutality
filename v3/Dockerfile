FROM fac3-base:1
COPY deps /opt/deps
RUN chmod -R a+rX /usr/local/lib/python3.12/site-packages && pip install --no-index --no-deps /opt/deps/*.whl
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/srv FAC_DATA=/tmp/fac
COPY --chmod=755 app app
COPY --chmod=755 v3 v3
COPY --chmod=755 web/vendor/pdfjs web/vendor/pdfjs
