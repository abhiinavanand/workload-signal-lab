import pytest

from app.main import app
from app.security import security_gate


@pytest.fixture(autouse=True)
def existing_api_tests_use_authenticated_boundary(request, monkeypatch):
    if request.node.get_closest_marker("security_boundary"):
        return
    monkeypatch.setitem(app.dependency_overrides, security_gate, lambda: None)
