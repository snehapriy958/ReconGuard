"""Authenticated client for existing API contract tests."""
from fastapi.testclient import TestClient as _TestClient
from backend.app.security import Principal, issue_token


class TestClient(_TestClient):
    __test__ = False

    def __init__(self, app, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        headers["Authorization"] = "Bearer " + issue_token(Principal("legacy", "test-reviewer", "reviewer"))
        super().__init__(app, headers=headers, **kwargs)
