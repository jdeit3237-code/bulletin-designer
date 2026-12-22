# Hosting the Bulletin Designer on PythonAnywhere

Host this app on its own PythonAnywhere web app. Free accounts allow one web app; a paid plan is needed if you run more than one. Replace `YOURUSERNAME` throughout.

## 1. Get the code
In a Bash console:
```bash
git clone https://github.com/jdeit3237-code/bulletin-designer.git ~/bulletin-designer
mkdir -p ~/bulletin_data/uploads
```

## 2. Virtualenv and dependencies
```bash
mkvirtualenv bulletin --python=python3.10
pip install -r ~/bulletin-designer/requirements.txt
```
WeasyPrint creates the accessible (PDF/UA tagged) PDFs. PythonAnywhere images normally include Pango; if a PDF download reports that export is unavailable, run `python -c "import weasyprint"` in the console and send the error to PythonAnywhere support or this project.

## 3. Create the web app
Web tab > **Add a new web app** > **Manual configuration** > Python 3.10. Then set:
- Source code: `/home/YOURUSERNAME/bulletin-designer`
- Virtualenv: `/home/YOURUSERNAME/.virtualenvs/bulletin`
- Force HTTPS: **on**

## 4. WSGI file
Replace the file contents with:
```python
import os, sys
sys.path.insert(0, '/home/YOURUSERNAME/bulletin-designer')
os.environ['SECRET_KEY'] = 'paste-a-long-random-string'      # python -c "import secrets;print(secrets.token_hex(32))"
os.environ['BULLETIN_DB'] = '/home/YOURUSERNAME/bulletin_data/bulletin.db'
os.environ['BULLETIN_UPLOADS'] = '/home/YOURUSERNAME/bulletin_data/uploads'
os.environ['BULLETIN_ADMIN_PASSWORD'] = 'choose-a-strong-temporary-password'
# Optional natural-language AI assistant (OpenAI-compatible):
# os.environ['BULLETIN_AI_URL'] = 'https://api.openai.com/v1/chat/completions'
# os.environ['BULLETIN_AI_KEY'] = '...'
from bulletin_designer.app import create_app
application = create_app()
```
Keep `SECRET_KEY` fixed; otherwise everyone is signed out on each restart. The data lives in `~/bulletin_data`, outside the code folder, so updating the code never overwrites it.

## 5. First login
Reload the web app and open `https://YOURUSERNAME.pythonanywhere.com/`. Sign in as `admin` with the temporary password; you will be forced to change it. Then add editors and contributors under **Users**.

## 6. Updating and backups
- Update: `cd ~/bulletin-designer && git pull`, then press **Reload** on the Web tab. Database tables and anniversary migrations (events, parish families/members and RSVP selections, independent Anniversary Page Access and Logo Vote permission, member access links, concepts/votes, teams, volunteer projects/signups) are created automatically when the app reloads. Imported parish members remain **No access** until an administrator grants Anniversary Page Access from `/65th-anniversary/admin`; existing Bulletin roles are preserved.
- Back up `~/bulletin_data` regularly (download `bulletin.db` and `uploads/` from the Files tab).
- Free-tier files and outbound internet are limited; the optional AI assistant needs outbound access to your provider.

### Optional daily iCloud history-photo check
First, sign in as an administrator and save the public Shared Album link under
**65th Anniversary > Photos > Import new photos from iCloud**. Test it once with
the on-page button. Manual imports run in a separate background process so the
browser request does not time out; the page displays live progress and the final
result. Diagnostic output is stored in
`~/bulletin_data/uploads/icloud-history-sync.log`.
The app automatically uses the active virtualenv's Python interpreter. If the
PythonAnywhere web worker cannot expose that path, add this beside the other WSGI
environment settings:

```python
os.environ["BULLETIN_PYTHON"] = "/home/YOURUSERNAME/.virtualenvs/bulletin/bin/python"
```

Then add a daily PythonAnywhere scheduled task:

```bash
cd /home/YOURUSERNAME/bulletin-designer && \
BULLETIN_DB=/home/YOURUSERNAME/bulletin_data/bulletin.db \
BULLETIN_UPLOADS=/home/YOURUSERNAME/bulletin_data/uploads \
/home/YOURUSERNAME/.virtualenvs/bulletin/bin/flask --app bulletin_designer.app sync-icloud-history
```

Each run imports at most 25 new photos whose captions match Birthdays,
Anniversaries, Communion, or Confirmation. Source photo identifiers prevent
duplicates. Imported photos remain private drafts until an administrator reviews
their captions, alternative text, categories, and publication status.

If a previous deployment left the import permanently queued, deploy and reload
the updated app, then refresh the import page; stale queued/running jobs are
automatically changed to a retryable failure. To clear the status explicitly:

```bash
cd /home/YOURUSERNAME/bulletin-designer && \
BULLETIN_DB=/home/YOURUSERNAME/bulletin_data/bulletin.db \
BULLETIN_UPLOADS=/home/YOURUSERNAME/bulletin_data/uploads \
/home/YOURUSERNAME/.virtualenvs/bulletin/bin/flask --app bulletin_designer.app reset-icloud-history-sync
```

To run the pending import immediately from a Bash console:

```bash
cd /home/YOURUSERNAME/bulletin-designer && \
BULLETIN_DB=/home/YOURUSERNAME/bulletin_data/bulletin.db \
BULLETIN_UPLOADS=/home/YOURUSERNAME/bulletin_data/uploads \
/home/YOURUSERNAME/.virtualenvs/bulletin/bin/flask --app bulletin_designer.app sync-icloud-history --limit 100 --include-unorganized
```

## Moving to another host later
1. Admin > Users > **Download backup (.zip)** (database, users, photos, documents in one file).
2. Deploy the app on the new host (any Python 3.9+ host; set `SECRET_KEY`, `BULLETIN_DB`, `BULLETIN_UPLOADS`, install `weasyprint`).
3. Sign in with the temporary admin password, then Admin > Users > **Restore backup** and choose the zip. Everything, including accounts and photos, is restored.
All settings are environment variables and nothing depends on PythonAnywhere, so the same code runs on Railway, Render, a VPS, or Docker.

## Email (invitations and password reset)
Set these in the WSGI file (before the app is imported), using any SMTP account, e.g. Gmail with an App Password:

    os.environ["SMTP_HOST"] = "smtp.gmail.com"
    os.environ["SMTP_PORT"] = "587"
    os.environ["SMTP_USER"] = "you@gmail.com"
    os.environ["SMTP_PASSWORD"] = "app-password"
    os.environ["MAIL_FROM"] = "you@gmail.com"

Without these, no email is sent; the Users page shows the registration link to copy instead.
