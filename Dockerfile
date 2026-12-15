FROM python:3.12-slim

# Kør som almindelig bruger i stedet for root (mindre angrebsflade)
RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
ENV PYTHONPATH=/app/src
COPY models ./models
USER app
EXPOSE 8000
CMD ["uvicorn", "voltedge.main:app", "--host", "0.0.0.0", "--port", "8000"]
