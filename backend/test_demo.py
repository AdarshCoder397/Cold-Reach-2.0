"""The demo must be separate from real data and unable to send."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CODE = """
import sys, pathlib; sys.path.insert(0, {here!r})
import demo; demo.PATH = pathlib.Path({tmp!r}) / "demo.sqlite"
app = demo.prepare()
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.database import engine
assert settings.DEMO and not settings.LIVE_SEND and "demo.sqlite" in str(engine.url)
c = TestClient(app); c.headers["Authorization"] = "Bearer " + c.get("/api/auth/demo").json()["access_token"]
d = c.get("/api/workspace").json()
assert d["demo"] and d["mode"] == "preview" and len(d["contacts"]) == 40
assert all(p["email"].endswith(".example") for p in d["contacts"])
kinds = {{t["intent"] for t in c.get("/api/workspace/inbox").json()}}
assert kinds >= {{"INTERESTED", "MEETING_BOOKED", "REFERRAL", "NOT_NOW", "REPLIED", "OUT_OF_OFFICE", "OPTED_OUT", "NOT_INTERESTED"}}, kinds
assert c.post("/api/inbox/1/reply", json={{"body": "x"}}).status_code >= 400
"""


class Demo(unittest.TestCase):
    def test_demo(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-W", "ignore", "-c", CODE.format(here=str(Path(__file__).parent), tmp=tmp)],
                               capture_output=True, text=True, cwd=Path(__file__).parent)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])

    def test_no_password_free_entry_outside_demo(self):
        from test_coldreach import app
        from fastapi.testclient import TestClient
        self.assertEqual(TestClient(app).get("/api/auth/demo").json(), {"access_token": None})


if __name__ == "__main__":
    unittest.main()
