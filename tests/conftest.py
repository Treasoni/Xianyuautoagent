import pytest
from fastapi.testclient import TestClient
from fish.main import create_app

@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path,workers=False),
                    headers={'X-Requested-With':'fish'}) as session:
        r=session.post('/api/setup',json={'password':'only-for-unit-tests'})
        assert r.status_code==200,r.text
        yield session
