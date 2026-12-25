"""How incoming replies are read. Isolated: no network, real accounts or application data."""
import unittest
from datetime import date
from email.mime.text import MIMEText
from test_coldreach import Tests as Seeded, inbox
from app.models import *
from app.models.workspace import Contact
from app.services.safety import blocked

MENU = "What would be useful?\n1. A sample reply\n2. A short demo\n3. Neither"


class Reading(unittest.TestCase):
    def test_intents(self):
        cases = {
            "INTERESTED": ["Hi Adarsh,\n\nThanks for reaching out, I'm interested. Can you call me?",
                "Hi,\nRegards the pricing, how much is it?", "Sounds good, let's talk", "Yes", "Yes please!",
                "What does it cost?", "Our agents never stop working, tell me more", "We're happy to talk",
                "Can we book a call this week?", "Hi\n\nThanks!\n\nCan you call me tomorrow?",
                "I will be back in touch about this, very keen",
                "We don't contact leads fast enough, tell me more", "Interested", "How does it work?",
                "Kindly send details on whatsapp", "Don't call, email me the details", "sure, why not",
                "Hello Adarsh, please share your portfolio and company profile",
                "Can you stop by our office on Thursday?", "Not sure this is for us but what would it cost?"],
            "MEETING_BOOKED": ["We're good for Tuesday, send the invite", "Confirmed, see you on Tuesday", "Let's do Wednesday 3pm"],
            "NOT_NOW": ["Not a good time, try me in January", "Not right now, maybe next quarter",
                "We're good for now, thanks", "Not interested at the moment, try again in March"],
            "NOT_INTERESTED": ["No thanks", "No.", "Not interested", "We're all set, thanks", "We're good, thanks"],
            "OPTED_OUT": ["Stop", "STOP.", "Please remove me from your list", "unsubscribe",
                "Take me off this list", "Please stop emailing me", "Hi, please do not contact me again",
                "This is spam. I will report you", "Who gave you my number? Remove", "Don't email again"],
            "OUT_OF_OFFICE": ["I'm away until 5 January", "I am out of the office and will be back on Monday"],
            "REFERRAL": ["Speak to my colleague Omar, he handles this",
                "Please contact our marketing manager Sara at sara@example.com"],
            "WRONG_PERSON": ["I'm no longer with the company", "Wrong person"],
            "REPLIED": ["Who is this?", "I'm in a meeting, will call you back", "No idea what this is", "How did you get my email? I'd love to know", "2"],
        }
        for want, texts in cases.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(inbox.detect_reply_intent("Re: hello", text)[0], want)

    def test_our_own_subject_and_quote_do_not_count(self):
        self.assertEqual(inbox.detect_reply_intent("Re: tell me more", "Who is this?")[0], "REPLIED")
        quoted = "Yes\n\nOn Mon, 4 Jan 2027 at 10:00, Adarsh <a@example.com> wrote:\n> Reply stop to opt out."
        self.assertEqual(inbox.detect_reply_intent("Re: x", quoted)[0], "INTERESTED")
        outlook = "Yes\n\nFrom: Adarsh <a@example.com>\nSent: Monday\nTo: Sam\nSubject: Hi\n\nReply stop to opt out."
        self.assertEqual(inbox.strip_reply_thread(outlook), "Yes")

    def test_menu_answers(self):
        for text, want in {"1": "INTERESTED", "2.": "INTERESTED", "1. A sample reply please": "INTERESTED",
                           "Option 2": "INTERESTED", "3": "NOT_INTERESTED"}.items():
            with self.subTest(text=text):
                self.assertEqual(inbox.detect_reply_intent("Re: x", text, MENU)[0], want)

    def test_keeps_message_but_drops_signature(self):
        self.assertEqual(inbox.strip_reply_thread("Date: Tuesday works\nCall me"), "Date: Tuesday works\nCall me")
        self.assertEqual(inbox.strip_reply_thread("Who is this?\n\nBest regards,\nSam Lee\nDirector\nBook a call: calendly.com/x"),
                         "Who is this?")

    def test_return_date(self):
        d = date(2026, 12, 25)
        for text, want in {"try me in January": date(2027, 1, 4), "away until 5 January": date(2027, 1, 5),
                           "next quarter": date(2027, 1, 4), "next month": date(2027, 1, 4),
                           "not right now": date(2027, 1, 25), "back on January 11": date(2027, 1, 11)}.items():
            with self.subTest(text=text):
                self.assertEqual(inbox.return_date(text, d), want)

    def test_charset(self):
        import email
        for text, charset in (("Não, obrigado. Preço?", "iso-8859-1"), ("مرحبا", "windows-1256")):
            m = email.message_from_bytes(MIMEText(text, "plain", charset).as_bytes())
            self.assertEqual(inbox._extract_body(m).strip(), text)


class Processing(Seeded):
    def receive(self, text):
        self.seed(1, 0, 1)
        account = self.db.query(EmailAccount).first()
        inbox.process_message(self.db, account, ("From: f0-0@example.com\r\nMessage-ID: <r@x>\r\n\r\n" + text).encode())
        self.db.commit()
        return self.db.query(Lead).first()

    def test_reply_credits_step(self):
        lead = self.receive("Tell me more")
        event = self.db.query(EmailEvent).filter_by(event_type=EmailEventType.REPLIED).one()
        self.assertEqual(event.sequence_step_id, lead.sequence.steps[0].id)

    def test_not_now_is_kept_and_scheduled(self):
        lead = self.receive("Not a good time, try me in January")
        self.assertEqual(lead.status, LeadStatus.REPLIED)
        self.assertFalse(blocked(self.db, lead.campaign.owner_id, lead.email))
        self.assertTrue(self.db.query(Contact).filter_by(email=lead.email).one().due)
        self.assertEqual(self.db.query(ScheduledEmail).filter_by(is_cancelled=False, is_sent=False).count(), 0)

    def test_clear_no_and_stop_still_block(self):
        lead = self.receive("Stop")
        self.assertEqual(lead.status, LeadStatus.UNSUBSCRIBED)
        self.assertTrue(blocked(self.db, lead.campaign.owner_id, lead.email))


# The shared base brings its own tests along; they already run in test_coldreach.
for name in [n for n in dir(Seeded) if n.startswith("test_")]:
    setattr(Processing, name, None)
del Seeded

if __name__ == "__main__":
    unittest.main()
