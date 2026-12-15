#!/usr/bin/env bash
# ===========================================
# Huawei Cloud FunctionGraph Deployment Helper
# This script prepares deployment packages for Huawei FunctionGraph
# ===========================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
BUILD_DIR="$PROJECT_ROOT/build_huawei"

echo "📦 Preparing Huawei FunctionGraph deployment packages..."

# Clean and create build directory
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/api" "$BUILD_DIR/kb_sync" "$BUILD_DIR/drift_check"

# 1. Install dependencies into build dir
echo "📥 Installing dependencies..."
cd "$PROJECT_ROOT"
pip install --target "$BUILD_DIR/api" -r requirements.txt --no-cache-dir
cp -r "$BUILD_DIR/api" "$BUILD_DIR/kb_sync"
cp -r "$BUILD_DIR/api" "$BUILD_DIR/drift_check"

# 2. Copy source code
echo "📋 Copying source code..."
cp -r "$PROJECT_ROOT/app" "$BUILD_DIR/api/"
cp -r "$PROJECT_ROOT/jobs" "$BUILD_DIR/api/"
cp "$PROJECT_ROOT/.env.example" "$BUILD_DIR/api/.env.example"

cp -r "$PROJECT_ROOT/app" "$BUILD_DIR/kb_sync/"
cp -r "$PROJECT_ROOT/jobs" "$BUILD_DIR/kb_sync/"
cp "$PROJECT_ROOT/.env.example" "$BUILD_DIR/kb_sync/.env.example"

cp -r "$PROJECT_ROOT/app" "$BUILD_DIR/drift_check/"
cp -r "$PROJECT_ROOT/jobs" "$BUILD_DIR/drift_check/"
cp "$PROJECT_ROOT/.env.example" "$BUILD_DIR/drift_check/.env.example"

# 3. Create entry point files for FunctionGraph
cat > "$BUILD_DIR/api/main.py" << 'EOF'
# Huawei FunctionGraph entry point for API
# FunctionGraph expects: def handler(event, context):
from app.main import app
from mangum import Mangum

handler = Mangum(app)
EOF

cat > "$BUILD_DIR/kb_sync/main.py" << 'EOF'
# Huawei FunctionGraph entry point for KB Sync Job
# Trigger: Timer (Cron) - e.g., daily at 2 AM
from jobs.kb_sync import main as kb_sync_main

def handler(event, context):
    import asyncio
    return asyncio.run(kb_sync_main())
EOF

cat > "$BUILD_DIR/drift_check/main.py" << 'EOF'
# Huawei FunctionGraph entry point for Drift Check Job
# Trigger: Timer (Cron) - e.g., daily at 3 AM
from jobs.drift_check import main as drift_check_main

def handler(event, context):
    import asyncio
    return asyncio.run(drift_check_main())
EOF

# 4. Add mangum for ASGI adapter (FunctionGraph uses event/context)
echo "mangum==0.17.0" >> "$BUILD_DIR/api/requirements.txt"
pip install --target "$BUILD_DIR/api" mangum==0.17.0 --no-cache-dir

# 5. Create deployment ZIPs
echo "🗜️  Creating deployment ZIPs..."
cd "$BUILD_DIR"
zip -rq api.zip api/
zip -rq kb_sync.zip kb_sync/
zip -rq drift_check.zip drift_check/

echo ""
echo "✅ Deployment packages ready in $BUILD_DIR:"
echo "   - api.zip        → FunctionGraph HTTP function (webhook endpoint)"
echo "   - kb_sync.zip    → FunctionGraph Timer function (daily KB sync)"
echo "   - drift_check.zip → FunctionGraph Timer function (daily drift check)"
echo ""
echo "📋 Next steps for Huawei Cloud:"
echo "   1. Create RDS PostgreSQL instance with pgvector extension"
echo "   2. Deploy Qdrant on CCE (Kubernetes) or use pgvector-only mode"
echo "   3. Create FunctionGraph functions:"
echo "      - API: Runtime Python 3.10, Handler: main.handler, ZIP: api.zip"
echo "      - KB Sync: Runtime Python 3.10, Handler: main.handler, ZIP: kb_sync.zip, Trigger: Cron '0 2 * * *'"
echo "      - Drift Check: Runtime Python 3.10, Handler: main.handler, ZIP: drift_check.zip, Trigger: Cron '0 3 * * *'"
echo "   4. Set environment variables in FunctionGraph console (from .env)"
echo "   5. Configure VPC for RDS/Qdrant access"
echo "   6. Get API function URL → Set as Odoo webhook endpoint"
echo ""
echo "⚠️  Note: For production, use Huawei Secret Manager for credentials, not env vars"