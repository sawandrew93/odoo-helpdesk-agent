#!/usr/bin/env bash
# ===========================================
# Start Local Services (Qdrant + API)
# Run on HOST Ubuntu after setup_native.sh
# ===========================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "🚀 Starting local services..."

# 1. Start Qdrant
echo "🔍 Starting Qdrant..."
if ! curl -s http://localhost:6333/health >/dev/null 2>&1; then
    nohup qdrant > /tmp/qdrant.log 2>&1 &
    sleep 2
    if curl -s http://localhost:6333/health >/dev/null 2>&1; then
        echo "✅ Qdrant started on http://localhost:6333"
    else
        echo "❌ Qdrant failed to start. Check /tmp/qdrant.log"
        exit 1
    fi
else
    echo "✅ Qdrant already running"
fi

# 2. Start FastAPI with uvicorn
echo "🌐 Starting FastAPI on http://localhost:8000..."
cd "$PROJECT_ROOT"
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/odoo_agent"
export QDRANT_URL="http://localhost:6333"
export VECTOR_BACKEND="qdrant"
export ENVIRONMENT="local"

# Run with reload for development
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000