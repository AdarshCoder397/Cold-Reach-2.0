# ColdReach on your Mac

## What is new in version 3

* **Today** ranks what needs you, with replies first.
* **Launch check** reads every email as each person would get it. It asks you to confirm any result stated as fact and your permission position, then forecasts the campaign. It opens whenever you activate a campaign.
* **Inbox** sorts replies by what the person wants, offers a draft answer and can bring a conversation back later. Command Enter sends. Your status choice stands until the person writes again.
* **One person per firm at a time.** Colleagues wait two weeks and stay on hold if anyone at the firm replies. Change this under Automations.
* **Contacts** show a fit score with its reasons and the exact emails each person gets.
* **Verify** in Contacts asks each person's mail server whether the mailbox exists. It is free, has no limit and sends no email. Dead addresses are never emailed. Outlook, Hostinger, Zoho and some others refuse checks from home internet connections. Download those, run them through any verifier and add its results file. Hosted verifiers may keep the lists you give them, so read their privacy policy first.
* **Results** counts people, not messages, and only names a winning variant when the data supports it.
* **Demo** opens invented brokerages from a separate database on port 8100. It cannot send email, and it starts fresh each time:

```bash
./Start-ColdReach.command demo
```

## Version 2 desktop workspace

**Open ColdReach.app** from the project folder. Keep the app beside Start-ColdReach.command and the backend and frontend directories. The Mac app uses the project's Python environment and frontend build. It is locally signed, not notarized for distribution. It uses the same database and login as the local launcher, though you may need to sign in again. Do not open the launcher and app at the same time.

* Start normally for **Preview**. Gmail inbox checks can run when accounts are connected. Scheduled and manual email delivery are disabled. No account connection is inherited from ChatGPT.
* To choose **Pilot**, quit the app including the menu bar process. Launch it while holding Option until the delivery dialog appears. Choose Pilot and enter one address you control. Check the mode in the title bar before activation. Terminal pilot mode below remains available.
* **Live** requires typing LIVE. This can release previously queued mail. Review the queue and pause other campaigns before enabling it. Quit and relaunch normally to return to Preview.
* Closing the window keeps the app in the menu bar. Use the menu to reopen it, pause scheduled sends for the signed-in workspace, or quit. An email already submitted to Gmail cannot be recalled. Quitting stops the local process. No login item is installed.
* Press Command K for search or Command N for a campaign. The reporting day defaults to Dubai. Queue timestamps use your Mac's time zone.

### First workflow

1. In **Automations**, enable required permission records and per-message approvals if desired. These optional checks default off for existing campaigns. Approval changes do not enable delivery. The opt-out text check looks for common English phrases and cannot determine legal compliance.
2. In **Contacts**, add a person or open an imported contact. Save permission, research and verified qualification factors. Missing factors contribute zero. The score is a weighted checklist, not an AI prediction. Saved views are local to this browser or app.
3. In **Knowledge**, save an offer, writing style, verified proof, signature and opt-out line. Draft Studio offers offline templates or an optional installed Ollama model. It can send selected evidence, knowledge and, for reply drafting, the last incoming message to that local model. Use a local-only model. No model or paid AI account is bundled.
4. In **Draft studio**, approve an opener before enrolling a contact. Enrollment copies the saved opener into {{personalization}} for that campaign. Later changes to contacts do not rewrite campaign content. Other drafts can be copied into the editor. The teleprompter can record camera and voice where browser permissions allow. Save the recording before closing it. No automatic video sharing.
5. Choose **New campaign**, create a draft and enroll your saved contact from its profile. Alternatively import a CSV from Campaigns. Assign an inbox and a sequence. After activation, check **Sending queue** on an active day. Approval is specific to the queued message. Replanning or rescheduling may require fresh review. Hold pauses that contact across campaigns. Permanent suppression cancels pending work.
6. In **Pipeline**, drag a deal to a new stage or edit the contact. Reminders appear in Today. Automatic stage and reminder changes are optional. Follow-up demand counts only the immediate outstanding next step for each contacted lead. It is an estimate before sender availability, contact holds and limits. Results counts people, not reply messages. Sales values are entered manually.
7. **System** shows worker errors, reviews, campaign IDs and encrypted backups. If an inbox is disconnected, verify it under Email accounts. No local software runs while the Mac is asleep or off.

