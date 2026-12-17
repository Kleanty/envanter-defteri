FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /uygulama
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app app
COPY scripts scripts
RUN useradd -m envanter && mkdir /veri && chown envanter /veri
USER envanter
ENV BULUT_VERI=/veri DINLE_ADRES=0.0.0.0 DINLE_PORT=8000
VOLUME /veri
EXPOSE 8000
CMD ["python", "scripts/bulut_calistir.py"]
