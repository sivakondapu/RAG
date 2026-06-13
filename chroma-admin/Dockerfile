FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir streamlit chromadb pandas

COPY app.py .

EXPOSE 3001

CMD ["streamlit", "run", "app.py", "--server.port=3001", "--server.address=0.0.0.0", "--server.headless=true"]
