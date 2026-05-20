# TCM-KG
sudo docker compose up

# Local development

Run **every** backend command from the `backend/` directory. RAG paths
(`./services/chat/data/...`) and other relative paths in
`shared/config.py` are resolved against that working directory.

```bash
cd backend
uv run chat-service     # chat   (port 5001)
uv run graph-service    # graph  (port 5000)
```

Do **not** `cd` into `backend/services/chat/` before running — the
data directory will fail to resolve and RAG will be disabled.

# setup 

## .env
1. deepseek api key

## .cloudflared (optional)
1. credential key
2. config.yml

# @load_tcm/dump
downloaded from https://drive.google.com/drive/folders/1e8oTpMxBRTXP9GdDLTPrAbTYhEmwvMSA?usp=drive_link

# @tcm_pdfs/
downloaded from https://drive.google.com/drive/folders/1H_eZ-bL4sbeSAIGgjO23R3nTg8FwTCIt?usp=sharing


# start for development

```bash
sudo docker compose up database mysql data-loader 
```

```bash
cd backend/
uv sync --package chat --package graph
uv run chat-service
uv run graph-service
```

```bash
cd frontend/
npm install --no-legacy-peer-deps
npm run dev
```
