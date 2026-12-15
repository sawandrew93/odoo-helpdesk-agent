#!/usr/bin/env bash
# ===========================================
# Local Development Setup Script
# Run: chmod +x scripts/setup_local.sh && ./scripts/setup_local.sh
# ===========================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "🚀 Setting up Odoo Helpdesk Agent locally..."

# 1. Check prerequisites
echo "📋 Checking prerequisites..."
command -v docker >/dev/null 2>&1 || { echo "❌ Docker not found. Install Docker first."; exit 1; }
command -v docker compose >/dev/null 2>&1 || { echo "❌ Docker Compose not found."; exit 1; }
echo "✅ Docker and Docker Compose found"

# 2. Create .env from example
if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
    echo "📝 Creating .env from .env.example..."
    cp "$PROJECT_ROOT/.env.example" "$PROJECT_ROOT/.env"
    echo "⚠️  Please edit .env with your actual values (Odoo URL, API key, Google Sheets URL, etc.)"
else
    echo "✅ .env already exists"
fi

# 3. Create secrets directory
mkdir -p "$PROJECT_ROOT/secrets"
echo "📁 Created secrets/ directory"

# 4. Check for Google Service Account key
if [[ ! -f "$PROJECT_ROOT/secrets/google-sa-key.json" ]]; then
    echo "⚠️  Google Service Account key not found at secrets/google-sa-key.json"
    echo "   1. Go to Google Cloud Console → IAM → Service Accounts"
    echo "   2. Create service account → Keys → Add Key → JSON"
    echo "   3. Save as secrets/google-sa-key.json"
    echo "   4. Share your Google Sheet with the service account email"
else
    echo "✅ Google Service Account key found"
fi

# 5. Start Docker services
echo "🐳 Starting Docker services (PostgreSQL + Qdrant)..."
cd "$PROJECT_ROOT/docker"
docker compose up -d postgres qdrant

# 6. Wait for PostgreSQL to be ready
echo "⏳ Waiting for PostgreSQL..."
for i in {1..30}; do
    if docker compose exec -T postgres pg_isready -U postgres >/dev/null 2>&1; then
        echo "✅ PostgreSQL ready"
        break
    fi
    sleep 1
done

# 7. Wait for Qdrant
echo "⏳ Waiting for Qdrant..."
for i in {1..15}; do
    if curl -s http://localhost:6333/health >/dev/null 2>&1; then
        echo "✅ Qdrant ready"
        break
    fi
    sleep 1
done

# 8. Run KB sync (optional, but good to verify)
echo ""
echo "📚 To sync KB from Google Sheets, run:"
echo "   cd $PROJECT_ROOT/docker && docker compose --profile jobs run --rm kb-sync"
echo ""
echo "🔍 To run drift check:"
echo "   cd $PROJECT_ROOT/docker && docker compose --profile jobs run --rm drift-check"
echo ""

# 9. Start API in background (or run manually)
echo "🌐 To start the API server:"
echo "   cd $PROJECT_ROOT/docker && docker compose up api"
echo ""
echo "   Or for local development without Docker (after pip install -r requirements.txt):"
echo "   cd $PROJECT_ROOT && uvicorn app.main:app --reload --port 8000"
echo ""

echo "✅ Local setup complete!"
echo ""
echo "📖 Next steps:"
echo "   1. Edit .env with your credentials"
echo "   2. Add Google Service Account key to secrets/google-sa-key.json"
echo "   3. Create Google Sheet with KB columns (see README.md)"
echo "   4. Run KB sync: docker compose --profile jobs run --rm kb-sync"
echo "   5. Start API: docker compose up api"
echo "   6. Test webhook: curl -X POST http://localhost:8000/webhook/ticket -H 'Content-Type: application/json' -d '{\"id\": 123}'"
echo ""
echo "📚 API docs will be at: http://localhost:8000/docs"