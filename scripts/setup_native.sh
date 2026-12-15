#!/usr/bin/env bash
# ===========================================
# Native Local Setup (No Docker)
# Run on HOST Ubuntu: chmod +x scripts/setup_native.sh && ./scripts/setup_native.sh
# ===========================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "🚀 Setting up Odoo Helpdesk Agent natively on Ubuntu..."

# 1. Check prerequisites
echo "📋 Checking prerequisites..."
command -v python3 >/dev/null 2>&1 || { echo "❌ Python3 not found"; exit 1; }
command -v psql >/dev/null 2>&1 || { echo "❌ PostgreSQL client not found. Run: sudo apt install postgresql-client"; exit 1; }
command -v qdrant >/dev/null 2>&1 || echo "⚠️  Qdrant not in PATH. Install from github.com/qdrant/qdrant/releases"
echo "✅ Prerequisites OK"

# 2. Create .env from example
if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
    echo "📝 Creating .env from .env.example..."
    cp "$PROJECT_ROOT/.env.example" "$PROJECT_ROOT/.env"
    echo "⚠️  Please edit .env with your actual values"
else
    echo "✅ .env already exists"
fi

# 3. Create secrets directory
mkdir -p "$PROJECT_ROOT/secrets"
echo "📁 Created secrets/ directory"

# 4. Check for Google Service Account key
if [[ ! -f "$PROJECT_ROOT/secrets/google-sa-key.json" ]]; then
    echo "⚠️  Google Service Account key not found at secrets/google-sa-key.json"
    echo "   Download from Google Cloud Console → IAM → Service Accounts → Keys"
    echo "   Share your Google Sheet with the service account email"
else
    echo "✅ Google Service Account key found"
fi

# 5. Setup PostgreSQL database
echo "🗄️  Setting up PostgreSQL..."
DB_NAME="odoo_agent"
DB_USER="postgres"

# Check if database exists
if psql -U "$DB_USER" -lqt | cut -d \| -f 1 | grep -qw "$DB_NAME"; then
    echo "✅ Database $DB_NAME exists"
else
    echo "📦 Creating database $DB_NAME..."
    createdb -U "$DB_USER" "$DB_NAME"
    # Enable pgvector
    psql -U "$DB_USER" -d "$DB_NAME" -c "CREATE EXTENSION IF NOT EXISTS vector;"
    echo "✅ Database created with pgvector"
fi

# 6. Run Alembic migrations (create tables)
echo "📊 Running database migrations..."
cd "$PROJECT_ROOT"
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/odoo_agent"
# Note: Using asyncpg requires async migrations. We'll use SQL directly for simplicity.
psql -U "$DB_USER" -d "$DB_NAME" -f "$PROJECT_ROOT/docker/init-pgvector.sql"
echo "✅ Tables created"

# 7. Start Qdrant in background (if not running)
echo "🔍 Checking Qdrant..."
if ! curl -s http://localhost:6333/health >/dev/null 2>&1; then
    echo "🚀 Starting Qdrant on localhost:6333..."
    nohup qdrant > /tmp/qdrant.log 2>&1 &
    sleep 3
    if curl -s http://localhost:6333/health >/dev/null 2>&1; then
        echo "✅ Qdrant started"
    else
        echo "⚠️  Qdrant may not have started. Check /tmp/qdrant.log"
        echo "   You can also run: qdrant &"
    fi
else
    echo "✅ Qdrant already running"
fi

# 8. Install Python dependencies
echo "📦 Installing Python dependencies..."
pip install --upgrade pip
pip install -r "$PROJECT_ROOT/requirements.txt"
echo "✅ Dependencies installed"

# 9. Download embedding model (first run caches it)
echo "🤖 Pre-loading embedding model..."
cd "$PROJECT_ROOT"
python3 -c "
from sentence_transformers import SentenceTransformer
model = SentenceTransformer('all-MiniLM-L6-v2')
model.encode(['warmup'])
print('✅ Embedding model cached')
"

echo ""
echo "✅ Native setup complete!"
echo ""
echo "📖 Next steps:"
echo "   1. Edit .env with your credentials:"
echo "      - ODOO_URL, ODOO_DB, ODOO_USERNAME, ODOO_API_KEY"
echo "      - GOOGLE_SHEETS_URL"
echo "      - DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/odoo_agent"
echo "      - QDRANT_URL=http://localhost:6333"
echo "      - VECTOR_BACKEND=qdrant"
echo "   2. Add Google Service Account key to secrets/google-sa-key.json"
echo "   3. Create Google Sheet with KB columns (see README.md)"
echo "   4. Run KB sync: python -m jobs.kb_sync"
echo "   5. Start API: uvicorn app.main:app --reload --port 8000"
echo "   6. Test webhook: curl -X POST http://localhost:8000/webhook/ticket -H 'Content-Type: application/json' -d '{\"id\": 123}'"
echo ""
echo "📚 API docs will be at: http://localhost:8000/docs"
echo ""
echo "🔧 To run jobs manually:"
echo "   python -m jobs.kb_sync        # Sync KB from Google Sheets"
echo "   python -m jobs.drift_check    # Check drift on closed tickets"