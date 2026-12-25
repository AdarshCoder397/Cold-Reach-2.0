"""Mailbox checks, against a pretend mail server. No network."""
import smtplib
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_coldreach import Tests as Seeded, app, settings
from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.models import *
from app.models.workspace import EmailCheck, Contact, Preferences
from app.services.workspace import inspect_job
from app.services import verify as v, campaign_engine as plan

GONE = (550, b"5.1.1 The email account that you tried to reach does not exist")
OK = (250, b"2.1.5 OK")
SPAMHAUS = (550, b"5.7.1 Service unavailable, Client host [1.2.3.4] blocked using Spamhaus")


class Server(smtplib.SMTP):
    def __init__(self, answers, other):
        self.answers, self.other, self.asked = answers, other, []

    def docmd(self, cmd, args=""):
        self.asked.append((cmd, args))
        return OK if cmd == "MAIL" else self.answers.get(args[4:-1], self.other)

    def quit(self): pass
    def close(self): pass


def ask(answers, other):
    server = Server(answers, other)
    with patch.object(v, "connect", lambda hosts: server):
        return {a: s for a, (s, _) in v.check_domain("firm.example", list(answers), ["mx.firm.example"], lambda s: None).items()}, server


class Verdicts(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(ask({"a@firm.example": OK, "b@firm.example": GONE}, GONE)[0], {"a@firm.example": "valid", "b@firm.example": "invalid"})
        self.assertEqual(ask({"a@firm.example": OK}, OK)[0], {"a@firm.example": "catch_all"})

    def test_a_block_on_us_is_never_called_a_dead_address(self):
        found, server = ask({"a@firm.example": SPAMHAUS}, SPAMHAUS)
        self.assertEqual(found, {"a@firm.example": "unknown"})
        self.assertEqual(len(server.asked), 2, "stops once refused")
        for text in (b"Access denied - Invalid HELO name", b"5.5.4 Your IP address has a bad reputation", b"5.7.1 Mail rejected for policy reasons. recipient unknown",
                     b"relay not permitted", b"5.2.2 mailbox full"):
            self.assertEqual(v.judge(550, text)[0], "unknown", text)
        self.assertEqual(v.judge(450, b"4.2.0 greylisted"), ("unknown", v.LATER))
        for text in (b"No Such User Here", b"5.1.1 Recipient address rejected: policy", b"5.4.1 Recipient address rejected: Access denied"):
            self.assertEqual(v.judge(550, text)[0], "invalid", text)

    def test_never_starts_a_message(self):
        _, server = ask({"a@firm.example": OK}, GONE)
        self.assertEqual({c for c, _ in server.asked}, {"MAIL", "RCPT"})

    def test_run_covers_every_address_and_backs_off(self):
        calls, out = [], {}
        def domain(d, people, hosts, wait):
            calls.append(d)
            return dict.fromkeys(people, ("unknown", v.REFUSAL))
        where = lambda d: ([], ("invalid", "The domain has no mail server")) if d == "none.example" else (["mx.shared.example"], None)
        people = [f"p{i}@d{i}.example" for i in range(6)] + ["x@none.example", "broken@", "P0@d0.example"]
        with patch.object(v, "check_domain", domain), patch.object(v, "mail_servers", where):
            v.run(people, out.update, wait=lambda s: None)
        self.assertEqual(len(out), 8)
        self.assertEqual(len(calls), v.GIVE_UP)
        self.assertEqual((out["x@none.example"][0], out["broken@"][0]), ("invalid", "invalid"))

    def test_other_verifiers_files(self):
        found = v.read_csv("\ufeffName,Email,Status\nA,A@firm.example,Valid\nB,b@firm.example,catch-all\nC,c@firm.example,INVALID\nD,d@firm.example,?\n")
        self.assertEqual([s for s, _ in found.values()], ["valid", "catch_all", "invalid", "unknown"])
        with self.assertRaises(ValueError):
            v.read_csv("email\na@firm.example\n")


class Desk(Seeded):
    def api(self, user=None):
        user = user or self.db.query(User).first()
        c = TestClient(app)
        c.headers["Authorization"] = "Bearer " + create_access_token({"sub": str(user.id)})
        return c

    def test_unclear_never_replaces_clear(self):
        v.record(self.db, 1, {"a@x.example": ("valid", "yes")}, "t")
        v.record(self.db, 1, {"a@x.example": ("unknown", "?")}, "t")
        self.assertEqual(self.db.query(EmailCheck).one().status, "valid")
        v.record(self.db, 1, {"a@x.example": ("invalid", "gone")}, "t")
        self.db.expire_all()
        self.assertEqual(self.db.query(EmailCheck).one().status, "invalid")

    def test_dead_addresses_are_never_scheduled(self):
        c = self.seed(1, 3)
        dead = self.db.query(Lead).first().email.lower()
        v.record(self.db, c.owner_id, {dead: ("invalid", "gone")}, "t")
        # Already queued before the check: refused at the moment of sending.
        for job in self.db.query(ScheduledEmail).join(Lead).filter(Lead.email == dead):
            self.assertIn("Mailbox does not exist", inspect_job(self.db, job, c.owner_id)["errors"])
        self.db.query(ScheduledEmail).delete()
        self.db.commit()
        plan.run_daily_scheduler(self.db)
        planned = {s.lead.email.lower() for s in self.db.query(ScheduledEmail)}
        self.assertTrue(planned)
        self.assertNotIn(dead, planned)

    def test_old_accept_all_flag_is_only_a_fallback(self):
        c = self.seed(1, 1)
        lead = self.db.query(Lead).first()
        lead.custom_fields = {"bouncer_acceptall": "yes"}
        self.db.commit()
        email = lead.email.lower()
        self.assertNotIn(email, v.known(self.db, c.owner_id))
        v.record(self.db, c.owner_id, {email: ("unknown", "?")}, "t")
        self.assertEqual(v.known(self.db, c.owner_id)[email][0], "catch_all")

    def test_check_import_and_privacy(self):
        c = self.seed(1, 3)
        api = self.api(c.owner)
        api.get("/api/workspace")
        people = [l.email.lower() for l in self.db.query(Lead)]
        self.assertEqual(api.get("/api/workspace/verification").json()["counts"], {"unchecked": len(people)})
        def fake(addresses, save, stop=None, wait=None):
            save({a: ("valid" if i else "unknown", "r") for i, a in enumerate(addresses)})
        with patch.object(v, "run", fake):
            self.assertEqual(api.post("/api/workspace/verification", json={}).json()["checking"], len(people))
            v.jobs[c.owner_id]["thread"].join(5)
        s = api.get("/api/workspace/verification").json()
        self.assertEqual((s["running"], s["counts"]), (False, {"unknown": 1, "valid": len(people) - 1}))
        left = api.get("/api/workspace/verification/unconfirmed").json()
        self.assertEqual(len(left), 1)
        r = api.post("/api/workspace/verification/import", json={"text": f"email,result\n{left[0]},undeliverable\nstranger@x.example,valid\n"})
        self.assertEqual(r.json(), {"matched": 1, "counts": {"invalid": 1}})
        self.assertEqual(api.post("/api/workspace/verification/import", json={"text": "a,b\n1,2"}).status_code, 422)
        other = User(email="other@example.com", hashed_password="unused")
        self.db.add(other)
        self.db.commit()
        self.assertEqual(self.api(other).get("/api/workspace/verification").json()["total"], 0)


for name in dir(Seeded):
    if name.startswith("test_") and name not in Desk.__dict__:
        setattr(Desk, name, None)

del Seeded

if __name__ == "__main__":
    unittest.main()
