# Google OAuth setup

Google integration is disabled by default. No credentials are supplied with the
project and no live Google account was used during implementation.

1. Create/select your own Google Cloud project. Enable Gmail, Drive, Sheets and/or
   Calendar APIs, only as needed. Configure the OAuth consent screen and add your
   Google account as a test user while the app is in testing.
2. Create an OAuth **Desktop app** client. Download its client JSON to a private
   location outside source control. Never upload it to the repository.
3. Generate an encryption key in your virtual environment:

   ```bash
   python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

4. Set `GOOGLE_TOKEN_KEY` to that value. Store it separately from the persistent
   data volume and backup it securely. Losing the key requires reauthorizing.
5. From the project directory, run the interactive helper on the desktop/host:

   ```bash
   python scripts/google_oauth.py --client-secret /private/client_secret.json --owner admin --scopes gmail-read gmail-send
   ```

   For Telegram use `--owner tg:123456789` with your actual numeric ID. Owner
   identities do not share OAuth credentials. Sign in and approve the browser
   consent flow. The helper uses loopback redirect and PKCE through
   `google-auth-oauthlib`; do not run an interactive browser inside a container.
6. Set `GOOGLE_ENABLED=true` and restart the service. Missing scopes cause the
   corresponding API call to fail; they are never silently escalated.

Select the smallest scope set for your workflow:

| Helper option | Google scope / capability |
| --- | --- |
| `gmail-read` | `gmail.readonly`, search/read and verify sent messages |
| `gmail-send` | `gmail.send`, send approved email |
| `gmail-draft` | `gmail.compose`, manage drafts and send (Google's broader compose scope) |
| `drive` | `drive.file`, files created by/shared with this app |
| `drive-read-all` | `drive.readonly`, optional broader read access to existing files |
| `sheets` | `spreadsheets`, create/read/update Sheets |
| `calendar-read` | `calendar.events.readonly`, list events |
| `calendar-write` | `calendar.events`, read/create events |

Sending needs both send and read permissions because the agent verifies the SENT
label. Draft creation uses compose. Request `drive-read-all` only if `drive.file`
cannot reach your existing resume: the CLI does not include a Google Picker, and
`drive.file` does not grant access to every existing file simply by knowing its ID.
You can upload the original PDF through Telegram/API instead. Re-run the helper
with the full desired set when changing scopes; it replaces the encrypted token
file for that owner. Google test-mode refresh token lifetime and Workspace admin
restrictions may require periodic re-consent.

Tokens, client identifiers and refresh credentials are Fernet-encrypted in
`DATA_DIR/credentials/<owner-hash>.enc`. Refreshes go only to Google's fixed OAuth
endpoint. POSIX permissions are tightened to owner access; on Windows protect
the directory with your user-only NTFS ACLs. Do not synchronize `.env` or token
files to an untrusted shared/cloud folder. SQLite, uploaded resumes and reports
are not encrypted by this application; use OS/disk protections as appropriate.

Email sending reserves an application/deduplication record before dispatch, stores
the returned message ID, then checks the SENT label. If a timeout or interruption
occurs, the task is uncertain and is not automatically replayed. Inspect Gmail and
the stored message ID before any manual retry. The SENT label confirms that Gmail
accepted the message; it does not prove delivery or that a recruiter read it.

Sheets writes use `RAW` values to avoid interpreting formula-looking input. Event
IDs are deterministic for each task step. Writes verify a read-back response.
Drive uploads verify the returned size; original resume attachments are read
directly from the scoped upload and are not regenerated.

References: [Google desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app),
[Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes),
[Drive scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth).
