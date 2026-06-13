# Service URLs

All URLs are accessible from the host machine when the stack is running (`docker compose up -d`).

---

## Web UIs

| Service | URL | Login |
|---|---|---|
| **Frontend** | http://localhost:5173 | — |
| **RabbitMQ Management** | http://localhost:15672 | `rag_user` / `rag_pass` |
| **MinIO Console** | http://localhost:9001 | `minioadmin` / `minioadmin` |

---

## APIs

| Service | URL | Notes |
|---|---|---|
| **Backend API** | http://localhost:8000 | FastAPI REST API |
| **Backend API Docs** | http://localhost:8000/docs | Swagger UI (interactive) |
| **Backend API Docs** | http://localhost:8000/redoc | ReDoc (read-only) |
| **Backend Health** | http://localhost:8000/api/v1/health | Returns `{"status": "ok"}` |
| **MinIO S3 API** | http://localhost:9000 | S3-compatible endpoint |
| **ChromaDB API** | http://localhost:8001 | Vector store HTTP API |
| **ChromaDB Heartbeat** | http://localhost:8001/api/v1/heartbeat | Health check |

---

## Database

| Service | Host | Port | DB | User | Password |
|---|---|---|---|---|---|
| **PostgreSQL** | `localhost` | `5432` | `rag_db` | `rag_user` | `rag_password` |
| **RabbitMQ AMQP** | `localhost` | `5672` | — | `rag_user` | `rag_pass` |

---

## Inside Docker Network (`rag_default`)

Use these URLs when one container talks to another:

| Service | Internal URL |
|---|---|
| Backend | `http://backend:8000` |
| ChromaDB | `http://chromadb:8000` |
| PostgreSQL | `postgresql+psycopg://rag_user:rag_password@postgres:5432/rag_db` |
| RabbitMQ | `amqp://rag_user:rag_pass@rabbitmq:5672/` |
| MinIO S3 | `http://minio:9000` |
