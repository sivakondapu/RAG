# RabbitMQ — Setup, Topology & Operations

> Message broker for async document ingestion in the Enterprise RAG Platform.

---

## Why RabbitMQ

| Need | How RabbitMQ handles it |
|---|---|
| Priority ingestion | Native priority queues — compliance docs jump ahead of bulk re-indexes |
| Long-running tasks (30–60s PDF embed) | Configurable ACK timeout; worker holds message until ChromaDB confirms |
| Failed document recovery | Native dead-letter exchange — failed messages route to DLQ automatically |
| Visibility | Built-in management UI at port 15672 — queue depth, rates, DLQ inspect |
| Reliable delivery | Durable queues + persistent messages survive broker restarts |

---

## Docker Compose Service

```yaml
rabbitmq:
  image: rabbitmq:3.13-management-alpine
  container_name: rag-rabbitmq
  restart: unless-stopped
  environment:
    RABBITMQ_DEFAULT_USER: rag_user
    RABBITMQ_DEFAULT_PASS: rag_pass
  volumes:
    - rabbitmq_data:/var/lib/rabbitmq
  ports:
    - "5672:5672"    # AMQP protocol
    - "15672:15672"  # Management UI
  healthcheck:
    test: ["CMD", "rabbitmq-diagnostics", "ping"]
    interval: 10s
    timeout: 5s
    retries: 5
```

**Start the full stack:**
```bash
docker compose up -d
```

**Start RabbitMQ only:**
```bash
docker compose up -d rabbitmq
```

---

## Exchange & Queue Topology

```
┌─────────────────────────────────────────────────────┐
│  Exchange: rag.ingestion  (topic, durable)          │
│                                                     │
│  ingestion.high   ──►  rag.queue.high               │
│  ingestion.normal ──►  rag.queue.normal             │
│  ingestion.low    ──►  rag.queue.low                │
│                                                     │
│  All queues → x-dead-letter-exchange: rag.dlx       │
└─────────────────────────────────────────────────────┘
         │ (on reject / unacked after TTL)
         ▼
┌─────────────────────────────────────────────────────┐
│  Exchange: rag.dlx  (fanout, durable)               │
│              ──►  rag.queue.dlq                     │
└─────────────────────────────────────────────────────┘
```

**Priority assignment:**

| Trigger | Queue | Routing key |
|---|---|---|
| Manual UI upload (user waiting) | `rag.queue.high` | `ingestion.high` |
| MinIO webhook auto-sync | `rag.queue.normal` | `ingestion.normal` |
| Nightly full re-index | `rag.queue.low` | `ingestion.low` |
| Processing failed 3× | `rag.queue.dlq` | (DLX fanout) |

---

## Connection Settings

| Setting | Value |
|---|---|
| Host (in Docker network) | `rabbitmq` |
| Host (from host machine) | `localhost` |
| AMQP port | `5672` |
| Management UI port | `15672` |
| Username | `rag_user` |
| Password | `rag_pass` |
| URL (backend env) | `amqp://rag_user:rag_pass@rabbitmq:5672/` |

---

## Management UI

Open in browser: **http://localhost:15672**
Login: `rag_user` / `rag_pass`

Key views:
- **Queues** tab → see message counts, processing rates, DLQ depth
- **Exchanges** tab → verify `rag.ingestion` and `rag.dlx` exist
- **Connections** tab → verify backend and worker are connected

---

## Important Commands

**Check RabbitMQ is healthy:**
```bash
docker exec rag-rabbitmq rabbitmq-diagnostics ping
```

**List all queues with message counts:**
```bash
docker exec rag-rabbitmq rabbitmqctl list_queues name messages consumers
```

**List exchanges:**
```bash
docker exec rag-rabbitmq rabbitmqctl list_exchanges name type durable
```

**List bindings:**
```bash
docker exec rag-rabbitmq rabbitmqctl list_bindings
```

**Inspect the DLQ (dead-letter queue):**
```bash
docker exec rag-rabbitmq rabbitmqctl list_queues name messages \
  | grep dlq
```

**Purge a queue (development only — deletes all messages):**
```bash
docker exec rag-rabbitmq rabbitmqctl purge_queue rag.queue.low
```

**Republish DLQ messages (move failed back to normal queue):**
Use the Management UI → Queues → `rag.queue.dlq` → Get Messages → republish,
or use the shovel plugin for automated DLQ replay.

**View worker logs:**
```bash
docker logs rag-worker --follow
```

**Scale workers (run 2 worker containers):**
```bash
docker compose up -d --scale rag-worker=2
```

**Restart just the worker:**
```bash
docker compose restart rag-worker
```

---

## Worker Process

The ingestion worker (`app/workers/ingestion_worker.py`) is a standalone async process:
- Connects to RabbitMQ with `aio_pika.connect_robust` (auto-reconnects on drop)
- Sets `prefetch_count=4` — up to 4 messages in-flight concurrently
- Consumes from `rag.queue.high`, `rag.queue.normal`, `rag.queue.low` simultaneously
- On failure: message goes to `rag.queue.dlq` (not silently dropped)

**Run worker locally (outside Docker):**
```bash
cd backend
RABBITMQ_URL=amqp://rag_user:rag_pass@localhost:5672/ python -m app.workers.ingestion_worker
```

---

## Troubleshooting

**Worker can't connect to RabbitMQ:**
```bash
# Check RabbitMQ is up
docker compose ps rabbitmq

# Check logs
docker logs rag-rabbitmq

# Verify credentials
docker exec rag-rabbitmq rabbitmqctl list_users
```

**Messages accumulating in normal queue but not being processed:**
```bash
# Check worker is running
docker compose ps rag-worker

# Check worker logs for errors
docker logs rag-worker --tail 50
```

**Message stuck in DLQ:**
```bash
# See DLQ message count
docker exec rag-rabbitmq rabbitmqctl list_queues name messages | grep dlq

# Inspect via management UI at http://localhost:15672
# Queues → rag.queue.dlq → Get Messages
```
