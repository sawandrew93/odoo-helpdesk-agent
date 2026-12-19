#!/usr/bin/env python3
"""
Delete all KB entries from Neon database.
Usage: python scripts/delete_kb.py
"""
import os
import sys
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()
DB_URL = os.getenv("DATABASE_URL").replace("postgresql+asyncpg://", "postgresql+psycopg2://")
engine = create_engine(DB_URL)

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Delete all KB entries from Neon")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()

    if not args.yes:
        confirm = input("⚠️  This will DELETE all KB entries from Neon. Type 'DELETE' to confirm: ")
        if confirm != "DELETE":
            print("Aborted.")
            sys.exit(0)

    with engine.connect() as conn:
        result = conn.execute(text("SELECT count(*) FROM kb_entries"))
        count = result.fetchone()[0]
        print(f"Found {count} KB entries to delete.")

        conn.execute(text("TRUNCATE TABLE kb_entries"))
        conn.commit()

        result = conn.execute(text("SELECT count(*) FROM kb_entries"))
        remaining = result.fetchone()[0]
        print(f"✅ Deleted all KB entries. Remaining: {remaining}")

if __name__ == "__main__":
    main()
