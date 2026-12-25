FROM fac3-base:1
COPY cli/ /cli/
COPY relay.py /relay.py
RUN chmod -R a+rX /usr/local/lib/python3.12/site-packages /cli /relay.py
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/python","-IB","/relay.py"]
