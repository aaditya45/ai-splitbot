# SPLITBOT Chatbot API

FastAPI backend for the SPLITBOT React Native chatbot. It stores conversations in its own PostgreSQL database and is designed to read app data only through fixed, server-defined tools. The LLM endpoint is OpenAI-compatible; the sample configuration targets Groq.

> **Important:** The app-data tool SQL currently contains conspicuous `PLACEHOLDER_*` table/column identifiers. The real app schema was not provided. Replace them before using tools against the application database. No generated tool accepts SQL or a model-supplied user ID.

## Requirements

- Python 3.12
- PostgreSQL 16
- Groq API key and a model verified to support tool calling
- Access to the existing app database using a dedicated read-only role
- Docker Desktop only if using the optional Compose setup

## Local setup (without Docker)

Create a chatbot database and role in local PostgreSQL. Run as a PostgreSQL administrator:

```sql
CREATE ROLE chatbot LOGIN PASSWORD 'choose-a-local-password';
CREATE DATABASE chatbot OWNER chatbot;
```

In Command Prompt:

```cmd
cd C:\software\java\splitwise\ai-chatbot
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
copy .env.example .env
```

Edit `.env`. Set the chatbot and app-data database URLs, Groq key/model, and JWT settings. Keep the actual credentials in `.env`, never in `.env.example` or source files.

```dotenv
DATABASE_URL=postgresql+asyncpg://chatbot:your-password@localhost:5432/chatbot
APP_DATA_DATABASE_URL=postgresql+asyncpg://readonly_app:your-password@localhost:5432/your_app_database
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=your-groq-api-key
LLM_MODEL=your-verified-tool-calling-model
JWT_ALGORITHM=HS256
JWT_SECRET=your-app-compatible-jwt-secret
CORS_ORIGINS=[]
```

`CORS_ORIGINS` accepts a JSON string list, an empty list (`[]`), an empty value, or comma-separated browser origins. Native React Native requests do not normally use browser CORS; React Native Web does.

Run the schema migration and start the API:

```cmd
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 9898
```

OpenAPI docs: <http://localhost:9898/docs>. Liveness: <http://localhost:9898/health>. Readiness checks both database connections: <http://localhost:9898/health/ready>.

In Swagger UI, click **Authorize** and paste the JWT access token into the BearerAuth field. Swagger adds the `Bearer` prefix to requests, so do not type that prefix into the field.

All `/v1/*` endpoints require this Bearer token, including `/v1/config`. The `/health` and `/health/ready` probes, Swagger UI, and OpenAPI schema remain public.

## Environment variables

