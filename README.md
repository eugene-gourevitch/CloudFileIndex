# CloudFileIndex

A cloud-based Smart Search Index Service that indexes files from **multiple computers**, **local storage**, **OneDrive**, **Google Drive**, and **iDrive** with AI-powered metadata extraction for natural language search.

## Features

- **Natural Language Search**: "Find invoices from Acme Corp last quarter"
- **AI Metadata Extraction**: Automatically detects document type, projects, people, companies, dates, amounts
- **Semantic Search**: Find conceptually similar documents using vector embeddings
- **Multi-Source Support**:
  - Local Windows/Mac/Linux filesystems
  - Microsoft OneDrive
  - Google Drive
  - iDrive (S3-compatible)
- **Multi-Device**: Index files from multiple computers
- **Real-time Sync**: File watcher for automatic updates
- **Incremental Sync**: Only process changed files

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Cloud Backend                           │
├─────────────────────────────────────────────────────────────────┤
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │   FastAPI    │  │   Celery     │  │   PostgreSQL +       │  │
│  │   Backend    │◄─┤   Workers    │──┤   pgvector           │  │
│  │   (Search)   │  │  (Indexing)  │  │   (Vector Search)    │  │
│  └──────┬───────┘  └──────┬───────┘  └──────────────────────┘  │
│         │                 │                                     │
│         │          ┌──────┴───────┐                            │
│         │          │    Redis     │                            │
│         │          │   (Queue)    │                            │
│         │          └──────────────┘                            │
│         │                                                       │
│  ┌──────┴───────────────────────────────────────────────────┐  │
│  │                    Claude AI API                          │  │
│  │            (Content Analysis & Classification)            │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
                              ▲
                              │ HTTPS
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Data Sources                               │
├──────────────┬──────────────┬──────────────┬───────────────────┤
│   Windows    │   OneDrive   │ Google Drive │      iDrive       │
│   Client     │   OAuth      │    OAuth     │   S3 API          │
├──────────────┼──────────────┴──────────────┴───────────────────┤
│   Mac/Linux  │                                                  │
│   Client     │                                                  │
└──────────────┴──────────────────────────────────────────────────┘
```

## Quick Start

### 1. Deploy the Cloud Backend

**Option A: Docker Compose (Local/Self-hosted)**

```bash
cd CloudFileIndex
cp .env.example .env
# Edit .env with your ANTHROPIC_API_KEY

docker-compose up -d
# API available at http://localhost:8000
```

**Option B: Cloud Deployment (Railway/Render/Fly.io)**

```bash
# Railway
railway up

# Or push to GitHub and connect to Render/Fly.io
```

### 2. Set Up the Desktop Client

```bash
cd client
pip install -r requirements.txt

# Configure (login, register device)
python -m cli setup

# Add folders to watch
python -m cli add "C:\Users\YourName\Documents" --sync
python -m cli add "D:\Projects" --sync

# Start sync daemon (system tray)
python -m cli watch
```

### 3. Connect Cloud Storage

Open http://localhost:8000/docs and use:
- `/api/v1/sources/oauth/onedrive/start` - Connect OneDrive
- `/api/v1/sources/oauth/gdrive/start` - Connect Google Drive
- `/api/v1/sources/idrive` - Add iDrive credentials

### 4. Search Your Files

```bash
# Natural language search
curl "http://localhost:8000/api/v1/search?q=invoices%20from%20last%20month"

# Filtered search
curl "http://localhost:8000/api/v1/search?q=contract&document_type=legal&client=Acme"
```

## API Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /api/v1/search` | Full-text search with filters |
| `GET /api/v1/search/semantic` | AI semantic similarity search |
| `GET /api/v1/sources` | List storage sources |
| `POST /api/v1/sources` | Add local source |
| `POST /api/v1/files/batch` | Upload file metadata |

## Client Commands

```bash
python -m cli setup              # Initial setup
python -m cli add /path --sync   # Add folder
python -m cli sync               # Manual sync
python -m cli watch              # Start daemon
python -m cli status             # Check status
```

## AI Analysis Fields

| Field | Example |
|-------|---------|
| `document_type` | invoice, contract, report |
| `summary` | "Q4 expense report for engineering" |
| `project_name` | "Website Redesign" |
| `client_name` | "Acme Corporation" |
| `people` | ["John Smith", "Jane Doe"] |
| `companies` | ["Acme Corp", "TechCo"] |
| `dates` | ["2024-01-15", "Q4 2024"] |
| `amounts` | ["$5,000", "€10,000"] |

## Environment Variables

```bash
DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/db
REDIS_URL=redis://localhost:6379/0
ANTHROPIC_API_KEY=sk-ant-...
JWT_SECRET_KEY=your-secret

# Optional cloud storage
MICROSOFT_CLIENT_ID=...
GOOGLE_CLIENT_ID=...
IDRIVE_ACCESS_KEY=...
```

## License

MIT
