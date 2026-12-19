# tests/test_odoo_client.py
from unittest.mock import MagicMock, patch

import pytest
from tenacity import RetryError

from app.odoo_client import OdooClient, OdooTicket


@pytest.fixture
def mock_client():
    with patch("app.odoo_client.httpx.Client") as mock:
        client = OdooClient(
            url="https://test.odoo.com", db="test", username="user", api_key="key"
        )
        client._client = MagicMock()
        yield client


def test_call_success(mock_client):
    mock_client._client.post.return_value.json.return_value = {
        "result": [{"id": 1, "name": "Test"}]
    }
    mock_client._client.post.return_value.raise_for_status = lambda: None

    result = mock_client._call(
        "helpdesk.ticket", "search_read", domain=[], fields=["id", "name"]
    )
    assert result == [{"id": 1, "name": "Test"}]


def test_call_error(mock_client):
    mock_client._client.post.return_value.json.return_value = {
        "error": {"message": "Invalid credentials"}
    }
    mock_client._client.post.return_value.raise_for_status = lambda: None

    with pytest.raises(RetryError):
        mock_client._call("helpdesk.ticket", "search_read", domain=[])


def test_get_ticket(mock_client):
    ticket_result = [{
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
    messages_result = [
        {
            "id": 1,
            "body": "Test message",
            "author_id": [3, "Agent"],
            "date": "2024-01-01 10:00:00",
        }
    ]
    mock_client._call = MagicMock(side_effect=[ticket_result, messages_result])

    ticket = mock_client.get_ticket(123)
    assert isinstance(ticket, OdooTicket)
    assert ticket.id == 123
    assert ticket.name == "TEST-001"
    assert ticket.message_ids == messages_result
