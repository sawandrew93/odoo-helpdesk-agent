# tests/test_odoo_client.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.odoo_client import OdooClient, OdooTicket


@pytest.fixture
def mock_client():
    with patch("app.odoo_client.httpx.AsyncClient") as mock:
        client = OdooClient(url="https://test.odoo.com", db="test", username="user", api_key="key")
        client._client = AsyncMock()
        yield client


@pytest.mark.asyncio
async def test_authenticate_success(mock_client):
    mock_client._client.post.return_value.json.return_value = {"result": 42}
    mock_client._client.post.return_value.raise_for_status = lambda: None
    
    uid = await mock_client._authenticate()
    assert uid == 42
    assert mock_client._uid == 42


@pytest.mark.asyncio
async def test_authenticate_failure(mock_client):
    mock_client._client.post.return_value.json.return_value = {"error": {"message": "Invalid credentials"}}
    mock_client._client.post.return_value.raise_for_status = lambda: None
    
    with pytest.raises(RuntimeError, match="Odoo auth failed"):
        await mock_client._authenticate()


@pytest.mark.asyncio
async def test_call_kw(mock_client):
    mock_client._uid = 42
    mock_client._client.post.return_value.json.return_value = {"result": [{"id": 1, "name": "Test"}]}
    mock_client._client.post.return_value.raise_for_status = lambda: None
    
    result = await mock_client._call_kw("helpdesk.ticket", "search_read", [[], ["id", "name"]])
    assert result == [{"id": 1, "name": "Test"}]


@pytest.mark.asyncio
async def test_get_ticket(mock_client):
    mock_client._uid = 42
    # Mock read
    mock_client._client.post.return_value.json.return_value = {
        "result": [{
            "id": 123,
            "name": "TEST-001",
            "description": "Test description",
            "partner_id": [1, "Customer"],
            "team_id": [2, "Support"],
            "user_id": [3, "Agent"],
            "stage_id": [4, "New"],
            "priority": "1",
            "tag_ids": [[5, "urgent"]],
            "create_date": "2024-01-01 10:00:00",
            "write_date": "2024-01-01 10:00:00",
        }]
    }
    mock_client._client.post.return_value.raise_for_status = lambda: None
    
    # Mock messages
    mock_client._call_kw = AsyncMock(return_value=[
        {"id": 1, "body": "Test message", "author_id": [3, "Agent"], "date": "2024-01-01 10:00:00"}
    ])
    
    ticket = await mock_client.get_ticket(123)
    assert isinstance(ticket, OdooTicket)
    assert ticket.id == 123
    assert ticket.name == "TEST-001"