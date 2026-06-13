# Enterprise Multimodal RAG Platform

Production-style full-stack RAG system with:

- Backend: FastAPI + LangChain + ChromaDB + Postgres + MinIO
- Frontend: React (Vite + TypeScript + Tailwind CSS)
- Document coverage: PDF, scanned PDF, Word (`.docx`/`.doc`), images, CSV/Excel tables, text/json/md/html
- OpenAI chat model default: `gpt-4o-mini`

## Project Structure

```text
extract/
|- backend/
|  |- app/
|  |- scripts/
|  |- tests/
|  |- data/
|  |- Dockerfile
|  `- pyproject.toml
|- frontend/
|  |- src/
|  |- Dockerfile
|  `- nginx.conf
|- docs/
|  `- PROJECT_FLOW.md
`- docker-compose.yml
```

## OpenAI Model Setup

You already placed `.env` in `backend`. Ensure it contains:

```env
OPENAI_API_KEY=your_key
OPENAI_CHAT_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

## Run with Docker (Frontend + Backend + ChromaDB)

From `extract/`:

```bash
docker compose up --build
```

Services:

- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000`
- ChromaDB HTTP: `http://localhost:8001`
- Postgres: `localhost:5432`
- MinIO API: `http://localhost:9000`
- MinIO Console: `http://localhost:9001`
- Backend debug log file (host): `backend/data/logs/rag_debug.log`

Stop:

```bash
docker compose down
```

Reset all persisted data:

```bash
docker compose down -v
```

Note:

- Backend data is bind-mounted (`./backend/data:/app/data`) so logs and uploads are directly visible on host.

## Local (Non-Docker) Run

Backend:

```bash
cd backend
pip install -e .
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

`vite` is configured to proxy `/api` to `http://localhost:8000` in local dev.

## API Endpoints

- `GET /api/v1/health`
- `POST /api/v1/documents/upload`
- `POST /api/v1/documents/index-synthetic`
- `GET /api/v1/documents/stats`
- `GET /api/v1/documents/files`
- `GET /api/v1/documents/files/{document_id}/download`
- `DELETE /api/v1/documents/files/{document_id}`
- `POST /api/v1/chat/query`

## Sanity Validation

```bash
cd backend
python -m scripts.sanity_test
pytest -q
```

## Chroma Cleanup (File-wise)

Utility script:

- `backend/scripts/chroma_cleanup.py`

Examples:

```bash
cd backend
python -m scripts.chroma_cleanup --list
python -m scripts.chroma_cleanup --list-files
python -m scripts.chroma_cleanup --delete-document-id "<document_id>" --yes
python -m scripts.chroma_cleanup --delete-file-name "my_file.pdf" --yes
python -m scripts.chroma_cleanup --delete-synthetic --yes
```

Inside Docker:

```bash
docker compose exec -T backend python -m scripts.chroma_cleanup --list
docker compose exec -T backend python -m scripts.chroma_cleanup --list-files
docker compose exec -T backend python -m scripts.chroma_cleanup --delete-document-id "<document_id>" --yes
```
