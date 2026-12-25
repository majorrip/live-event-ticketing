FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
# The dev tools are included so that the tests run in the same image.
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY . .
RUN useradd --system app
USER app
EXPOSE 8000
