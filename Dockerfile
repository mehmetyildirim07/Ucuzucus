FROM python:3.12-slim
RUN useradd -m -u 1000 user
WORKDIR /code
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Dosyalar düz yüklendi; uygulamanın beklediği klasör yapısını burada kuruyoruz
COPY server.py scanner.py airports.py /code/app/
RUN touch /code/app/__init__.py
COPY index.html /code/app/static/index.html
COPY airports.json /code/app/data/airports.json
ENV UCUZUCUS_CACHE=/tmp/ucuzucus-cache
USER user
EXPOSE 7860
# Hugging Face 7860 portunu kullanır; Render gibi yerler PORT değişkenini verir
CMD ["sh", "-c", "uvicorn app.server:app --host 0.0.0.0 --port ${PORT:-7860}"]
