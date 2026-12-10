FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY blockchain/ blockchain/
COPY empresa/ empresa/
COPY clientes/ clientes/
COPY testes/ testes/

ENV PYTHONUNBUFFERED=1 PORTA=5001 DADOS=/dados REDE=/app/rede
EXPOSE 5001 7001

CMD ["python", "-m", "empresa.servidor"]
