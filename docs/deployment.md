# AgriVibe Deployment Guide (AWS EC2)

This guide is about deploying Agrivibe from scratch on one EC2 server.
Follow the steps in order. Each step says what to do and how to check it worked.

> Items in `<angle brackets>` are values you fill in yourself (your IP, your repo URL, your keys).
> Never commit real keys to the repository.

---

## 1. What gets deployed

Three containers run on one EC2 server, started by `compose.yaml`:

| Service | Port | Public? | Job |
| --- | --- | --- | --- |
| `frontend` (Gradio) | 7860 | **Yes** | The farmer's chat page |
| `backend` (FastAPI + agents) | 8000 | No, Compose network only | Orchestrator, 4 specialists, `/chat` |
| `fieldsat` (MCP server) | 8001 | No, Compose network only | Live weather and satellite data |

External services the backend uses: OpenAI, Pinecone, Langfuse. FieldSat uses Copernicus and Open-Meteo.

```
Farmer -> EC2:7860 (frontend) -> backend:8000 -> fieldsat:8001
                                       |-> Pinecone / OpenAI / Langfuse
```

Only port 7860 is open to the internet. The other two services talk to each other inside Docker.

---

## 2. Accounts and keys

| Key | Used by |
| --- | --- |
| `OPENAI_API_KEY` | backend |
| `PINECONE_API_KEY` | backend |
| `COPERNICUS_CLIENT_ID`, `COPERNICUS_CLIENT_SECRET` | fieldsat |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | backend |

Cost control:

1. Set a **monthly spending limit** on the OpenAI key (OpenAI platform, Billing, Limits).
2. Create an **AWS Budget alert** (Billing, Budgets) with an email alert, for example at 80% of your limit.

---

## 3. Create the EC2 server

1. In the AWS console, open **EC2 -> Launch instance**.
2. Settings:
   - Name: `agrivibe`
   - AMI: **Ubuntu 24.04 LTS**
   - Instance type: `<t3.medium or larger>` (2 vCPU, 4 GB RAM is a safe minimum for three containers)
   - Key pair: create or choose one, and keep the `.pem` file safe
   - Storage: at least 20 GB
3. **Security group** (the firewall). Add only these inbound rules:

   | Type | Port | Source |
   | --- | --- | --- |
   | SSH | 22 | **My IP only** |
   | Custom TCP | 7860 | `0.0.0.0/0` (frontend) |

   Do **not** open 8000, 8001 or any database port. Outbound stays open (the server needs to call OpenAI, Pinecone, etc.).
4. Launch the instance and copy its **public IPv4 address**.

Check: `ssh -i <key>.pem ubuntu@<EC2_PUBLIC_IP>` logs user in.

---

## 4. Install Docker on the server

Run on the server:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

Log out and log in again, then check:

```bash
docker --version
docker compose version
```

Both commands must print a version.

---

## 5. Get the code

```bash
git clone <your-fork-url> agrivibes
cd agrivibes
git checkout main
```

Make sure you are on `main` with all pull requests merged.

---

## 6. Create the `.env` file (secrets)

Secrets live only in a `.env` file on the server. It is never committed and never baked into an image.

```bash
cp .env.example .env
nano .env
```

Fill in the values:

```dotenv
# Required keys
OPENAI_API_KEY=<your key>
PINECONE_API_KEY=<your key>
COPERNICUS_CLIENT_ID=<your id>
COPERNICUS_CLIENT_SECRET=<your secret>
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com

# Production settings
LANGFUSE_ENVIRONMENT=production

# Case 2 settings (defaults shown)
SPECIALIST_TIMEOUT_S=20
TOOL_CACHE_TTL_S=60

# Frontend (must match the full-stack backend you deploy)
AGRIVIBE_BACKEND_MODE=lesson2
AGRIVIBE_TIMEOUT=180
```

Notes:

- `LANGFUSE_ENVIRONMENT=production` separates deployed traces from your laptop traces.
- `SPECIALIST_TIMEOUT_S` must be greater than 0 and `TOOL_CACHE_TTL_S` must be 0 or more. Invalid values stop the backend at startup with a clear error.
- `AGRIVIBE_TIMEOUT=180` lets the frontend wait up to 3 minutes, because a decision question can take about two minutes.
- Keep the backend on a **single worker**. Memory and conversations are stored in process memory and are lost on restart.
- Use `AGRIVIBE_BACKEND_MODE=lesson2` with this backend (it requires `user_id` and has no saved-conversation list). Only change it if you deployed the full-stack backend.

Protect the file:

```bash
chmod 600 .env
```

---

## 7. Production settings checklist

Check these before starting:

- [ ] No auto-reload. The backend container must run `fastapi run` (or uvicorn without `--reload`), **not** `fastapi dev`.
- [ ] FieldSat runs in **live mode** (no `--demo` flag), because this is the real deployment.
- [ ] `LANGFUSE_ENVIRONMENT=production`.
- [ ] Only the frontend has a `ports:` entry in `compose.yaml`. Backend and FieldSat use `expose:` or no mapping.
- [ ] If you put a reverse proxy or load balancer in front, its timeout is **at least 180 seconds**.
- [ ] `.env` is listed in `.gitignore`.

