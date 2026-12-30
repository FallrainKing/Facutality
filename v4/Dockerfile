FROM python:3.12-slim
ENV CREWAI_DISABLE_TELEMETRY=true OTEL_SDK_DISABLED=true
RUN pip install --no-cache-dir crewai==1.15.56 fastapi uvicorn httpx PyMySQL cryptography python-multipart sqlalchemy pymupdf openpyxl python-docx python-pptx argon2-cffi ag-ui-protocol==1.0.0 authlib==1.10.0 pyotp==2.9.0 email-validator==2.3.0 anthropic==0.73.0 openai==2.54.0