| Variable | Purpose |
|---|---|
| `APP_ENV`, `APP_NAME`, `BOT_ROLE`, `LOG_LEVEL` | Application identity and logging |
| `CORS_ORIGINS` | JSON array or comma-separated browser origins |
| `DATABASE_URL` | Chatbot-owned PostgreSQL database (read/write) |
| `APP_DATA_DATABASE_URL` | Existing application database (read-only role) |
| `LLM_BASE_URL` | OpenAI-compatible endpoint; Groq is `https://api.groq.com/openai/v1` |
| `LLM_API_KEY`, `LLM_MODEL` | Secret key and tool-calling model name |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS` | Provider timeout and response budget |
| `LLM_MAX_CONCURRENT_REQUESTS` | Per-process simultaneous LLM/tool conversations |
| `MAX_TOOL_ITERATIONS` | Maximum model tool-call rounds |
| `TOOL_QUERY_TIMEOUT_MS`, `TOOL_MAX_ROWS` | Read-only query bound and row cap |
| `MAX_MESSAGE_CHARS`, `MAX_HISTORY_MESSAGES` | Request and context limits |
| `RATE_LIMIT_PER_HOUR`, `RATE_LIMIT_PER_DAY` | Per-user message limits |
| `JWT_ALGORITHM` | `HS256`, `HS512`, or `RS256` |
| `JWT_SECRET` | Existing app JWT shared secret, for HS256 or HS512 |
| `JWT_PUBLIC_KEY`, `JWKS_URL` | RS256 public key or JWKS endpoint |
| `JWT_ISSUER`, `JWT_AUDIENCE` | Optional required token claims |
| `JWT_USER_ID_CLAIM`, `USER_ID_TYPE` | Claim name and `uuid`, `integer`, or `string` |
| `MIN_APP_VERSION`, `CHATBOT_ENABLED` | Mobile compatibility and feature switch |
| `CHATBOT_DB_PASSWORD` | Optional Compose database password |
| `APP_DATA_DATABASE_URL_DOCKER` | App database URL as seen inside the Compose API container |
| `TEST_DATABASE_URL` | Disposable PostgreSQL test database; name must end in `_test` |

Use the corresponding variables in `.env.example` as a starting point. For database passwords containing URI-reserved characters, URL-encode the password.

## Migrations

```cmd
alembic upgrade head
```

For the optional container setup, the API container runs this migration before Uvicorn starts. The chatbot migration changes only the chatbot database.

## Tests and lint

Unit tests use fake LLM responses and make no provider calls:

```cmd
pytest
ruff check app tests
```

API/database integration tests require a **disposable** PostgreSQL database whose name ends in `_test`. Create it separately, then set the URL in the same terminal before running pytest:

PowerShell:

```powershell
$env:TEST_DATABASE_URL = "postgresql+asyncpg://test_user:password@localhost:5432/chatbot_test"
pytest
```

Command Prompt:

```cmd
set "TEST_DATABASE_URL=postgresql+asyncpg://test_user:password@localhost:5432/chatbot_test"
pytest
```

The integration fixture drops and recreates tables in that test database. It refuses to run against a database whose name does not end in `_test`. Do not point it at development or production data.

## API examples

Set a valid JWT from the existing app:

```sh
export TOKEN='your-existing-app-jwt'
export API='http://localhost:9898'
```

On Windows PowerShell, use `$env:TOKEN` and `$env:API` instead.
For the commands below in PowerShell, use `curl.exe` and substitute `$env:API` / `$env:TOKEN` for `$API` / `$TOKEN`.

### Health and public configuration

```sh
curl "$API/health"
curl "$API/health/ready"
curl "$API/v1/config"
```

### Create/list a chat

```sh
curl -X POST "$API/v1/chats" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{}'

curl "$API/v1/chats?limit=20" -H "Authorization: Bearer $TOKEN"
```

### List messages and send a message

Replace `<CHAT_ID>` with the created UUID. Generate one client message UUID and reuse that same ID when retrying the request.

```sh
curl "$API/v1/chats/<CHAT_ID>/messages?limit=20" \
  -H "Authorization: Bearer $TOKEN"

curl -X POST "$API/v1/chats/<CHAT_ID>/messages" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-App-Version: 1.0.0" \
  -H "Content-Type: application/json" \
  -d '{"content":"What are my recent expenses?","client_message_id":"11111111-1111-4111-8111-111111111111"}'
```

### Feedback and delete a chat

Replace `<ASSISTANT_MESSAGE_ID>` with the assistant message UUID.

```sh
curl -X POST "$API/v1/messages/<ASSISTANT_MESSAGE_ID>/feedback" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"rating":1,"comment":"Helpful"}'