---

## 8. Start the stack

```bash
docker compose up -d --build
```

The first build takes a few minutes. Then check:

```bash
docker compose ps
```

All three services should show `running` (or `healthy`).

Look at the logs if something is wrong:

```bash
docker compose logs backend --tail 50
docker compose logs fieldsat --tail 50
docker compose logs frontend --tail 50
```

Healthy backend log lines include:

```
FieldSat tools: list_fields, get_satellite_analysis, get_weather_context
```

If FieldSat is not reachable, the backend refuses to start. This is by design. Start or fix FieldSat first.

---

## 9. Load the documents

FieldOracle needs documents before it can answer knowledge questions. The backend is not public, so run the upload **from inside the server** using the backend container's network:

```bash
docker compose exec backend sh -c '
for f in \
  "paddy_cultivation_guide.pdf cultivation_guide" \
  "fertiliser_subsidy_circular_2026.pdf policy" \
  "minneriya_field_records_2026.pdf farm_record"; do
  set -- $f
  curl -s -X POST localhost:8000/documents -F "file=@samples/$1" -F "category=$2"
  echo
done'
```

If `curl` is missing in the container, install it in the image or run the upload from the host with a temporary `docker compose exec` that has curl.

Check: each call returns JSON with `doc_id`, `pages` and `chunks`. Uploading the same PDF twice does not create duplicates (the chunk IDs are stable).

---

## 10. Verify the deployment

1. Open `http://<EC2_PUBLIC_IP>:7860` in a browser. The chat page loads.
2. Ask a field-state question: `Is my Minneriya paddy field stressed?`
   - You should see "Worked with 2 agents" (Farm Context and Weather).
3. Ask a knowledge question: `When do the 2026 fertiliser subsidy claims close?`
   - You should see a cited answer.
4. Ask a decision question: `Should I spray fungicide on my Minneriya field this week?`
   - All specialists run, the Advisory Agent answers last. This can take up to two minutes.
5. Open Langfuse and filter by **environment = production**. You should see a trace for each question.
6. Security check from your own laptop (not the server):
   - `http://<EC2_PUBLIC_IP>:7860` works.
   - `http://<EC2_PUBLIC_IP>:8000` and `:8001` do **not** respond (time out).

---

## 11. Check Case 2 behaviour on the server

Case 2 adds time limits, a `missing` list and a tool cache. A quick manual check:

| Test | How | Expected |
| --- | --- | --- |
| Cache | Ask the same weather question twice | Second answer is faster; logs show `tool cache hit` |
| Different field | Ask the weather for another field | Not served from cache |
| Failed tool | Stop FieldSat: `docker compose stop fieldsat`, then ask a question | No crash; `missing` names the affected specialist; the answer says that information is unavailable |
| Restore | `docker compose start fieldsat` | Chat works again (restart backend if it was started while FieldSat was down) |

Check cache hits in the logs:

```bash
docker compose logs backend | grep "tool cache hit"
```

Note: the slow-field test (`SL-PADDY-SLOW`) only exists in FieldSat **demo mode**. Run it locally, not on the live server.

---

## 12. Everyday operations

| Task | Command |
| --- | --- |
| See status | `docker compose ps` |
| Follow logs | `docker compose logs -f backend` |
| Restart one service | `docker compose restart backend` |
| Deploy new code | `git pull && docker compose up -d --build` |
| Stop everything | `docker compose down` |

What happens when one service goes down:

- **FieldSat down:** weather and satellite specialists fail. The chat keeps working and the answer says which information is missing. After it comes back, restart the backend if it did not recover.
- **Backend down:** the frontend shows an offline message. Restart with `docker compose restart backend`.
- **Backend restart:** conversations and saved fields are lost (in-memory storage). Documents in Pinecone are not lost.

---

## 13. Troubleshooting

| Problem | Likely cause | Fix |
| --- | --- | --- |
| Backend exits at startup | Missing key, or FieldSat not reachable | Read `docker compose logs backend`; check `.env` and that `fieldsat` is running |
| Settings error at startup | `SPECIALIST_TIMEOUT_S` is 0 or `TOOL_CACHE_TTL_S` is negative | Fix the value in `.env` |
| Page does not open | Security group missing port 7860 | Add the inbound rule |
| Long question fails after about 60 s | A proxy timeout is too short | Set the timeout to 180 s or more |
| "missing user_id" style error | Frontend mode does not match backend | Set `AGRIVIBE_BACKEND_MODE=lesson2` |
| No traces in Langfuse | Wrong keys or base URL | Check the `LANGFUSE_*` values and the environment filter |
| Knowledge answers say "not covered" | Documents were not uploaded | Repeat step 9 |

---

## 14. Tear down after assessment

Do this when the viva is finished, to stop all cost:

1. `docker compose down` on the server.
2. In the AWS console: **EC2 -> Instances -> Terminate** the instance.
3. Release any Elastic IP and delete unused volumes.
4. Delete or rotate the OpenAI, Pinecone, Copernicus and Langfuse keys.
5. Confirm in AWS Billing that no resources are still running.
