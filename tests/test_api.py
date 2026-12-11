import os

os.environ["JWT_SECRET"] = "t" * 32
os.environ["DATABASE_URL"] = "sqlite:///./test.db"

from fastapi.testclient import TestClient

from app import ai
from app.db import Base, engine
from app.main import app


class FakeLLM:
    def with_structured_output(self, schema):
        out = schema(keywords=["python", "docker"], skill_gaps=["Docker"],
                     career_paths=["Backend"], roadmap=["Learn Docker"])
        return type("S", (), {"invoke": lambda self, m: out})()

    def invoke(self, messages):
        return type("M", (), {"content": "SKILLS\nPython"})()


def test_coverage_whole_words():
    assert ai.coverage("javascript c++", ["java", "c++"])["matched"] == ["c++"]


def test_flow_and_isolation():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides[ai.get_llm] = FakeLLM
    c = TestClient(app)

    def signup(email):
        r = c.post("/api/register", json={"email": email, "password": "long-password"})
        return {"Authorization": "Bearer " + r.json()["access_token"]}

    a, b = signup("a@example.com"), signup("b@example.com")
    files = {"resume": ("cv.txt", b"Python developer building APIs. " * 3)}
    r = c.post("/api/analyses", headers=a, files=files, data={"jd": "Python and Docker " * 5})
    assert r.status_code == 201 and r.json()["original"]["score"] == 50
    url = f"/api/analyses/{r.json()['id']}"
    assert c.get(url, headers=a).status_code == 200
    assert c.get(url, headers=b).status_code == 404
