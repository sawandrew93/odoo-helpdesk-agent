# tests/test_kb_search.py
import pytest
from app.kb.models import KBEntry, KBMatch
from app.kb.embeddings import embed_text, cosine_similarity


def test_embedding_generation():
    text = "How to reset password"
    embedding = embed_text(text)
    assert isinstance(embedding, list)
    assert len(embedding) == 384  # all-MiniLM-L6-v2 dimension
    assert all(isinstance(x, float) for x in embedding)


def test_cosine_similarity():
    a = embed_text("password reset email not received")
    b = embed_text("user cannot receive password reset email")
    c = embed_text("invoice payment failed")
    
    sim_ab = cosine_similarity(a, b)
    sim_ac = cosine_similarity(a, c)
    
    # Related texts should have higher similarity
    assert sim_ab > sim_ac
    assert 0 <= sim_ab <= 1
    assert 0 <= sim_ac <= 1


def test_kb_entry_full_text():
    entry = KBEntry(
        id="KB-001",
        title="Password reset email not received",
        problem="User reports no reset email after 10 minutes",
        solution="1. Check spam folder 2. Verify email domain 3. Resend link",
        category="account_access",
        tags=["email", "password", "reset"],
    )
    full = entry.full_text
    assert "Password reset email not received" in full
    assert "spam folder" in full
    assert "email" in full


def test_kb_match_to_dict():
    entry = KBEntry(
        id="KB-001",
        title="Test",
        problem="Problem",
        solution="Solution",
    )
    match = KBMatch(entry=entry, score=0.85)
    d = match.to_dict()
    assert d["entry"]["id"] == "KB-001"
    assert d["score"] == 0.85