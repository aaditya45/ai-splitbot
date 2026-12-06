# Manual changes required before production

Complete this checklist before pointing the chatbot at real data or releasing the mobile integration.

## Secrets and environment

- [ ] Review and set every local `.env` value: `APP_ENV`, `APP_NAME`, `BOT_ROLE`, `LOG_LEVEL`, `CORS_ORIGINS`, `DATABASE_URL`, `APP_DATA_DATABASE_URL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_MAX_CONCURRENT_REQUESTS`, `MAX_TOOL_ITERATIONS`, `TOOL_QUERY_TIMEOUT_MS`, `TOOL_MAX_ROWS`, `MAX_MESSAGE_CHARS`, `MAX_HISTORY_MESSAGES`, `RATE_LIMIT_PER_HOUR`, `RATE_LIMIT_PER_DAY`, `JWT_ALGORITHM`, `JWT_SECRET`, `JWT_PUBLIC_KEY`, `JWKS_URL`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_USER_ID_CLAIM`, `USER_ID_TYPE`, `MIN_APP_VERSION`, and `CHATBOT_ENABLED`. Set the applicable optional Docker/test variables (`CHATBOT_DB_PASSWORD`, `CHATBOT_DB_PORT`, `API_PORT`, `APP_DATA_DATABASE_URL_DOCKER`, `TEST_DATABASE_URL`) when using those workflows. Never commit `.env`.
- [ ] Keep `.env.example` free of credentials. Its database passwords, API key, model name, and JWT secret are examples only.
- [ ] Rotate any Groq API key that has been exposed in source, chat, logs, or shared files. Store the replacement only in local secrets/environment.
- [ ] Set `APP_NAME` and `BOT_ROLE` in `.env` to the product-approved values.
- [ ] Set `CORS_ORIGINS` to `[]` for native-only clients or a JSON list of actual origins for React Native Web.
- [ ] If using Compose, set `CHATBOT_DB_PASSWORD` and `APP_DATA_DATABASE_URL_DOCKER`; use `host.docker.internal` for an app database on the Windows host, or a reachable trusted LAN endpoint for a separate machine.

## App schema and tools

- [ ] Confirm remaining schema constraints and business rules, including primary/unique keys, soft-delete/status semantics, currency handling, and any public help/FAQ source.
- [ ] In `app/services/tools/definitions.py`, replace or remove the remaining public-content `PLACEHOLDER_*` identifiers. Do not add inferred tables or fields.
- [ ] Add further tools only for approved questions. Define Pydantic args and fixed SQL; never accept model-authored SQL or model-controlled user IDs.
- [ ] In `app/services/tools/definitions.py`, add all real soft-delete and status filters to every applicable query.
- [ ] Review selected output fields for passwords, tokens, emails, phone numbers, financial secrets, and other sensitive values. Return only the minimum fields required to answer approved questions.
- [ ] Review full-text search targets and ensure they contain only public, approved text. Keep parameterized `websearch_to_tsquery` and server-enforced limits/timeouts.
- [ ] Keep the JWT subject as the email string for the current recent-expenses tool and resolve it through the confirmed-unique `users.email` column. Never cast the email to the bigint `users.user_id`.

## Database permissions

- [ ] Create a dedicated read-only PostgreSQL role for `APP_DATA_DATABASE_URL`; use the SQL example in `README.md`.
- [ ] Grant `SELECT` only on the approved views/tables used by the final tools. Do not use the chatbot database role or a superuser for app-data access.
- [ ] Verify in PostgreSQL that the app-data role cannot insert, update, delete, truncate, create objects, or access unapproved tables.

## Authentication and provider

- [ ] Verify `JWT_USER_ID_CLAIM`, `USER_ID_TYPE`, `JWT_ALGORITHM`, issuer, audience, expiration, and signing key against a real token from the existing mobile app. Do not paste the token into logs or source.
- [ ] If using RS256/JWKS, verify that the configured public key or JWKS endpoint is reachable and rotates as expected.
- [ ] Confirm the selected Groq model is currently available to the account and supports the tool/function-calling format used by the provider.
- [ ] Confirm Groq account quotas and rate limits match expected traffic; tune `LLM_MAX_CONCURRENT_REQUESTS`, retry behavior, and output token limits.
- [ ] Confirm `BOT_ROLE`, English-only behavior, refusal behavior, and safe no-result responses with product owners.

## Mobile/network and operations

- [ ] Configure the React Native base URL for each target: Android emulator, iOS simulator, and physical-device LAN address. Keep the API bound to `0.0.0.0` only on trusted development networks and configure host firewall rules.
- [ ] Confirm app versions send `X-App-Version`, and implement same-`client_message_id` retries after network timeouts.
- [ ] Choose final rate limits and `MIN_APP_VERSION`; verify error handling for `429`, `426`, `502`, `503`, and `504`.
- [ ] Document that the in-process user lock and LLM semaphore do not coordinate across multiple workers or replicas. Add a shared coordination mechanism before scaling horizontally.
- [ ] Create a disposable PostgreSQL database ending in `_test`, set `TEST_DATABASE_URL`, and run the complete integration suite before release.
