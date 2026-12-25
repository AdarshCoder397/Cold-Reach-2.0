"""The outreach desk. Isolated: no network, real accounts or application data."""
import unittest
from datetime import timedelta
from fastapi.testclient import TestClient
from test_coldreach import Tests as Seeded, app, settings
from app.core.security import create_access_token
from app.models import *
from app.models.workspace import Contact
from app.services import desk


class Rules(unittest.TestCase):
    def test_fit_ranks_and_explains(self):
        top, why = desk.fit(dict(role="Founder & CEO", priority="High", fit="Brokerage website", evidence="x",
                                 personalization="y", bouncer_status="deliverable"))
        low, _ = desk.fit(dict(role="Agent", priority="Explore", fit="Public search result"))
        self.assertEqual((top, sum(p for p, _ in why)), (100, 100))
        self.assertLess(low, 25)
        self.assertEqual(desk.fit({})[0], 0)

    def test_claims(self):
        fact = "Omar Nasser’ five-agent team in Austin saved 48 admin hours and $1,200 a month."
        self.assertEqual(desk.claims("Hi Sam,\n\n" + fact + "\n\nGot 15 minutes?"), [fact])
        self.assertEqual(desk.claims("My Omar Nasser example models 48 fewer admin hours, which saved $1,200."), [])
        self.assertEqual(desk.claims("I can build it in 5 days."), [])

    def test_statistics(self):
        self.assertAlmostEqual(desk.fisher(3, 4, 1, 4), 0.4857, 3)
        self.assertEqual(desk.fisher(0, 50, 0, 50), 1)
        self.assertLess(desk.fisher(20, 100, 3, 100), .001)
        self.assertEqual(desk.interval(0, 0), [0, 0])
        low, high = desk.interval(5, 100)
        self.assertTrue(low < 5 < high)