### Backups and upgrades

The first local worker cycle creates a daily encrypted SQLite snapshot under .local/backups. Seven daily files are retained. Manual snapshots remain until you remove them. Snapshots include all local users and stored mail credentials. They do not include external attachment files, the app, .env or the encryption key. The working SQLite database is not wholly encrypted. Protect the Mac and keep a separate private copy of .local/settings.env. Avoid sharing the project folder.

To verify a backup, quit ColdReach and extract into a **new** file. Replace SNAPSHOT with the filename shown in System. This never overwrites the live database.

```bash
backend/venv/bin/python backend/restore_snapshot.py .local/backups/SNAPSHOT .local/recovered.sqlite
```

For local development use bash desktop/build.sh to rebuild the native shell with Apple Command Line Tools installed. Rebuild the frontend with npm run build inside frontend. Run backend tests with the command at the bottom. The optional UI smoke test runs from frontend with node tests/workspace.cjs and requires jsdom 26.1.0 in the test environment. It uses a synthetic workspace.

## Terminal startup with delivery off

Double-click **Start-ColdReach.command** in Finder. If macOS asks you to use Terminal, run these commands from Terminal.

```bash
cd path/to/ColdReach
./Start-ColdReach.command
```

Keep the window open. Open [ColdReach](http://localhost:8000) and sign in with your local login or register if needed. The sidebar should say **Preview · sending off**. This mode can connect to inboxes and schedule work, but it cannot deliver emails. The app reads messages from connected inboxes in read-only mode. A connected spreadsheet can still sync in preview.

The local launcher uses its own SQLite database and a background thread. No Docker, Redis or PostgreSQL is needed. Keep the Mac awake and online. Stop with Control+C. Only run one instance. The local database is separate from any PostgreSQL installation. No prior PostgreSQL data is imported.

## Verify one inbox

1. Open **Email Accounts → Add Account**. Prefer Google sign-in with a Google OAuth web client you control. Configure GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .local/settings.env and register the exact callback http://localhost:8000/api/email-accounts/google/callback in the client. Restart after changes. Google may require adding your account as a test user. Replace credentials shipped with any downloaded copy before connecting real mailboxes.
2. Alternatively choose **Custom SMTP / IMAP Credentials**. Use your full Gmail address as both sender and username. Use an app password from https://myaccount.google.com/apppasswords if your account permits it. Never enter your normal Google password. Use smtp.gmail.com on 587 with TLS and imap.gmail.com on 993 with SSL. Add accounts individually to avoid storing passwords in CSV.
3. Choose **Verify SMTP and IMAP**. This checks both logins without sending. The background worker checks inboxes about every four minutes. A failed or stale inbox check blocks automated delivery.
4. Create one test campaign. Add only another address you control. Set the total and new limits to 1, follow-up ratio to 0%, and choose today's active day and a short current window in your time zone. Add one plain-text step and assign one verified sender. Leave other campaigns paused.
5. Stop preview. From the project directory run the pilot command below and enter your test recipient when prompted. The pilot restricts delivery to this one recipient. It can send multiple steps if you configure them.

```bash
./Start-ColdReach.command pilot
```

6. Confirm **Pilot · one recipient**, then activate the test campaign. Scheduled mail is spaced across the chosen window. Check Gmail Sent and the recipient inbox. Reply from that recipient, open the reply in Gmail and confirm it appears in ColdReach after a polling cycle. Check the lead status changed and further steps stopped. Pause the test campaign.
7. Repeat verification for the remaining inboxes. Use different test recipient addresses when necessary. A previous first contact blocks another automated first contact across campaigns within the same workspace. Use one ColdReach login for all ten accounts.

## Production settings

Start with 160 total, 100 new, 37.5% follow-ups, 16 per sender and a three-day minimum and maximum delay. Set weekdays and a recipient time zone. Follow-ups stay with their original inbox. Lower limits and warm-up settings can reduce volume. A follow-up is eligible after 72 hours with the three-day setting. Sending windows, weekends and capacity can delay it further. At most 60 automated follow-ups fit daily. If you need every lead to receive two follow-ups, a sustained 100 new leads per day can build a backlog.

Use only approved recipients. Review imported addresses, merge fields, sender identity, postal address and opt-out wording. The app does not write a footer for you. Mark opt-outs **DO_NOT_CONTACT** or **UNSUBSCRIBED**. Suppression persists across campaigns. An ambiguous send or failure is held for review and counts toward the daily limit. Check Gmail Sent and the sidebar review list before any manual action. The app deliberately avoids automatic retries.

Stop preview or pilot, review all active campaigns and pending work first, then use the command below only when you want real delivery. It prompts for LIVE. Eligible active campaigns can start immediately. Stop with Control+C. Starting the normal launcher again returns to preview.

```bash
./Start-ColdReach.command live
```

## Optional connections

**Sheets** runs only in the local launcher. Enable the Google Sheets API, store your own service account JSON in .local/sheets.json with file permissions 600, and share only the intended workbook with that service account as editor. Add the following to .local/settings.env and restart. Use the actual ColdReach owner login and campaign ID from the campaign API. Sync stays disabled when SHEET_ID is blank.

```dotenv
SHEET_ID=spreadsheet_id_only
SHEET_CAMPAIGN_ID=1
SHEET_OWNER=your-local-login@example.com
```

Use two dedicated tabs in the spreadsheet. **ColdReach Queue** needs an email column and an approved column. Optional fields include first_name, company, website and personalization. YES or TRUE imports a new lead. STOP or UNSUBSCRIBE suppresses an address. NO skips new imports and does not revoke an earlier import. **ColdReach Status** must initially be empty. Columns A through H belong to the app and are rewritten during sync. Do not place other data there. Other tabs are untouched. A sync error interrupts that local worker cycle. Check Terminal for errors. Preview also writes the status tab when connected.

**Personalization** accepts CSV custom columns such as {{personalization}}. If an approved column exists, only YES or TRUE rows import. You can prepare these in ChatGPT without an API key. For optional local AI drafting use a running local Ollama instance with an installed model and a CSV containing an evidence column. The following example runs from the project directory. Replace MODEL with your installed model name. Review every draft before marking it approved.

```bash
backend/venv/bin/python backend/draft_openers.py input.csv review.csv --model MODEL
```

**Open tracking** is off by default. HTML mail requires a public HTTPS TRACKING_BASE_URL in .local/settings.env that routes only /api/track/open/ to this instance, including the signed query string. Never expose the entire local app. Plain text has no tracking pixel.

## Maintenance

Keep .local/settings.env, .local/coldreach.sqlite, .env, backend/.env and any service-account files private. Back up the local database together with its encryption key while the app is stopped. Never regenerate a key for stored credentials. The local launcher uses root .env followed by .local/settings.env and ignores backend/.env. The launcher selects the delivery mode on each run.

Run the isolated checks from the project folder. Tests use a temporary database and simulated mail servers.

```bash
(cd backend && venv/bin/python -W ignore -m unittest test_coldreach test_workspace test_replies test_delivery test_desk test_demo test_verify)
(cd frontend && npm run build)
```

The separate Docker deployment uses docker compose --env-file .local/settings.env up --build and a separate frontend dev server. It requires Docker and independent verification. Preserve any existing deployment keys before changing configurations. Do not run its workers against the local launcher database.

## License

MIT. See LICENSE.
