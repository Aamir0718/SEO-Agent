# AAMIR — Development Startup Script
# Run: .\start-dev.ps1

Write-Host "
╔══════════════════════════════════════════╗
║   AAMIR — Autonomous AI SEO Operator     ║
║   Starting development environment...   ║
╚══════════════════════════════════════════╝
" -ForegroundColor Cyan

# Check for .env
if (-not (Test-Path "backend\.env")) {
    Write-Host "[!] backend\.env not found. Copying from .env.example..." -ForegroundColor Yellow
    Copy-Item "backend\.env.example" "backend\.env"
    Write-Host "[!] Edit backend\.env and add your ANTHROPIC_API_KEY before continuing." -ForegroundColor Red
    Write-Host "    Press Enter after editing..." -ForegroundColor Yellow
    Read-Host
}

# Start Docker services (DB + Redis + Qdrant only for local dev)
Write-Host "[1/4] Starting databases..." -ForegroundColor Green
docker compose up -d postgres redis qdrant

Write-Host "      Waiting for databases to be ready..."
Start-Sleep -Seconds 5

# Start backend
Write-Host "[2/4] Starting FastAPI backend..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\backend'; pip install -r requirements.txt -q; uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload" -WindowStyle Normal

Start-Sleep -Seconds 3

# Start Celery worker
Write-Host "[3/4] Starting Celery worker..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\backend'; celery -A app.workers.celery_app worker --loglevel=info --concurrency=2" -WindowStyle Minimized

# Start frontend
Write-Host "[4/4] Starting Next.js frontend..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\aamir-ui'; npm run dev" -WindowStyle Normal

Write-Host "
╔══════════════════════════════════════════╗
║   AAMIR is starting up!                  ║
║                                          ║
║   Frontend:  http://localhost:3000       ║
║   Backend:   http://localhost:8000       ║
║   API Docs:  http://localhost:8000/docs  ║
║   Flower:    http://localhost:5555       ║
╚══════════════════════════════════════════╝
" -ForegroundColor Cyan
