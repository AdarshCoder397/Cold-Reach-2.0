"""Isolated tests. No network, real accounts or application data."""
import os
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

tmp = tempfile.TemporaryDirectory()
os.environ.update(DATABASE_URL="sqlite:///" + tmp.name + "/test.sqlite", LIVE_SEND="false", COLDREACH_LOCAL="1",
                  SECRET_KEY="test-only-" * 5, ENCRYPTION_KEY=Fernet.generate_key().decode())
from main import app, settings, engine
from app.models import *
from app.core.database import SessionLocal
from app.core.encryption import seal_token, read_token, encrypt_password
from app.services import campaign_engine as plan, reply_detector as inbox
from app.services.safety import blocked
from app.workers.tasks import send_due_emails
from app.services.email_sender import get_fresh_oauth_token

class Tests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(tmp.name in str(engine.url))
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        self.db = db = SessionLocal()
        self.addCleanup(db.close)
        settings.LIVE_SEND = False
        # Seeded people share example.com and send at once; test_delivery covers both rules.
        settings.SEND_GAP_MINUTES = 0
        plan.ONE_PER_FIRM = False
        self.now = datetime.utcnow()
        self.window = patch.object(plan, "window", return_value=(self.now-timedelta(hours=1), self.now+timedelta(hours=7)))
        self.window.start()
        self.addCleanup(self.window.stop)
        self.smtp = patch("smtplib.SMTP").start()
        self.imap = patch("imaplib.IMAP4_SSL").start()
        self.addCleanup(patch.stopall)

    def seed(self, n=1, new=1, follow=0):
        db = self.db
        u = User(email="owner@example.com",hashed_password="unused")
        c = Campaign(name="Test",owner=u,timezone="UTC",daily_new_leads=100,daily_email_limit=160,
                     followup_percentage=.375,status=CampaignStatus.ACTIVE)
        seq = Sequence(campaign=c,steps=[SequenceStep(step_number=1,subject="Hi",body="Hey {{first_name}}"),
            SequenceStep(step_number=2,delay_days_min=3,delay_days_max=3,body="Follow")])
        db.add(c)
        for i in range(n):
            a = EmailAccount(owner=u,email=f"a{i}@example.com",name="Tester",smtp_host="smtp.invalid",
                smtp_username="user",smtp_password_encrypted=encrypt_password("fake"),imap_host="imap.invalid")
            db.add(CampaignEmailAccount(campaign=c,email_account=a))
            db.flush()
            db.add(InboxCursor(account_id=a.id,checked=self.now))
            for j in range(follow):
                l=Lead(campaign=c, email=f"f{i}-{j}@example.com",status=LeadStatus.CONTACTED,
                       current_step=1,sequence=seq,contacted_at=self.now-timedelta(days=4))
                db.add(EmailEvent(lead=l,campaign_id=c.id,email_account_id=a.id,event_type=EmailEventType.SENT,
                     timestamp=l.contacted_at,sequence_step_id=seq.steps[0].id,message_id=f"<{i}-{j}@example.com>"))
        for i in range(new):
            db.add(Lead(campaign=c,email=f"n{i}@example.com",first_name="Sam"))
        db.commit()
        plan.run_daily_scheduler(db)
        db.query(ScheduledEmail).update(dict(scheduled_for=self.now))
        db.commit()
        return c

    def test_ten(self):
        c=self.seed(10,140,8)
        db=self.db
        plan.run_daily_scheduler(db)
        self.assertEqual(db.query(ScheduledEmail).count(),160)
        self.assertEqual(send_due_emails.run()["sent"],0)
        settings.LIVE_SEND=True
        self.assertEqual(send_due_emails.run()["sent"],160)
        self.assertEqual(send_due_emails.run()["sent"],0)
        self.assertEqual(self.smtp.return_value.sendmail.call_count,160)
        db.expire_all()
        counts=Counter((r.account_id,r.step_number) for r in db.query(Dispatch))
        for a in range(1,11):
            self.assertEqual((counts[a,1],counts[a,2]),(10,6))
        for r in db.query(Dispatch).filter_by(step_number=2):
            self.assertEqual(r.account_id,plan.sender(db,db.get(Lead,r.lead_id)))
        plan.run_daily_scheduler(db)
        self.assertEqual(db.query(ScheduledEmail).filter_by(is_sent=False).count(),0)

    def test_failure(self):
        self.seed()
        settings.LIVE_SEND=True
        self.smtp.return_value.sendmail.side_effect=TimeoutError()
        for _ in range(2):
            self.assertEqual(send_due_emails.run()['sent'],0)
        plan.run_daily_scheduler(self.db)
        self.assertEqual(self.db.query(Dispatch).one().state,"REVIEW")
        self.assertEqual(self.smtp.return_value.sendmail.call_count,1)

    def test_reply(self):
        self.seed(1,0,1)
        db=self.db
        a=db.get(EmailAccount,1)
        a.provider="google"
        a.oauth_token=seal_token({"access_token":"fake","expires_at":9999999999})
        db.commit()
        mail=self.imap.return_value
        mail.select.return_value=("OK",[])
        mail.response.return_value=("UIDVALIDITY",[b'1'])
        mail.uid.side_effect=[("OK",[b'7']),("OK",[(b'7',b'From: F0-0@example.com\r\nMessage-ID: <foo>\r\n\r\nUnsubscribe')]),("OK",[b'7'])]
        inbox._check_inbox(db,a)
        inbox._check_inbox(db,a)
        self.assertTrue(mail.authenticate.called)
        self.assertFalse(mail.login.called)
        self.assertIn("BODY.PEEK",str(mail.uid.call_args_list))
        self.assertNotIn("UNSEEN",str(mail.uid.call_args_list))
        self.assertTrue(blocked(db,1,'F0-0@example.com'))
        self.assertFalse(blocked(db,2,'F0-0@example.com'))
        self.assertTrue(db.query(ScheduledEmail).one().is_cancelled)
        self.assertEqual(db.query(Message).count(),1)

    def test_bounce(self):
        self.seed(1,0,1)
        db=self.db
        inbox.process_message(db,db.get(EmailAccount,1),b'From: MAILER-DAEMON@example.com\r\nX-Failed-Recipients: f0-0@example.com\r\n\r\nFailed')
        self.assertEqual(db.get(Lead,1).status,LeadStatus.BOUNCED)

    def test_stale_inbox(self):
        self.seed()
        self.db.get(InboxCursor,1).checked=self.now-timedelta(hours=1)
        self.db.commit()
        settings.LIVE_SEND=True
        self.assertEqual(send_due_emails.run()['sent'],0)
        self.smtp.assert_not_called()

    def test_api(self):
        client=TestClient(app)
        login=dict(email='test@example.com',password='ExampleTest123')
        r=client.post('/api/auth/register',json=login)
        self.assertEqual(r.status_code,200,r.text)
        token=client.post('/api/auth/login',data=dict(username=login['email'],password=login['password'])).json()['access_token']
        client.headers["Authorization"]="Bearer "+token
        self.assertFalse(client.get('/api/readiness').json()['live'])
        path='/api/campaigns'
        r=client.post(path,json={'name':'demo'})
        self.assertEqual(r.status_code,201,r.text)
        path+='/1'
        r=client.post('/api/email-accounts',json=dict(name='demo',email='demo@example.com',smtp_host='smtp.invalid',
            smtp_username='demo@example.com',smtp_password='dummy',imap_host='imap.invalid'))
        self.assertEqual(r.status_code,201,r.text)
        self.assertTrue(client.post(path+'/email-accounts/1').is_success)
        r=client.post(path+'/leads/import',files={'file':('a.csv',b'email,first_name\na@example.com,A\na@example.com,A')})
        self.assertEqual(r.json()['imported'],1,r.text)
        r=client.put(path+'/sequences/1',json={'steps':[{'step_number':1,'subject':'hello','body':'hi'}]})
        self.assertTrue(r.is_success,r.text)
        r=client.patch(path,json={'status':'ACTIVE'})
        self.assertTrue(r.is_success,r.text)
        self.assertEqual(self.db.query(ScheduledEmail).count(),1)
        self.assertTrue(client.patch(path,json={'status':'PAUSED'}).is_success)
        self.assertTrue(self.db.query(ScheduledEmail).one().is_cancelled)
        self.smtp.assert_not_called()

    def test_sheet(self):
        from app.services.sheets import ingest, report
        c = self.seed(1,0)
        data = [["email","approved","personalization"],["a@example.com","yes","test"],
                ["b@example.com","no"],["c@example.com","stop"],["c@example.com","yes"]]
        ingest(self.db,c,data)
        ingest(self.db,c,data)
        self.assertEqual(len(report(self.db,c)),2)
        self.assertEqual(self.db.query(Lead).one().custom_fields["personalization"],"test")
        self.assertTrue(blocked(self.db,1,"c@example.com"))

    def test_window(self):
        self.window.stop()
        c=Campaign(timezone="America/New_York",sending_window_start="09:00",sending_window_end="17:00",
                   active_days={"sunday":False})
        self.assertIsNone(plan.window(c,datetime(2026,12,20,15)))
        self.assertEqual(plan.window(c,datetime(2026,12,21,15)),
                         (datetime(2026,12,21,14),datetime(2026,12,21,22)))
        self.assertEqual(plan.window(c,datetime(2026,7,6,15))[0].hour,13)
        step=SequenceStep(step_number=2,delay_days_min=3,delay_days_max=3)
        self.assertEqual(plan.eligible_at(Lead(contacted_at=self.now),step),self.now+timedelta(days=3))

    def test_pilot(self):
        self.seed(1,2)
        with patch.object(settings, "PILOT_RECIPIENT","n1@example.com"):
            settings.LIVE_SEND=True
            self.assertEqual(send_due_emails.run()['sent'],1)
            self.assertEqual(self.smtp.return_value.sendmail.call_args.args[1],["n1@example.com"])

    def test_suppression(self):
        from app.services.safety import suppress
        self.seed()
        suppress(self.db,1,"N0@example.com",LeadStatus.OPTED_OUT)
        self.db.commit()
        settings.LIVE_SEND=True
        self.assertEqual(send_due_emails.run()['sent'],0)
        self.smtp.assert_not_called()

    def test_oauth(self):
        from app.api.routes import issue_state, consume_state
        from fastapi import HTTPException
        self.seed()
        db=self.db
        a=db.get(EmailAccount,1)
        with patch.object(settings,"GOOGLE_CLIENT_ID","fake"):
            nonce=issue_state(db,a.owner,"google")
            self.assertEqual(consume_state(db,nonce,"google"),1)
            with self.assertRaises(HTTPException):
                consume_state(db,nonce,"google")
        a.provider="google"
        a.oauth_token=seal_token({"refresh_token":"old"})
        with patch("httpx.post") as post:
            post.return_value.json.return_value={"access_token":"replacement","refresh_token":"rotated"}
            self.assertEqual(get_fresh_oauth_token(db,a),"replacement")
        db.commit()
        self.assertNotIn("replacement",str(a.oauth_token))
        self.assertEqual(read_token(a.oauth_token)["refresh_token"],"rotated")

    def test_tracking(self):
        import re, email
        c=self.seed()
        c.track_open_rate=True
        self.db.get(SequenceStep,1).is_plain_text=False
        self.db.commit()
        settings.LIVE_SEND=True
        with patch.object(settings,"TRACKING_BASE_URL","https://track.example.com"):
            self.assertEqual(send_due_emails.run()['sent'],1)
        body=email.message_from_string(self.smtp.return_value.sendmail.call_args.args[2]).get_payload()[0].get_payload(decode=True).decode()
        path=re.search(r'https://track.example.com([^"]+)',body)[1]
        client=TestClient(app)
        self.assertEqual(client.get(path).status_code,200)
        self.assertEqual(client.get(path+'x').status_code,404)

    def test_draft_requires_review(self):
        from io import StringIO
        import draft_openers
        dst = StringIO()
        with patch.object(draft_openers,"draft",return_value="Example") as draft:
            draft_openers.prepare(StringIO("email,evidence\na@example.com,listing video\n"),dst,"demo")
        self.assertIn("Example,no",dst.getvalue())
        draft.assert_called_once()

    def test_verify_no_email(self):
        from app.api.routes import test_saved_account
        c=self.seed()
        self.imap.return_value.select.return_value=("OK",[])
        result=test_saved_account(1,self.db,c.owner)
        self.assertEqual(result["status"],"success")
        self.imap.return_value.login.assert_called_once()
        self.smtp.return_value.login.assert_called_once()
        self.smtp.return_value.sendmail.assert_not_called()

    def test_actual_reply(self):
        self.seed(1,0,1)
        db=self.db
        inbox.process_message(db,db.get(EmailAccount,1),b"From: f0-0@example.com\r\nSubject: Re: Hi\r\n\r\nTell me more")
        self.assertEqual(db.get(Lead,1).status,LeadStatus.INTERESTED)
        self.assertTrue(db.query(ScheduledEmail).one().is_cancelled)
        self.assertFalse(blocked(db,1,"f0-0@example.com"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