curl -X DELETE "$API/v1/chats/<CHAT_ID>" -H "Authorization: Bearer $TOKEN"
```

### Error codes

| HTTP | Code | Meaning |
|---|---|---|
| 401 | `unauthorized` | Missing, invalid, or expired app JWT |
| 404 | `not_found` | Resource missing or belongs to another user |
| 422 | `validation_error` | Invalid request, message, cursor, or tool input |
| 426 | `app_update_required` | Client version is below `MIN_APP_VERSION` |
| 429 | `rate_limited` | Hourly/daily message limit; includes `Retry-After` |
| 429 | `request_in_progress` | Another response for this user is being generated |
| 502 | `llm_unavailable` | Provider or upstream service unavailable |
| 503 | `chatbot_disabled` | Feature disabled by configuration |
| 503 | `service_busy` | LLM capacity wait or provider rate limit |
| 504 | `llm_timeout` | Provider timed out after retry |

All errors use `{"error":{"code":"...","message":"...","request_id":"..."}}`.

## Add or replace a data tool

1. Replace the explicit placeholder identifiers and SQL in `app/services/tools/definitions.py` only after confirming the real schema.
2. Keep SQL text fixed and parameterized. Never accept table names, column names, or SQL from model arguments.
3. Add a Pydantic argument model and a fixed tool handler; register it in `build_tool_registry`.
4. For private rows, use `ToolContext.user_id`, supplied by authenticated server code—not a model argument. Cast it with `database_user_id` according to `USER_ID_TYPE`.
5. Add required soft-delete/status filters and select only reviewed, minimum necessary columns.
6. Add tests for argument rejection, ownership isolation, read-only behavior, and query row/time limits.

The current placeholder SQL refers only to names prefixed with `PLACEHOLDER_`. Until replaced, its database calls are expected to fail safely rather than read actual app data.

## PostgreSQL read-only app role

Create a dedicated login role, then grant access only to the exact schema objects used by the tools. Replace the database, schema, and object names below with verified values:

```sql
CREATE ROLE chatbot_app_data_ro LOGIN PASSWORD 'use-a-unique-secret';
GRANT CONNECT ON DATABASE your_app_database TO chatbot_app_data_ro;
\c your_app_database
GRANT USAGE ON SCHEMA public TO chatbot_app_data_ro;
GRANT SELECT ON TABLE public.approved_read_only_view TO chatbot_app_data_ro;
```

Prefer reviewed views that expose only non-sensitive fields over granting access to full application tables. Do not grant `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, ownership, or superuser privileges.

## Docker Compose (optional)

The local workflow above does not require Docker. For a containerized run, configure `CHATBOT_DB_PASSWORD` and `APP_DATA_DATABASE_URL_DOCKER` in `.env`. The API container reaches a PostgreSQL server on the Windows host through `host.docker.internal`; for another machine, use its reachable LAN address and allow the database port only from trusted sources.

```sh
docker compose up --build
```

Compose publishes the API on port `9898` by default and stores chatbot database files in the named `chatbot_postgres_data` volume.

## Integration notes for the React Native developer

- Send the existing app JWT as `Authorization: Bearer <token>`; this API has no login or registration.
- Send a stable UUID `client_message_id` for each user message. On network timeout, retry with the **same** ID to avoid duplicate user messages and reuse an existing assistant reply.
- Include `X-App-Version`; clients below `MIN_APP_VERSION` receive `426 app_update_required`.
- Use `GET /v1/config` to read enablement, minimum app version, message length, and rate limits.
- Chat list and message list endpoints accept `limit` (default 20, max 50) and opaque `cursor`; chats are newest-first and messages oldest-first.
- For an Android emulator, the host API is commonly `http://10.0.2.2:9898`; iOS simulator commonly uses `http://localhost:9898`. A physical phone must use the computer's LAN IP (for example `http://192.168.x.y:9898`), with Uvicorn bound to `0.0.0.0` and the firewall allowing the API port.
- Native React Native does not normally enforce browser CORS. React Native Web does; configure its development origin in `CORS_ORIGINS`.

## Operational limitations

- The in-flight lock and LLM semaphore are per process. Multiple Uvicorn workers/replicas can admit concurrent requests for the same user; use a shared lock/rate-limit backend before scaling out.
- Rate limiting counts chatbot user messages from the chatbot database.
- This version does not stream responses. Tool SQL is placeholder-only until the app schema is supplied and reviewed.
