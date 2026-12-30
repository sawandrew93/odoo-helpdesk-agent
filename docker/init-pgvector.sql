-- Initialize pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Create KB entries table with vector column
-- EMBEDDING_DIM: 1024 for bge-m3:latest, 768 for nomic-embed-text:latest
-- Change the vector dimension below to match your EMBEDDING_MODEL
CREATE TABLE IF NOT EXISTS kb_entries (
    id VARCHAR(64) PRIMARY KEY,
    title TEXT NOT NULL,
    problem TEXT NOT NULL,
    solution TEXT NOT NULL,
    category VARCHAR(128),
    tags TEXT[],
    assigned_team VARCHAR(128),
    assigned_user VARCHAR(256),
    status VARCHAR(32) DEFAULT 'active',
    source_url TEXT,
    source_row_id INTEGER,
    embedding vector(1024),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Index for vector similarity search (HNSW)
CREATE INDEX IF NOT EXISTS kb_entries_embedding_idx 
ON kb_entries USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);

-- Index for category filtering
CREATE INDEX IF NOT EXISTS kb_entries_category_idx ON kb_entries(category);
CREATE INDEX IF NOT EXISTS kb_entries_status_idx ON kb_entries(status);

-- Table for drift detection suggestions
CREATE TABLE IF NOT EXISTS kb_suggestions (
    id BIGSERIAL PRIMARY KEY,
    ticket_id INTEGER NOT NULL,
    ticket_title TEXT,
    ai_log_note TEXT,
    human_reply TEXT,
    drift_summary TEXT,
    suggested_kb_entry JSONB,
    status VARCHAR(32) DEFAULT 'pending',  -- pending, approved, rejected, applied
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    reviewed_at TIMESTAMP WITH TIME ZONE,
    reviewed_by VARCHAR(256)
);

CREATE INDEX IF NOT EXISTS kb_suggestions_status_idx ON kb_suggestions(status);
CREATE INDEX IF NOT EXISTS kb_suggestions_ticket_idx ON kb_suggestions(ticket_id);

-- Table for processed ticket tracking (idempotency)
CREATE TABLE IF NOT EXISTS processed_tickets (
    ticket_id INTEGER PRIMARY KEY,
    odoo_ticket_key VARCHAR(64),
    processed_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    kb_matches JSONB,
    log_note_added BOOLEAN DEFAULT FALSE,
    assigned_to VARCHAR(256),
    drift_checked BOOLEAN DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS processed_tickets_odoo_key_idx ON processed_tickets(odoo_ticket_key);