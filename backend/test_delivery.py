"""Delivery, tracking and privacy. Isolated: no network, real accounts or application data."""
import email
import os
import unittest
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from test_coldreach import Tests as Seeded, app, inbox, plan, settings
from app.core.security import create_access_token
from app.models import *
from app.workers.tasks import send_due_emails


class Delivery(Seeded):
    def client(self, user):
        c = TestClient(app)
        c.headers["Authorization"] = "Bearer " + create_access_token({"sub": str(user.id)})
        return c

    def sent_messages(self):
        calls = self.smtp.return_value.sendmail.call_args_list
        return [email.message_from_string(c.args[2]) for c in calls]

    def test_conversation_is_private(self):
        c = self.seed()
        lead = self.db.query(Lead).first()
        conv = Conversation(lead_id=lead.id, campaign_id=c.id, has_unread=True)
        other = User(email="other@example.com", hashed_password="unused")
        self.db.add_all([conv, other])
        self.db.commit()
        self.assertEqual(self.client(other).get(f"/api/inbox/{conv.id}").status_code, 404)
        self.assertEqual(self.client(c.owner).get(f"/api/inbox/{conv.id}").status_code, 200)

    def test_times_carry_a_zone(self):
        c = self.seed()
        self.assertTrue(self.client(c.owner).get(f"/api/campaigns/{c.id}").json()["created_at"].endswith("Z"))

    def test_inbox_change_saves_new_schedule(self):
        c = self.seed(1, 5)
        a = self.db.query(EmailAccount).first()
        self.client(c.owner).patch(f"/api/email-accounts/{a.id}", json={"daily_limit": 2})
        self.db.expire_all()
        self.assertEqual(self.db.query(ScheduledEmail).filter_by(is_cancelled=False).count(), 2)

    def test_one_bounce_does_not_pause(self):
        c = self.seed()
        a = self.db.query(EmailAccount).first()
        for sends, bounces, failures, want in ((1, 1, 0, "HEALTHY"), (30, 2, 0, "THROTTLED"), (30, 3, 0, "PAUSED"),
                                               (0, 0, 1, "HEALTHY"), (0, 0, 3, "PAUSED")):
            a.sends_this_week, a.bounces_this_week, a.failures_this_week = sends, bounces, failures
            plan._evaluate_account_health(self.db, c)
            self.assertEqual(a.health_status, want, (sends, bounces, failures))

    def test_inbox_spacing(self):
        self.seed(1, 3)
        settings.LIVE_SEND, settings.SEND_GAP_MINUTES = True, 4
        self.assertEqual(send_due_emails.run()["sent"], 1)
        self.assertEqual(send_due_emails.run()["sent"], 0)
        self.db.query(EmailAccount).update(dict(last_sent_at=datetime.utcnow() - timedelta(minutes=30)))
        self.db.commit()
        self.assertEqual(send_due_emails.run()["sent"], 1)

    def test_headers(self):
        self.seed()
        self.db.query(EmailAccount).update(dict(name="Adarsh, Jace Haus"))
        self.db.commit()
        settings.LIVE_SEND = True
        send_due_emails.run()
        msg = self.sent_messages()[0]
        self.assertEqual(email.utils.parseaddr(msg["From"]), ("Adarsh, Jace Haus", "a0@example.com"))
        self.assertEqual(msg["List-Unsubscribe"], "<mailto:a0@example.com?subject=unsubscribe>")
        self.assertEqual(inbox.detect_reply_intent("unsubscribe", "")[0], "OPTED_OUT")

    def test_missing_attachment_never_sends(self):
        c = self.seed()
        self.db.add(Attachment(campaign_id=c.id, sequence_step_id=c.sequences[0].steps[0].id, filename="a.pdf",
                               file_path="/nonexistent/a.pdf", file_size=1, mime_type="application/pdf"))
        self.db.commit()
        settings.LIVE_SEND = True
        self.assertEqual(send_due_emails.run()["sent"], 0)
        self.assertEqual(self.sent_messages(), [])

    def test_attachment_storage(self):
        c = self.seed()
        api, step = self.client(c.owner), c.sequences[0].steps[0].id
        import pathlib, tempfile
        from unittest.mock import patch as swap
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        away = swap("app.core.config.ROOT", pathlib.Path(folder.name))
        away.start()
        self.addCleanup(away.stop)
        up = lambda s: api.post(f"/api/campaigns/{c.id}/attachments?sequence_step_id={s}", files={"file": ("a.pdf", b"x")})
        self.assertEqual(up(9999).status_code, 404)
        self.assertEqual(up(step).status_code, 201)
        path = self.db.query(Attachment).one().file_path
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        self.assertFalse(path.startswith("/tmp/"))
        self.assertTrue(os.path.exists(path))

    def firm(self, *people):
        """One lead per (address, company, status, days since contact)."""
        c = self.seed(2, 0)
        plan.ONE_PER_FIRM = True
        for address, company, status, days in people:
            self.db.add(Lead(campaign=c, email=address, company=company, status=status, sequence=c.sequences[0],
                current_step=int(days is not None), contacted_at=self.now - timedelta(days=days) if days is not None else None))
        self.db.commit()
        plan.run_daily_scheduler(self.db)
        return sorted(x.lead.email for x in self.db.query(ScheduledEmail).filter_by(is_cancelled=False))

    def test_one_new_person_per_firm(self):
        N = LeadStatus.NEW
        self.assertEqual(self.firm(("a@acme.ae", "Acme", N, None), ("b@acme.ae", "Acme", N, None),
            ("c@gmail.com", "Bay Homes LLC", N, None), ("d@gmail.com", "bay homes", N, None),
            ("e@gmail.com", "", N, None), ("f@gmail.com", "", N, None)),
            ["a@acme.ae", "c@gmail.com", "e@gmail.com", "f@gmail.com"])

    def test_work_and_personal_addresses_at_one_firm_are_colleagues(self):
        N = LeadStatus.NEW
        self.assertEqual(self.firm(("a@bay.ae", "Bay Homes", N, None), ("b@gmail.com", "Bay Homes L.L.C", N, None),
            ("c@hotmail.co.uk", "Bay Homes Real Estate Brokers", N, None), ("d@gmail.com", "Bay Villas", N, None)),
            ["a@bay.ae", "d@gmail.com"])

    def test_colleagues_link_through_a_third_person(self):
        """The firm's name differs between rows, but one row carries both the domain and the other name."""
        N = LeadStatus.NEW
        self.assertEqual(self.firm(("a@bay.ae", "Bay Group", N, None), ("b@bay.ae", "Bay Homes", N, None),
            ("c@gmail.com", "Bay Homes", N, None), ("d@gmail.com", "Bay Group", N, None)), ["a@bay.ae"])

    def test_strangers_on_regional_public_mail_are_not_colleagues(self):
        N = LeadStatus.NEW
        self.assertEqual(self.firm(("a@hotmail.co.uk", "One Homes", N, None), ("b@hotmail.co.uk", "Two Homes", N, None),
            ("c@mail.ru", "", N, None), ("d@mail.ru", "", N, None)),
            ["a@hotmail.co.uk", "b@hotmail.co.uk", "c@mail.ru", "d@mail.ru"])

    def test_reply_from_personal_address_stops_queued_work_address(self):
        self.firm(("a@gmail.com", "Bay Homes", LeadStatus.CONTACTED, 60), ("b@bay.ae", "Bay Homes LLC", LeadStatus.NEW, None))
        self.assertEqual(self.db.query(ScheduledEmail).filter_by(is_cancelled=False).count(), 1)
        self.db.query(ScheduledEmail).update(dict(scheduled_for=self.now))
        self.db.query(Lead).filter_by(email="a@gmail.com").update(dict(status=LeadStatus.REPLIED))
        self.db.commit()
        settings.LIVE_SEND = True
        send_due_emails.run()
        self.assertNotIn("b@bay.ae", [m["To"] for m in self.sent_messages()])
        self.assertEqual(self.db.query(ScheduledEmail).one().cancel_reason, "colleague_active")

    def test_firm_rule_can_be_switched_off(self):
        from app.models.workspace import Preferences
        N = LeadStatus.NEW
        c = self.seed(2, 0)
        plan.ONE_PER_FIRM = True
        self.db.add(Preferences(owner=c.owner_id, rules={"one_per_firm": False}))
        self.db.add_all([Lead(campaign=c, email=x, status=N) for x in ("a@acme.ae", "b@acme.ae")])
        self.db.commit()
        plan.run_daily_scheduler(self.db)
        self.assertEqual(self.db.query(ScheduledEmail).filter_by(is_cancelled=False).count(), 2)

    def test_colleague_in_progress_or_replied_holds_firm(self):
        N, C = LeadStatus.NEW, LeadStatus.CONTACTED
        self.assertEqual(self.firm(("a@one.ae", "", C, 1), ("b@one.ae", "", N, None),
            ("a@two.ae", "", LeadStatus.INTERESTED, 60), ("b@two.ae", "", N, None), ("c@two.ae", "", C, 5),
            ("a@three.ae", "", LeadStatus.BOUNCED, 1), ("b@three.ae", "", N, None)), ["b@three.ae"])

    def test_late_reply_stops_colleague_already_queued(self):
        self.firm(("a@one.ae", "", LeadStatus.CONTACTED, 60), ("b@one.ae", "", LeadStatus.NEW, None))
        self.db.query(ScheduledEmail).update(dict(scheduled_for=self.now))
        self.db.query(Lead).filter_by(email="a@one.ae").update(dict(status=LeadStatus.REPLIED))
        self.db.commit()
        settings.LIVE_SEND = True
        send_due_emails.run()
        self.assertNotIn("b@one.ae", [m["To"] for m in self.sent_messages()])


for name in [n for n in dir(Seeded) if n.startswith("test_")]:
    setattr(Delivery, name, None)
del Seeded

if __name__ == "__main__":
    unittest.main()