class Desk(Seeded):
    def get(self, path, user=None):
        c = TestClient(app)
        user = user or self.db.query(User).first()
        c.headers["Authorization"] = "Bearer " + create_access_token({"sub": str(user.id)})
        return c.get("/api/workspace" + path)

    def reply(self, text):
        from app.services.reply_detector import process_message
        self.seed(1, 0, 1)
        process_message(self.db, self.db.query(EmailAccount).first(), ("From: f0-0@example.com\r\n\r\n" + text).encode())
        self.db.commit()

    def test_launch_check(self):
        c = self.seed(1, 3)
        step = c.sequences[0].steps[0]
        step.body = "Hey {{first_name}},\n\nOmar’s team saved 48 hours.\n\n{{missing}}"
        self.db.commit()
        r = self.get(f"/launch/{c.id}").json()
        self.assertFalse(r["ready"])
        self.assertIn("block", [x["level"] for x in r["checks"]])
        self.assertIn("Omar’s team saved 48 hours.", next(x for x in r["checks"] if "fact" in x["title"])["items"])
        step.body = "Hey {{first_name}}, can I send a sample?"
        self.db.commit()
        self.assertTrue(self.get(f"/launch/{c.id}").json()["ready"])

    def test_free_sending_addresses_are_pointed_out(self):
        c = self.seed(1, 1)
        title = lambda: [x["title"] for x in self.get(f"/launch/{c.id}").json()["checks"] if "free address" in x["title"]]
        self.assertEqual(title(), [])
        c.email_accounts[0].email_account.email = "someone@gmail.com"
        self.db.commit()
        self.assertEqual(title(), ["1 of 1 inboxes use a free address"])

    def test_everything_is_private(self):
        c = self.seed()
        other = User(email="other@example.com", hashed_password="unused")
        lead = self.db.query(Lead).first()
        self.db.add_all([other, Conversation(lead_id=lead.id, campaign_id=c.id), Contact(owner=c.owner_id, email=lead.email)])
        self.db.commit()
        for path in (f"/launch/{c.id}", f"/verdict/{c.id}", "/inbox/1/suggestions", "/contacts/1/emails"):
            self.assertEqual(self.get(path, other).status_code, 404, path)
            self.assertEqual(self.get(path).status_code, 200, path)

    def test_reply_becomes_first_action_with_a_price_answer(self):
        self.reply("How much does it cost?")
        first = self.get("").json()["actions"][0]
        self.assertEqual((first["kind"], first["page"]), ("reply", "Inbox"))
        self.assertIn("exact price", self.get(f"/inbox/{first['ref']}/suggestions").json()[0]["body"])

    def test_your_decision_stands_until_they_write_again(self):
        self.reply("Who is this?")
        talk = self.get("/inbox").json()[0]
        self.assertTrue(talk["waiting"])
        conv = self.db.query(Conversation).first()
        lead = conv.lead
        lead.status, lead.status_changed_by = LeadStatus.NOT_INTERESTED, "user"
        lead.status_changed_at = max(m.timestamp for m in conv.messages) + timedelta(minutes=1)
        self.db.commit()
        talk = self.get("/inbox").json()[0]
        self.assertEqual((talk["intent"], talk["waiting"]), ("NOT_INTERESTED", False))
        self.db.add(Message(conversation_id=conv.id, direction=MessageDirection.INBOUND, subject="Re",
                                        body="Actually, how much does it cost?", timestamp=lead.status_changed_at + timedelta(days=1)))
        self.db.commit()
        self.db.expire_all()
        self.assertTrue(self.get("/inbox").json()[0]["waiting"])

    def test_no_draft_for_someone_who_said_no(self):
        self.reply("Stop")
        talk = self.get("/inbox").json()[0]
        self.assertFalse(talk["waiting"])
        self.assertEqual(self.get(f"/inbox/{talk['id']}/suggestions").json(), [])
        self.assertFalse([a for a in self.get("").json()["actions"] if a["kind"] == "reply"])

    def test_verdict_waits_for_data(self):
        c = self.seed(1, 1)
        a = c.sequences[0]
        b = Sequence(campaign=c, name="B", is_main_variant=False, steps=[SequenceStep(step_number=1, subject="x", body="y")])
        self.db.add(b)
        self.db.flush()
        acct = self.db.query(EmailAccount).first()
        def add(seq, n, hits):
            for i in range(n):
                l = Lead(campaign=c, email=f"{seq.id}-{i}@example.com", sequence=seq, status=LeadStatus.REPLIED if i < hits else LeadStatus.CONTACTED)
                kinds = [EmailEventType.SENT] + [EmailEventType.REPLIED] * (2 if i < hits else 0)
                self.db.add_all([EmailEvent(lead=l, campaign_id=c.id, email_account_id=acct.id, event_type=k, timestamp=self.now) for k in kinds])
            self.db.commit()
        add(a, 10, 3), add(b, 10, 0)
        self.assertIn("Not enough data", self.get(f"/verdict/{c.id}").json()["text"])
        for seq, hits in ((a, 25), (b, 0)):
            for i in range(100, 190):
                l = Lead(campaign=c, email=f"{seq.id}-{i}@example.com", sequence=seq, status=LeadStatus.REPLIED if i < 100 + hits else LeadStatus.CONTACTED)
                kinds = [EmailEventType.SENT] + [EmailEventType.REPLIED] * int(i < 100 + hits)
                self.db.add_all([EmailEvent(lead=l, campaign_id=c.id, email_account_id=acct.id, event_type=k, timestamp=self.now) for k in kinds])
        self.db.commit()
        r = self.get(f"/verdict/{c.id}").json()
        self.assertEqual(r["winner"], a.id)
        self.assertEqual(next(x for x in r["rows"] if x["id"] == a.id)["replies"], 28)


for name in [n for n in dir(Seeded) if n.startswith("test_")]:
    setattr(Desk, name, None)
del Seeded

if __name__ == "__main__":
    unittest.main()
