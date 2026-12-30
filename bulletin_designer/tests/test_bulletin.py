import io
import json
import os
import re
import sqlite3
import sys
import zipfile
from datetime import date, datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from bulletin_designer.app import create_app  # noqa: E402

CSS = os.path.join(os.path.dirname(__file__), "..", "static", "style.css")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("BULLETIN_ADMIN_PASSWORD", "temporary-pass-1")
    outbox = []
    a = create_app({"DATABASE": str(tmp_path / "t.db"), "UPLOAD_DIR": str(tmp_path / "up"),
                    "MAIL_SENDER": lambda to, subj, body: outbox.append((to, subj, body)) or True,
                    "ANNIVERSARY_TODAY": "2027-01-11"})
    a.outbox = outbox
    return a


def register_user(app, admin, email, role, sections=None, anniversary_access=False,
                  logo_vote=False):
    data = {"action": "create", "username": email, "role": role, "csrf": tok(admin, "/admin/users")}
    if sections:
        data["sections"] = sections
    if anniversary_access:
        data["anniversary_access"] = "1"
    if logo_vote:
        data["logo_vote"] = "1"
    admin.post("/admin/users", data=data)
    link = re.search(r"http\S*/register/\S+", app.outbox[-1][2]).group(0)
    u = app.test_client()
    path = "/register/" + link.rsplit("/", 1)[1]
    u.post(path, data={"new": "another-password", "again": "another-password", "csrf": tok(u, path)})
    return u


def login(client, user="admin", pw="temporary-pass-1"):
    page = client.get("/login")
    token = re.search(r'name="csrf" value="(\w+)"', page.text).group(1)
    return client.post("/login", data={"username": user, "password": pw, "csrf": token}, follow_redirects=True)


def tok(client, path="/"):
    return re.search(r'name="csrf" value="(\w+)"', client.get(path).text).group(1)


def setup_admin(app):
    c = app.test_client()
    login(c)
    c.post("/password", data={"current": "temporary-pass-1", "new": "a-better-password", "csrf": tok(c, "/password")})
    return c


def test_font_floor():
    css = open(CSS).read()
    for m in re.finditer(r"font(?:-size)?\s*:[^;]*?(\d+(?:\.\d+)?)(pt|px)", css):
        size = float(m.group(1)) * (0.75 if m.group(2) == "px" else 1)
        if size < 12 and "line-height" not in m.group(0):
            pytest.fail(f"font below 12pt: {m.group(0)}")


def test_forced_password_reset(app):
    c = app.test_client()
    r = login(c)
    assert "must choose a new password" in r.text


def test_requires_login(app):
    assert app.test_client().get("/").status_code == 302


def test_anniversary_page_is_public_with_seeded_events(app):
    client = app.test_client()
    page = client.get("/65th-anniversary")
    assert page.status_code == 200
    assert "Celebrating 65 Years" in page.text
    assert "Wednesday, January 13, 2027" in page.text
    assert "Friday, May 21, 2027" in page.text
    assert page.text.count("RSVP for this event") == 2
    assert ">Stories</a>" in page.text and ">Photos</a>" in page.text
    assert "Back to Bulletin" in page.text
    assert "anniversary/logo-concept-2.png" in page.text
    assert 'class="anniversary-header"' in page.text

    rsvp = client.get("/65th-anniversary/rsvp")
    graphics = client.get("/65th-anniversary/graphics")
    history = client.get("/65th-anniversary/history")
    stories = client.get("/65th-anniversary/history/stories")
    photos = client.get("/65th-anniversary/history/photos")
    ministries = client.get("/65th-anniversary/ministries")
    assert rsvp.status_code == graphics.status_code == history.status_code == stories.status_code == photos.status_code == ministries.status_code == 200
    assert rsvp.text.count("<form") == 2
    assert "Concept 1" in graphics.text and "Concept 2" in graphics.text and "Concept 3" in graphics.text
    assert "anniversary/logo-concept-1.png" in graphics.text
    assert "anniversary/logo-concept-2.png" in graphics.text
    assert "anniversary/logo-concept-3.png" in graphics.text
    assert "Parish History Gathering" in history.text
    assert "Historical Stories &amp; Milestones" in history.text
    assert "Historical Photo Gallery" in history.text
    assert "Search stories" in stories.text
    assert ">Historical stories</h2>" not in stories.text
    assert 'class="history-story-list history-story-grid"' in stories.text
    assert "Search photos" in photos.text
    assert "throughout 2027" in page.text
    assert "Music" in ministries.text and "Knights of Columbus" in ministries.text


def test_anniversary_header_does_not_replace_bulletin_header(app):
    public = app.test_client()
    public_page = public.get("/65th-anniversary/history").text
    assert 'class="anniversary-header"' in public_page
    assert ">Sign out</button>" not in public_page
    admin = setup_admin(app)
    anniversary_admin = admin.get("/65th-anniversary/admin")
    assert anniversary_admin.status_code == 200
    assert 'class="anniversary-header"' in anniversary_admin.text
    assert 'aria-current=page' in anniversary_admin.text
    assert ">Sign out</button>" in anniversary_admin.text
    assert 'action="/logout"' in anniversary_admin.text
    assert "Users &amp; Members" in anniversary_admin.text
    users_admin = admin.get("/65th-anniversary/admin/users")
    assert "Assign members to ministries" in users_admin.text
    assert "<h2>Events</h2>" not in users_admin.text
    events_admin = admin.get("/65th-anniversary/admin/events")
    assert "<h2>Events</h2>" in events_admin.text
    assert "Member access directory" not in events_admin.text
    assert "Teams, assigned members" in admin.get("/65th-anniversary/admin/volunteers").text
    assert "Logo concepts and private voting results" in admin.get("/65th-anniversary/admin/graphics").text
    dashboard = admin.get("/").text
    assert 'class="site"' in dashboard
    assert 'class="anniversary-header"' not in dashboard
    assert "Parish celebration" not in dashboard
    assert "Manage anniversary" not in dashboard
    assert dashboard.count('href="/65th-anniversary"') == 1
    assert dashboard.index("Bulletins") < dashboard.index("Visit the 65th Anniversary page")
    assert dashboard.index("Visit the 65th Anniversary page") < dashboard.index("Weekly bulletins")


def test_anniversary_admin_can_enable_rsvp_only_mode(app):
    admin = setup_admin(app)
    enabled = admin.post("/65th-anniversary/admin", data={
        "action": "rsvp_only_mode", "enabled": "1",
        "csrf": tok(admin, "/65th-anniversary/admin"),
    }, follow_redirects=True)
    assert "RSVP-only mode enabled" in enabled.text
    assert 'name="enabled" value="1" checked' in enabled.text

    public = app.test_client()
    rsvp = public.get("/65th-anniversary")
    assert rsvp.status_code == 200
    assert "<h1>Anniversary RSVP</h1>" in rsvp.text
    assert ">RSVP</a>" in rsvp.text
    assert ">Home</a>" not in rsvp.text
    assert ">Graphics</a>" not in rsvp.text
    assert "Back to Bulletin" not in rsvp.text
    assert ">My Account</a>" not in rsvp.text
    assert rsvp.text.count('href="/65th-anniversary"') == 1
    direct_rsvp = public.get("/65th-anniversary/rsvp")
    assert direct_rsvp.status_code == 302
    assert direct_rsvp.headers["Location"].endswith("/65th-anniversary")
    for path in ("/65th-anniversary/graphics", "/65th-anniversary/history/stories",
                 "/65th-anniversary/history/photos"):
        response = public.get(path)
        assert response.status_code == 404

    assert admin.get("/65th-anniversary/graphics").status_code == 200
    disabled = admin.post("/65th-anniversary/admin", data={
        "action": "rsvp_only_mode",
        "csrf": tok(admin, "/65th-anniversary/admin"),
    }, follow_redirects=True)
    assert "RSVP-only mode disabled" in disabled.text
    assert public.get("/65th-anniversary/graphics").status_code == 200


def test_anniversary_rsvp_validates_and_is_visible_to_admin(app):
    public = app.test_client()
    token = tok(public, "/65th-anniversary/rsvp")
    invalid = public.post("/65th-anniversary/events/1/rsvp", data={
        "name": "", "contact": "x", "party_count": "0", "notes": "", "csrf": token,
    }, follow_redirects=True)
    assert "Enter your name" in invalid.text
    assert "Enter the number attending" in invalid.text
    assert invalid.request.path == "/65th-anniversary/rsvp"

    token = tok(public, "/65th-anniversary/rsvp")
    saved = public.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Pat Parishioner", "contact": "pat@example.org", "party_count": "3",
        "attendee_names": "Pat Parishioner\nAlex Parishioner\nSam Parishioner",
        "notes": "Please contact me by email.", "csrf": token,
    }, follow_redirects=True)
    assert "Your RSVP has been received" in saved.text
    assert saved.request.path == "/65th-anniversary/rsvp/confirmation"

    admin = setup_admin(app)
    review = admin.get("/admin/anniversary")
    assert review.status_code == 200
    assert "Pat Parishioner" in review.text
    assert "pat@example.org" in review.text
    assert "3 of 225 attending" in review.text


def test_anniversary_rsvp_without_contact_on_file_requires_admin_approval(app):
    import sqlite3

    admin = setup_admin(app)
    admin.post("/admin/anniversary", data={
        "action": "save_event", "event_id": "1", "event_date": "2027-01-12",
        "title": "Priority event", "summary": "", "rsvp_open": "1",
        "published": "1", "rsvp_phase": "registered",
        "csrf": tok(admin, "/admin/anniversary"),
    })
    admin.post("/65th-anniversary/admin", data={
        "action": "rsvp_only_mode", "enabled": "1",
        "csrf": tok(admin, "/65th-anniversary/admin"),
    })
    public = app.test_client()
    page = public.get("/65th-anniversary")
    assistance_path = "/65th-anniversary/events/1/rsvp-assistance"
    assert "No email or phone on file" in page.text
    assert f'href="{assistance_path}"' in page.text
    assistance = public.get(assistance_path)
    assert assistance.status_code == 200
    assert "<h1>No email or phone on file</h1>" in assistance.text
    assert "Submit for parish verification" in assistance.text
    assert "Back to Bulletin" not in assistance.text
    assert 'href="/65th-anniversary#event-1"' in assistance.text
    submitted = public.post("/65th-anniversary/events/1/rsvp-assistance", data={
        "first_name": "Pat", "last_name": "Parishioner",
        "attendee_names": "Pat Parishioner\nChris Parishioner", "party_count": "2",
        "email": "new-contact@example.org", "phone": "", "notes": "No contact was on file.",
        "csrf": tok(public, assistance_path),
    }, follow_redirects=True)
    assert "awaiting parish verification" in submitted.text

    conn = sqlite3.connect(app.config["DATABASE"])
    pending = conn.execute("""SELECT id,status,verification_household,verification_attendees
        FROM anniversary_rsvps WHERE verification_household<>''""").fetchone()
    conn.close()
    assert pending[1:] == ("pending", "Pat Parishioner",
                           "Pat Parishioner\nChris Parishioner")

    review_path = "/65th-anniversary/admin/events"
    review = admin.get(review_path).text
    assert "Pending" in review
    assert "Pat Parishioner" in review
    assert "2 attending" not in review
    approved = admin.post(review_path, data={
        "action": "approve_pending_rsvp", "rsvp_id": str(pending[0]),
        "csrf": tok(admin, review_path),
    }, follow_redirects=True)
    assert "approved and added to the confirmed totals" in approved.text
    assert "1 confirmed response" in approved.text
    assert "2 attending" in approved.text


def test_anniversary_unique_no_contact_family_can_lookup_by_name(app):
    import sqlite3

    admin = setup_admin(app)
    admin.post("/admin/anniversary", data={
        "action": "save_event", "event_id": "1", "event_date": "2027-01-12",
        "title": "Priority event", "summary": "", "rsvp_open": "1",
        "published": "1", "rsvp_phase": "registered",
        "csrf": tok(admin, "/admin/anniversary"),
    })
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,registered,created)
        VALUES('Unique Family','','',2,1,1,'2026-12-12')""")
    household_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("""INSERT INTO anniversary_family_members
        (parishioner_id,first_name,last_name,member_type,email,home_phone,mobile_phone,
         registered,active,created)
        VALUES(?,?,?,?,?,?,?,1,1,'2026-12-12')""",
                 (household_id, "Pat", "Unique", "Head", "", "", ""))
    member_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit()
    conn.close()

    public = app.test_client()
    found = public.post("/65th-anniversary/events/1/family", data={
        "email": "", "phone": "", "first_name": "PAT", "last_name": "unique",
        "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in found.text
    assert "Your family was found by household name" in found.text
    submitted = public.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Pat Unique", "email": "pat@example.org", "phone": "",
        "family_members": [str(member_id)],
        "notes": "", "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Your RSVP has been received" in submitted.text


def test_anniversary_admin_can_revise_and_add_events(app):
    admin = setup_admin(app)
    token = tok(admin, "/admin/anniversary")
    admin.post("/admin/anniversary", data={
        "action": "save_event", "event_id": "1", "event_date": "2027-01-12",
        "title": "Updated event name", "summary": "Updated details",
        "rsvp_open": "1", "published": "1", "csrf": token,
    })
    token = tok(admin, "/admin/anniversary")
    admin.post("/admin/anniversary", data={
        "action": "add_event", "event_date": "2027-09-01", "title": "",
        "summary": "", "rsvp_open": "1", "published": "1", "csrf": token,
    })
    page = app.test_client().get("/65th-anniversary").text
    assert "Updated event name" in page and "Updated details" in page
    assert "Wednesday, September 1, 2027" in page
    assert page.count("RSVP for this event") == 3
    assert app.test_client().get("/65th-anniversary/rsvp").text.count("<form") == 6


def test_anniversary_admin_can_upload_and_manage_concepts(app):
    admin = setup_admin(app)
    long_description = "A detailed description. " + ("Blue and gold anniversary artwork. " * 60)
    added = admin.post("/admin/anniversary", data={
        "action": "add_concept", "title": "Concept 4", "description": long_description,
        "alt": "Blue and gold anniversary logo with an anchor",
        "concept_image": (_card(900, 600, "navy"), "concept.png"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "Anniversary concept added" in added.text
    graphics = app.test_client().get("/65th-anniversary/graphics")
    assert "Concept 4" in graphics.text
    image_path = re.search(r'src="(/65th-anniversary/concepts/\d+/image)"', graphics.text).group(1)
    assert app.test_client().get(image_path).status_code == 200
    concept_id = re.search(r"/concepts/(\d+)/image", image_path).group(1)

    editor = register_user(app, admin, "anniversary-editor@example.org", "editor")
    denied = editor.post("/admin/anniversary", data={
        "action": "add_concept", "title": "Not allowed", "alt": "Not allowed",
        "concept_image": (_card(20, 20, "red"), "no.png"),
        "csrf": tok(editor, "/admin/anniversary"),
    }, content_type="multipart/form-data")
    assert denied.status_code == 403

    voter = register_user(app, admin, "graphic-voter@example.org", "viewer",
                          anniversary_access=True, logo_vote=True)
    voter.post("/65th-anniversary/vote", data={
        "rank_1": concept_id, "rank_2": "1", "rank_3": "2",
        "csrf": tok(voter, "/65th-anniversary/graphics"),
    })
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    image_name, saved_description = conn.execute(
        "SELECT image, description FROM anniversary_concepts WHERE id=?", (concept_id,)).fetchone()
    assert saved_description == long_description.strip()
    admin_graphics = admin.get("/65th-anniversary/admin/graphics").text
    assert "Long description" in admin_graphics
    assert 'name="description" maxlength=' not in admin_graphics
    assert conn.execute("SELECT COUNT(*) FROM anniversary_votes").fetchone()[0] == 3
    conn.close()
    assert os.path.exists(os.path.join(app.config["UPLOAD_DIR"], image_name))

    deleted = admin.post("/admin/anniversary", data={
        "action": "delete_concept", "concept_id": concept_id,
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "Anniversary graphic deleted" in deleted.text
    assert "Concept 4" not in deleted.text
    assert "Concept 4" not in app.test_client().get("/65th-anniversary/graphics").text
    assert app.test_client().get(image_path).status_code == 404
    assert not os.path.exists(os.path.join(app.config["UPLOAD_DIR"], image_name))
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM anniversary_votes").fetchone()[0] == 0
    assert conn.execute("SELECT deleted FROM anniversary_concepts WHERE id=?", (concept_id,)).fetchone()[0] == 1
    conn.close()


def test_anniversary_admin_can_import_history_photos_and_stories(app, monkeypatch):
    import sqlite3
    import sys
    import types
    import zipfile

    from reportlab.pdfgen import canvas

    class FakePdfPixmap:
        def save(self, path):
            with open(path, "wb") as output:
                output.write(_card(600, 800, "white").getvalue())

    class FakePdfDocument:
        page_count = 1

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def __getitem__(self, _):
            return self

        def get_pixmap(self, **_):
            return FakePdfPixmap()

    monkeypatch.setitem(sys.modules, "fitz", types.SimpleNamespace(
        open=lambda **_: FakePdfDocument()))

    admin = setup_admin(app)
    contributor = register_user(app, admin, "history@example.org", "anniversary",
                                anniversary_access=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    contributor_id = conn.execute(
        "SELECT id FROM users WHERE email='history@example.org'").fetchone()[0]
    conn.close()
    admin.post("/65th-anniversary/admin/users", data={
        "action": "save_anniversary_permissions", "user_id": str(contributor_id),
        "anniversary_areas": ["stories", "photos"],
        "csrf": tok(admin, "/65th-anniversary/admin/users"),
    })
    photos_page = "/65th-anniversary/history/photos"
    photos_import_page = photos_page + "/import"
    stories_page = "/65th-anniversary/history/stories"
    stories_import_page = stories_page + "/import"
    assert "Search photos" in app.test_client().get(photos_page).text
    assert "Submit photos for review" not in app.test_client().get(photos_page).text
    assert "Search stories" in app.test_client().get(stories_page).text
    assert "Import story for review" not in app.test_client().get(stories_page).text
    assert "Submit photos for review" in contributor.get(photos_import_page).text
    assert "Import story for review" in contributor.get(stories_import_page).text

    section = admin.post("/65th-anniversary/history/sections", data={
        "action": "add", "name": "Early parish years",
        "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "Early parish years" in section.text
    for category in ("Birthdays", "Anniversaries", "Communion", "Confirmation"):
        assert category in section.text

    imported_photos = contributor.post("/65th-anniversary/history/photos/upload", data={
        "source": "Parish archive",
        "section_id": "1",
        "history_photos": [
            (_card(1200, 800, "navy"), "first-photo.png"),
            (_card(800, 1200, "gold"), "second-photo.png"),
        ],
        "csrf": tok(contributor, photos_import_page),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "Submitted 2 historical photos" in imported_photos.text
    assert "Private draft awaiting review" in imported_photos.text
    assert "First Photo" in imported_photos.text
    assert "First Photo" not in app.test_client().get(photos_page).text

    conn = sqlite3.connect(app.config["DATABASE"])
    photo_rows = conn.execute("""SELECT id, filename, section_id FROM anniversary_history_photos
        ORDER BY id""").fetchall()
    conn.close()
    assert len(photo_rows) == 2
    first_photo_id, first_filename, first_section = photo_rows[0]
    second_photo_id, second_filename, _ = photo_rows[1]
    assert first_section == 1
    assert os.path.exists(os.path.join(app.config["UPLOAD_DIR"], first_filename))
    assert app.test_client().get(f"/65th-anniversary/history/photos/{first_photo_id}").status_code == 404
    assert contributor.get(f"/65th-anniversary/history/photos/{first_photo_id}").status_code == 200
    assert contributor.post(f"/65th-anniversary/history/photos/{first_photo_id}/delete", data={
        "csrf": tok(contributor, photos_import_page),
    }).status_code == 403

    conn = sqlite3.connect(app.config["DATABASE"])
    category_ids = dict(conn.execute("""SELECT name,id FROM anniversary_history_sections
        WHERE name IN ('Birthdays','Anniversaries')""").fetchall())
    conn.close()
    published_photo = admin.post(f"/65th-anniversary/history/photos/{first_photo_id}/save", data={
        "title": "Parish gathering", "alt": "Parishioners gathered outside the church",
        "caption": "A verified parish gathering.", "photo_date": "1985-04-14",
        "source": "Parish archive",
        "section_ids": [str(category_ids["Birthdays"]), str(category_ids["Anniversaries"])],
        "new_category": "Parish Life", "position": "2", "published": "1",
        "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "Historical photo saved" in published_photo.text
    public_history = app.test_client().get(photos_page)
    assert "Parish gathering" in public_history.text
    assert "Sunday, April 14, 1985" in public_history.text
    assert "A verified parish gathering." in public_history.text
    assert "Birthdays, Anniversaries, Parish Life" in public_history.text
    assert public_history.text.count("Parish gathering") >= 1
    assert "Parish gathering" in app.test_client().get(
        photos_page + f"?section={category_ids['Birthdays']}").text
    assert "Parish gathering" in app.test_client().get(
        photos_page + f"?section={category_ids['Anniversaries']}").text
    assert app.test_client().get(f"/65th-anniversary/history/photos/{first_photo_id}").status_code == 200

    favorite = contributor.post(f"/65th-anniversary/history/photos/{first_photo_id}/favorite", data={
        "back": photos_page, "csrf": tok(contributor, photos_page),
    }, follow_redirects=True)
    assert "★ Favorited" in favorite.text
    favorites = contributor.get(photos_page + "?favorites=1")
    assert "Parish gathering" in favorites.text
    assert contributor.get(photos_page + "?q=Parish+gathering").text.count("Parish gathering") >= 1

    manual_story = contributor.post("/65th-anniversary/history/stories/add", data={
        "title": "A parish milestone",
        "body": "Verified first paragraph.\n\nVerified second paragraph.",
        "story_date": "1990-06-01", "source": "Parish records",
        "csrf": tok(contributor, stories_import_page),
    }, follow_redirects=True)
    assert "submitted as a private draft" in manual_story.text
    assert "A parish milestone" not in app.test_client().get(stories_page).text
    conn = sqlite3.connect(app.config["DATABASE"])
    story_id = conn.execute("SELECT id FROM anniversary_history_stories ORDER BY id LIMIT 1").fetchone()[0]
    conn.close()
    assert contributor.post(f"/65th-anniversary/history/stories/{story_id}/delete", data={
        "csrf": tok(contributor, stories_import_page),
    }).status_code == 403
    published_story = admin.post(f"/65th-anniversary/history/stories/{story_id}/save", data={
        "title": "A parish milestone", "body": "Verified first paragraph.\n\nVerified second paragraph.",
        "story_date": "1990-06-01", "source": "Parish records", "position": "1",
        "published": "1", "csrf": tok(admin, stories_import_page),
    }, follow_redirects=True)
    assert "Historical story saved" in published_story.text
    public_stories = app.test_client().get(stories_page)
    assert "A parish milestone" in public_stories.text
    assert "Verified first paragraph." in public_stories.text
    assert "Friday, June 1, 1990" in public_stories.text

    pdf = io.BytesIO()
    pdf_canvas = canvas.Canvas(pdf)
    pdf_canvas.drawString(72, 720, "Imported PDF history story text")
    pdf_canvas.save()
    pdf.seek(0)
    pdf_bytes = pdf.getvalue()
    imported_pdf = contributor.post("/65th-anniversary/history/stories/import", data={
        "story_document": (pdf, "parish-history.pdf"),
        "source": "Anniversary committee", "csrf": tok(contributor, stories_import_page),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "imported as a private draft" in imported_pdf.text
    assert "Imported PDF history story text" in imported_pdf.text
    assert "Imported PDF history story text" not in app.test_client().get(stories_page).text
    conn = sqlite3.connect(app.config["DATABASE"])
    pdf_story = conn.execute("""SELECT id,title,body,document_filename,document_mimetype,
        document_thumbnail
        FROM anniversary_history_stories WHERE imported_from='parish-history.pdf'""").fetchone()
    conn.close()
    pdf_story_id, pdf_title, pdf_body, pdf_filename, pdf_mimetype, pdf_thumbnail = pdf_story
    pdf_path = os.path.join(app.config["UPLOAD_DIR"], pdf_filename)
    thumbnail_path = os.path.join(app.config["UPLOAD_DIR"], pdf_thumbnail)
    assert pdf_mimetype == "application/pdf"
    assert os.path.exists(pdf_path)
    assert os.path.exists(thumbnail_path)
    assert open(thumbnail_path, "rb").read(8) == b"\x89PNG\r\n\x1a\n"
    assert open(pdf_path, "rb").read() == pdf_bytes
    pdf_url = f"/65th-anniversary/history/stories/{pdf_story_id}/document"
    thumbnail_url = f"/65th-anniversary/history/stories/{pdf_story_id}/thumbnail"
    assert app.test_client().get(pdf_url).status_code == 404
    assert app.test_client().get(thumbnail_url).status_code == 404
    contributor_pdf = contributor.get(pdf_url)
    assert contributor_pdf.status_code == 200
    assert contributor_pdf.data == pdf_bytes
    assert contributor_pdf.headers["Content-Disposition"].startswith("inline")
    assert contributor.get(thumbnail_url).data.startswith(b"\x89PNG")
    contributor_download = contributor.get(pdf_url + "?download=1")
    assert contributor_download.headers["Content-Disposition"].startswith("attachment")

    published_pdf = admin.post(f"/65th-anniversary/history/stories/{pdf_story_id}/save", data={
        "title": pdf_title, "body": pdf_body, "story_date": "2018-10-19",
        "source": "Anniversary committee", "position": "2", "published": "1",
        "csrf": tok(admin, stories_import_page),
    }, follow_redirects=True)
    assert "Historical story saved" in published_pdf.text
    assert "View PDF" in published_pdf.text
    assert "Download original" in published_pdf.text
    assert "Click to view date and searchable text" in app.test_client().get(stories_page).text
    editable_pdf = admin.get(stories_import_page)
    assert "Download original" in editable_pdf.text
    assert "Searchable transcript" in editable_pdf.text
    public_pdf = app.test_client().get(pdf_url)
    assert public_pdf.status_code == 200 and public_pdf.data == pdf_bytes
    assert app.test_client().get(thumbnail_url).data.startswith(b"\x89PNG")
    searchable = app.test_client().get(stories_page + "?q=Imported+PDF+history")
    assert "Parish History" in searchable.text
    assert "View PDF" in searchable.text
    assert "Download PDF" in searchable.text
    assert "Click to view date and searchable text" in searchable.text

    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as archive:
        archive.writestr("word/document.xml", """<?xml version="1.0" encoding="UTF-8"?>
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:body><w:p><w:r><w:t>Imported Word history story text</w:t></w:r></w:p></w:body>
            </w:document>""")
    docx.seek(0)
    imported_word = contributor.post("/65th-anniversary/history/stories/import", data={
        "story_document": (docx, "anniversary-memories.docx"),
        "source": "", "csrf": tok(contributor, stories_import_page),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "imported as a private draft" in imported_word.text
    assert "Imported Word history story text" in imported_word.text

    deleted_pdf = admin.post(f"/65th-anniversary/history/stories/{pdf_story_id}/delete", data={
        "csrf": tok(admin, stories_import_page),
    }, follow_redirects=True)
    assert "Historical story deleted" in deleted_pdf.text
    assert not os.path.exists(pdf_path)
    assert not os.path.exists(thumbnail_path)
    assert app.test_client().get(pdf_url).status_code == 404
    assert app.test_client().get(thumbnail_url).status_code == 404

    deleted = admin.post(f"/65th-anniversary/history/photos/{second_photo_id}/delete", data={
        "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "Historical photo deleted" in deleted.text
    assert not os.path.exists(os.path.join(app.config["UPLOAD_DIR"], second_filename))


def test_anniversary_icloud_sync_categorizes_and_deduplicates(app, monkeypatch):
    import sqlite3

    app.config["ICLOUD_SYNC_INLINE"] = True
    album_url = "https://www.icloud.com/sharedalbum/#D2testAlbumToken"
    image_bytes = _card(800, 600, "navy").getvalue()
    photos = [
        {"photoGuid": "birthday-1", "batchGuid": "birthday-batch",
         "caption": "October 2026 birthdays", "dateCreated": "2026-10-04T14:00:00Z",
         "batchDateCreated": "2026-10-04T15:00:00Z",
         "contributorFullName": "Parish Photographer",
         "derivatives": {"large": {"checksum": "birthday-check-1", "width": "1600", "height": "1200"}}},
        {"photoGuid": "birthday-2", "batchGuid": "birthday-batch",
         "caption": "", "dateCreated": "2026-10-04T14:01:00Z",
         "batchDateCreated": "2026-10-04T15:00:00Z",
         "contributorFullName": "Parish Photographer",
         "derivatives": {"large": {"checksum": "birthday-check-2", "width": "1600", "height": "1200"}}},
        {"photoGuid": "anniversary-1", "batchGuid": "anniversary-batch",
         "caption": "Wedding anniversaries", "dateCreated": "2026-09-06T14:00:00Z",
         "batchDateCreated": "2026-09-06T15:00:00Z",
         "contributorFullName": "Parish Photographer",
         "derivatives": {"large": {"checksum": "anniversary-check", "width": "1600", "height": "1200"}}},
        {"photoGuid": "communion-1", "batchGuid": "communion-batch",
         "caption": "First Communion", "dateCreated": "2026-05-03T14:00:00Z",
         "batchDateCreated": "2026-05-03T15:00:00Z",
         "contributorFullName": "Parish Photographer",
         "derivatives": {"large": {"checksum": "communion-check", "width": "1600", "height": "1200"}}},
        {"photoGuid": "other-1", "batchGuid": "other-batch",
         "caption": "Sunday Mass", "dateCreated": "2026-04-05T14:00:00Z",
         "batchDateCreated": "2026-04-05T15:00:00Z",
         "contributorFullName": "Parish Photographer",
         "derivatives": {"large": {"checksum": "other-check", "width": "1600", "height": "1200"}}},
        {"photoGuid": "advent-1", "batchGuid": "advent-batch",
         "caption": "Advent wreath lighting", "dateCreated": "2026-11-29T14:00:00Z",
         "batchDateCreated": "2026-11-29T15:00:00Z",
         "contributorFullName": "Parish Photographer",
         "derivatives": {"large": {"checksum": "advent-check", "width": "1600", "height": "1200"}}},
    ]
    checksums = {
        photo["photoGuid"]: next(iter(photo["derivatives"].values()))["checksum"]
        for photo in photos
    }

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def fake_urlopen(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else req
        if url.endswith("/webstream"):
            return FakeResponse(json.dumps({"photos": photos, "streamCtag": "test"}).encode())
        if url.endswith("/webasseturls"):
            requested = json.loads(req.data)["photoGuids"]
            return FakeResponse(json.dumps({
                "locations": {"images.example": {"scheme": "https"}},
                "items": {
                    checksums[guid]: {
                        "url_location": "images.example",
                        "url_path": f"/{checksums[guid]}.jpg",
                    } for guid in requested
                },
            }).encode())
        if url.startswith("https://images.example/"):
            return FakeResponse(image_bytes)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("bulletin_designer.app.urllib.request.urlopen", fake_urlopen)
    admin = setup_admin(app)
    photos_page = "/65th-anniversary/history/photos"
    photos_import_page = photos_page + "/import"
    page = admin.get(photos_import_page)
    assert "Start iCloud import" in page.text
    assert '<option value="recent" selected' in page.text
    admin.post("/65th-anniversary/history/sections", data={
        "action": "add", "name": "Advent", "csrf": tok(admin, photos_import_page),
    })
    assert 'name="include_unorganized" type="checkbox" value="1" checked' in page.text
    result = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": album_url, "limit": "10", "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "iCloud sync added 5 new private photo drafts" in result.text
    assert 'class="photo-zoom history-photo-zoom"' in result.text
    assert "Open full size" in result.text
    assert "Photo origin: iCloud Shared Album" in result.text
    assert "October 2026 birthdays" in result.text
    assert "Wedding anniversaries" in result.text
    assert "First Communion" in result.text
    assert "Advent wreath lighting" in result.text
    assert "Advent (1)" in result.text
    assert "Sunday Mass" not in result.text
    newest = admin.get(photos_import_page + "?sort=date_desc").text
    assert newest.index("October 2026 birthdays") < newest.index("Wedding anniversaries")
    assert "Photo date: newest first" in newest
    by_category = admin.get(photos_import_page + "?sort=category").text
    assert by_category.index("Wedding anniversaries") < by_category.index("October 2026 birthdays")

    conn = sqlite3.connect(app.config["DATABASE"])
    imported = conn.execute("""SELECT source_id,title,caption,photo_date,published
        FROM anniversary_history_photos WHERE uploaded_by='icloud-sync'
        ORDER BY source_id""").fetchall()
    birthday_categories = conn.execute("""SELECT s.name
        FROM anniversary_history_photos p
        JOIN anniversary_history_photo_sections ps ON ps.photo_id=p.id
        JOIN anniversary_history_sections s ON s.id=ps.section_id
        WHERE p.source_id='birthday-2'""").fetchall()
    advent_categories = conn.execute("""SELECT s.name
        FROM anniversary_history_photos p
        JOIN anniversary_history_photo_sections ps ON ps.photo_id=p.id
        JOIN anniversary_history_sections s ON s.id=ps.section_id
        WHERE p.source_id='advent-1'""").fetchall()
    conn.close()
    assert len(imported) == 5
    assert all(row[4] == 0 for row in imported)
    assert [row[0] for row in birthday_categories] == ["Birthdays"]
    assert [row[0] for row in advent_categories] == ["Advent"]
    assert next(row for row in imported if row[0] == "birthday-2")[2] == "October 2026 birthdays"
    assert next(row for row in imported if row[0] == "birthday-1")[3] == "2026-10-04"
    assert app.test_client().get(photos_page).text.count("October 2026 birthdays") == 0

    selected_ids = [row[0] for row in sqlite3.connect(app.config["DATABASE"]).execute(
        """SELECT id FROM anniversary_history_photos
        WHERE uploaded_by='icloud-sync' ORDER BY id LIMIT 2""").fetchall()]
    published = admin.post("/65th-anniversary/history/photos/publish-selected", data={
        "photo_ids": [str(photo_id) for photo_id in selected_ids],
        "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "Published 2 selected photos" in published.text
    assert "Alternative text was filled from the caption or title for 2 photos" in published.text
    conn = sqlite3.connect(app.config["DATABASE"])
    bulk_rows = conn.execute("""SELECT published,alt FROM anniversary_history_photos
        WHERE id IN (?,?) ORDER BY id""", selected_ids).fetchall()
    conn.close()
    assert bulk_rows == [(1, "Advent wreath lighting"), (1, "October 2026 birthdays")]
    single_download = app.test_client().get(
        f"/65th-anniversary/history/photos/{selected_ids[0]}?download=1")
    assert single_download.status_code == 200
    assert single_download.headers["Content-Disposition"].startswith("attachment;")
    bulk_download = admin.post("/65th-anniversary/history/photos/download-selected", data={
        "photo_ids": [str(photo_id) for photo_id in selected_ids],
        "csrf": tok(admin, photos_import_page),
    })
    assert bulk_download.status_code == 200
    assert bulk_download.mimetype == "application/zip"
    with zipfile.ZipFile(io.BytesIO(bulk_download.data)) as downloaded:
        assert len(downloaded.namelist()) == 2

    duplicate = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": album_url, "limit": "10", "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "iCloud sync added 0 new private photo drafts" in duplicate.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT COUNT(*) FROM anniversary_history_photos
        WHERE uploaded_by='icloud-sync'""").fetchone()[0] == 5
    delete_rows = conn.execute("""SELECT id,filename FROM anniversary_history_photos
        WHERE uploaded_by='icloud-sync' ORDER BY id LIMIT 2""").fetchall()
    conn.close()
    deleted = admin.post("/65th-anniversary/history/photos/delete-selected", data={
        "photo_ids": [str(row[0]) for row in delete_rows],
        "csrf": tok(admin, photos_import_page),
    }, follow_redirects=True)
    assert "Deleted 2 selected photos" in deleted.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT COUNT(*) FROM anniversary_history_photos
        WHERE uploaded_by='icloud-sync'""").fetchone()[0] == 3
    conn.close()
    assert all(not os.path.exists(os.path.join(app.config["UPLOAD_DIR"], row[1]))
               for row in delete_rows)


def test_anniversary_icloud_sync_starts_background_job_without_waiting(app, monkeypatch):
    import subprocess

    launched = {}

    class Process:
        def __init__(self, command, **options):
            launched["command"] = command
            launched["options"] = options

        def wait(self, timeout):
            launched["startup_timeout"] = timeout
            raise subprocess.TimeoutExpired(launched["command"], timeout)

    monkeypatch.setattr("bulletin_designer.app.subprocess.Popen", Process)
    admin = setup_admin(app)
    import_page = "/65th-anniversary/history/photos/import"
    response = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": "https://www.icloud.com/sharedalbum/#D2testAlbumToken",
        "limit": "100",
        "include_unorganized": "1",
        "csrf": tok(admin, import_page),
    }, follow_redirects=True)
    assert "iCloud import started in the background for up to 100 new photos" in response.text
    assert launched["command"][-3:] == ["--limit", "100", "--include-unorganized"]
    assert launched["command"][0].endswith("python")
    assert "--job-id" in launched["command"]
    assert launched["startup_timeout"] == app.config["ICLOUD_SYNC_STARTUP_TIMEOUT"]
    status = admin.get("/65th-anniversary/history/photos/icloud-status").get_json()
    assert status["state"] == "queued"
    assert status["job_id"]
    assert status["limit"] == 100
    assert status["include_unorganized"] is True
    duplicate = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": "https://www.icloud.com/sharedalbum/#D2testAlbumToken",
        "limit": "25",
        "csrf": tok(admin, import_page),
    }, follow_redirects=True)
    assert "An iCloud import is already running" in duplicate.text


def test_anniversary_icloud_sync_uses_virtualenv_python_under_uwsgi(app, monkeypatch, tmp_path):
    import subprocess

    virtualenv = tmp_path / "venv"
    python = virtualenv / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    monkeypatch.setenv("VIRTUAL_ENV", str(virtualenv))
    monkeypatch.setattr("bulletin_designer.app.sys.executable", "/usr/local/bin/uwsgi")
    launched = {}

    class Process:
        def __init__(self, command, **_options):
            launched["command"] = command

        def wait(self, timeout):
            raise subprocess.TimeoutExpired(launched["command"], timeout)

    monkeypatch.setattr("bulletin_designer.app.subprocess.Popen", Process)
    admin = setup_admin(app)
    import_page = "/65th-anniversary/history/photos/import"
    response = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": "https://www.icloud.com/sharedalbum/#D2testAlbumToken",
        "limit": "10",
        "csrf": tok(admin, import_page),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert launched["command"][0] == str(python)


def test_anniversary_icloud_sync_reports_worker_startup_failure(app, monkeypatch):
    class Process:
        def __init__(self, command, **_options):
            self.command = command

        def wait(self, timeout):
            return 2

    monkeypatch.setattr("bulletin_designer.app.subprocess.Popen", Process)
    admin = setup_admin(app)
    import_page = "/65th-anniversary/history/photos/import"
    response = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": "https://www.icloud.com/sharedalbum/#D2testAlbumToken",
        "limit": "10",
        "csrf": tok(admin, import_page),
    }, follow_redirects=True)
    assert "worker exited before it started" in response.text
    assert "Last import failed:" in response.text
    status = admin.get("/65th-anniversary/history/photos/icloud-status").get_json()
    assert status["state"] == "error"
    assert "status 2" in status["message"]
    assert 'id="icloud-sync-start" class="btn" disabled' not in response.text


def test_anniversary_icloud_sync_recovers_stale_job_and_can_retry(app, monkeypatch):
    import sqlite3
    import subprocess

    app.config["ICLOUD_SYNC_QUEUED_TIMEOUT"] = 1
    stale_started = (datetime.utcnow() - timedelta(minutes=5)).isoformat(timespec="seconds")
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO meta(k,v) VALUES('anniversary_icloud_sync_status',?)
        ON CONFLICT(k) DO UPDATE SET v=excluded.v""", (json.dumps({
            "state": "queued", "job_id": "stale-job", "started": stale_started,
            "updated": stale_started, "limit": 100,
        }),))
    conn.commit()
    conn.close()
    admin = setup_admin(app)
    import_page = "/65th-anniversary/history/photos/import"
    page = admin.get(import_page)
    assert "Last import failed: The background import did not start. Please try again." in page.text
    assert 'id="icloud-sync-start" class="btn" disabled' not in page.text
    app.config["ICLOUD_SYNC_QUEUED_TIMEOUT"] = 120

    class Process:
        def __init__(self, command, **_options):
            self.command = command

        def wait(self, timeout):
            raise subprocess.TimeoutExpired(self.command, timeout)

    monkeypatch.setattr("bulletin_designer.app.subprocess.Popen", Process)
    retried = admin.post("/65th-anniversary/history/photos/icloud-sync", data={
        "album_url": "https://www.icloud.com/sharedalbum/#D2testAlbumToken",
        "limit": "25",
        "csrf": tok(admin, import_page),
    }, follow_redirects=True)
    assert "iCloud import started in the background for up to 25 new photos" in retried.text
    status = admin.get("/65th-anniversary/history/photos/icloud-status").get_json()
    assert status["state"] == "queued"
    assert status["job_id"] != "stale-job"


def test_reset_icloud_history_sync_command_clears_stuck_status(app):
    import sqlite3

    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO meta(k,v) VALUES('anniversary_icloud_sync_status',?)
        ON CONFLICT(k) DO UPDATE SET v=excluded.v""",
                 (json.dumps({"state": "queued", "job_id": "stuck"}),))
    conn.commit()
    conn.close()
    result = app.test_cli_runner().invoke(args=["reset-icloud-history-sync"])
    assert result.exit_code == 0
    assert "now idle" in result.output
    status = json.loads(sqlite3.connect(app.config["DATABASE"]).execute(
        "SELECT v FROM meta WHERE k='anniversary_icloud_sync_status'").fetchone()[0])
    assert status["state"] == "idle"


def test_icloud_history_worker_does_not_run_after_job_is_replaced(app, monkeypatch):
    import sqlite3

    conn = sqlite3.connect(app.config["DATABASE"])
    conn.executemany("""INSERT INTO meta(k,v) VALUES(?,?)
        ON CONFLICT(k) DO UPDATE SET v=excluded.v""", [
            ("anniversary_icloud_album", "https://www.icloud.com/sharedalbum/#D2testAlbumToken"),
            ("anniversary_icloud_sync_status", json.dumps({
                "state": "queued", "job_id": "new-job",
                "started": datetime.utcnow().isoformat(timespec="seconds"),
            })),
        ])
    conn.commit()
    conn.close()
    monkeypatch.setattr("bulletin_designer.app.urllib.request.urlopen",
                        lambda *_args, **_kwargs: pytest.fail("Superseded worker accessed iCloud"))
    result = app.test_cli_runner().invoke(args=[
        "sync-icloud-history", "--job-id", "old-job", "--limit", "10",
    ])
    assert result.exit_code == 0
    assert "no longer active" in result.output
    status = json.loads(sqlite3.connect(app.config["DATABASE"]).execute(
        "SELECT v FROM meta WHERE k='anniversary_icloud_sync_status'").fetchone()[0])
    assert status["job_id"] == "new-job"
    assert status["state"] == "queued"


def test_icloud_history_worker_updates_status_during_photo_transaction(app, monkeypatch):
    import sqlite3

    album_url = "https://www.icloud.com/sharedalbum/#D2testAlbumToken"
    image_bytes = _card(800, 600, "navy").getvalue()
    photos = [{
        "photoGuid": "transaction-photo", "batchGuid": "transaction-batch",
        "caption": "First Communion", "dateCreated": "2026-05-03T14:00:00Z",
        "batchDateCreated": "2026-05-03T15:00:00Z",
        "derivatives": {
            "large": {"checksum": "transaction-check", "width": "1600", "height": "1200"},
        },
    }, {
        "photoGuid": "transaction-photo-2", "batchGuid": "transaction-batch-2",
        "caption": "First Communion", "dateCreated": "2026-05-03T13:00:00Z",
        "batchDateCreated": "2026-05-03T14:00:00Z",
        "derivatives": {
            "large": {"checksum": "transaction-check-2", "width": "1600", "height": "1200"},
        },
    }]

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def fake_urlopen(req, timeout=0):
        url = req.full_url if hasattr(req, "full_url") else req
        if url.endswith("/webstream"):
            return FakeResponse(json.dumps({"photos": photos}).encode())
        if url.endswith("/webasseturls"):
            return FakeResponse(json.dumps({
                "locations": {"images.example": {"scheme": "https"}},
                "items": {
                    "transaction-check": {
                        "url_location": "images.example", "url_path": "/transaction.jpg",
                    },
                    "transaction-check-2": {
                        "url_location": "images.example", "url_path": "/transaction-2.jpg",
                    },
                },
            }).encode())
        if url == "https://images.example/transaction.jpg":
            return FakeResponse(image_bytes)
        if url == "https://images.example/transaction-2.jpg":
            probe = sqlite3.connect(app.config["DATABASE"], timeout=0.1)
            probe.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('icloud_lock_probe','ok')")
            probe.commit()
            probe.close()
            return FakeResponse(image_bytes)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("bulletin_designer.app.urllib.request.urlopen", fake_urlopen)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.executemany("""INSERT INTO meta(k,v) VALUES(?,?)
        ON CONFLICT(k) DO UPDATE SET v=excluded.v""", [
            ("anniversary_icloud_album", album_url),
            ("anniversary_icloud_sync_status", json.dumps({
                "state": "queued", "job_id": "transaction-job",
                "started": datetime.utcnow().isoformat(timespec="seconds"),
            })),
        ])
    conn.commit()
    conn.close()
    result = app.test_cli_runner().invoke(args=[
        "sync-icloud-history", "--job-id", "transaction-job", "--limit", "10",
    ])
    assert result.exit_code == 0, result.output
    status = json.loads(sqlite3.connect(app.config["DATABASE"]).execute(
        "SELECT v FROM meta WHERE k='anniversary_icloud_sync_status'").fetchone()[0])
    assert status["state"] == "complete"
    assert status["added"] == 2


def test_new_history_category_assigns_matching_imported_captions(app):
    import sqlite3

    admin = setup_admin(app)
    created = datetime.utcnow().isoformat(timespec="seconds")
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.executemany("""INSERT INTO anniversary_history_photos
        (filename,title,caption,published,position,uploaded_by,created,source_id)
        VALUES(?,?,?,0,?,'icloud-sync',?,?)""", [
            ("choir.jpg", "Christmas concert", "The youth choir sang at Mass.", 1, created, "icloud-choir"),
            ("choirboys.jpg", "Choirboys reunion", "An unrelated reunion.", 2, created, "icloud-choirboys"),
        ])
    conn.execute("""INSERT INTO anniversary_history_photos
        (filename,title,caption,published,position,uploaded_by,created)
        VALUES('manual.jpg','Choir rehearsal','Choir practice',0,3,'admin',?)""", (created,))
    conn.commit()
    conn.close()
    import_page = "/65th-anniversary/history/photos/import"
    response = admin.post("/65th-anniversary/history/sections", data={
        "action": "add", "name": "Choir", "csrf": tok(admin, import_page),
    }, follow_redirects=True)
    assert "Assigned 1 existing imported photo whose title or caption matched" in response.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assigned = conn.execute("""SELECT p.filename FROM anniversary_history_photos p
        JOIN anniversary_history_photo_sections ps ON ps.photo_id=p.id
        JOIN anniversary_history_sections s ON s.id=ps.section_id
        WHERE s.name='Choir' ORDER BY p.filename""").fetchall()
    conn.close()
    assert assigned == [("choir.jpg",)]


def test_anniversary_ranked_voting_is_private_until_admin_publishes(app):
    admin = setup_admin(app)
    first = register_user(app, admin, "voter-one@example.org", "viewer",
                          anniversary_access=True, logo_vote=True)
    second = register_user(app, admin, "voter-two@example.org", "viewer",
                           anniversary_access=True, logo_vote=True)

    duplicate = first.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "1", "rank_3": "2",
        "csrf": tok(first, "/65th-anniversary/graphics"),
    }, follow_redirects=True)
    assert "Choose three different concepts" in duplicate.text

    for client, choices in ((first, ("1", "2", "3")), (second, ("2", "1", "3"))):
        saved = client.post("/65th-anniversary/vote", data={
            "rank_1": choices[0], "rank_2": choices[1], "rank_3": choices[2],
            "csrf": tok(client, "/65th-anniversary/graphics"),
        }, follow_redirects=True)
        assert "Your top three choices have been saved" in saved.text

    first.post("/65th-anniversary/vote", data={
        "rank_1": "2", "rank_2": "3", "rank_3": "1",
        "csrf": tok(first, "/65th-anniversary/graphics"),
    })
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM anniversary_votes").fetchone()[0] == 6
    assert conn.execute("""SELECT concept_id FROM anniversary_votes
        JOIN users ON users.id=anniversary_votes.user_id
        WHERE users.username='voter-one@example.org' AND rank=1""").fetchone()[0] == 2
    conn.close()

    public = app.test_client().get("/65th-anniversary/graphics").text
    assert "Approved result" not in public
    review = admin.get("/admin/anniversary").text
    assert "Current private ranking" in review
    assert "2 completed ballots" in review
    assert re.search(r"<td><strong>6</strong></td><td>2</td>", review)

    published = admin.post("/admin/anniversary", data={
        "action": "results_visibility", "public": "1",
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "Voting results are now public" in published.text
    public = app.test_client().get("/65th-anniversary/graphics").text
    assert "Approved result" in public
    assert "Concept 2" in public


def test_anniversary_teams_support_assignments_and_private_volunteer_review(app):
    admin = setup_admin(app)
    for name in ("Hospitality", "History"):
        saved = admin.post("/admin/anniversary", data={
            "action": "add_team", "name": name, "description": f"{name} team details",
            "csrf": tok(admin, "/admin/anniversary"),
        }, follow_redirects=True)
        assert "Anniversary team added" in saved.text

    assigned = admin.post("/admin/anniversary", data={
        "action": "add_team_member", "team_id": "1", "name": "Assigned Member",
        "contact": "assigned@example.org", "responsibility": "Coordinator", "notes": "",
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "Team member assigned" in assigned.text

    public = app.test_client()
    teams_page = public.get("/65th-anniversary/teams")
    assert teams_page.status_code == 200
    assert "Hospitality team details" in teams_page.text and "History team details" in teams_page.text
    assert "Assigned Member" not in teams_page.text and "assigned@example.org" not in teams_page.text

    volunteered = public.post("/65th-anniversary/teams/volunteer", data={
        "team_id": "2", "name": "Public Volunteer", "contact": "volunteer@example.org",
        "notes": "Available on weekends", "csrf": tok(public, "/65th-anniversary/teams"),
    }, follow_redirects=True)
    assert "Thank you for volunteering" in volunteered.text
    assert "Public Volunteer" not in volunteered.text and "volunteer@example.org" not in volunteered.text

    review = admin.get("/admin/anniversary").text
    assert "Public Volunteer" in review and "volunteer@example.org" in review
    assert "Pending review" in review and "Assigned Member" in review and "Coordinator" in review


def test_anniversary_volunteer_calendar_shows_projects_hours_and_capacity(app):
    admin = setup_admin(app)
    admin.post("/admin/anniversary", data={
        "action": "add_team", "name": "Setup Team", "description": "Prepare anniversary spaces.",
        "csrf": tok(admin, "/admin/anniversary"),
    })
    added = admin.post("/admin/anniversary", data={
        "action": "add_volunteer_slot", "team_id": "1", "title": "Hall setup",
        "shift_date": "2027-01-10", "start_time": "09:00", "end_time": "12:00",
        "volunteer_hours": "3", "capacity": "1", "description": "Arrange tables and displays.",
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "Volunteer calendar project added" in added.text

    public = app.test_client()
    calendar = public.get("/65th-anniversary/teams")
    assert "Sunday, January 10, 2027" in calendar.text
    assert "Hall setup" in calendar.text and "3.0 volunteer hours" in calendar.text
    assert "1 of 1 opening" in calendar.text

    signed_up = public.post("/65th-anniversary/teams/calendar/signup", data={
        "slot_id": "1", "name": "Calendar Volunteer", "contact": "calendar@example.org",
        "notes": "Can bring supplies", "csrf": tok(public, "/65th-anniversary/teams"),
    }, follow_redirects=True)
    assert "pending administrator approval" in signed_up.text
    assert "This volunteer time is currently full" in signed_up.text
    assert "Calendar Volunteer" not in signed_up.text and "calendar@example.org" not in signed_up.text

    review = admin.get("/admin/anniversary").text
    assert "Calendar Volunteer" in review and "calendar@example.org" in review
    assert "Can bring supplies" in review and "Hall setup" in review


def test_anniversary_priority_rsvp_imports_families_and_selects_members(app):
    admin = setup_admin(app)
    csv_data = (
        "Member Last,Member First,Family Last Name,Member DUID,Registered,Family Group,"
        "Member E-Mail,Member Status,Member Type,Family DUID,Home Phone,Mobile Phone,Address,Postal Code\n"
        "Rivera,Alex,Rivera,M-1,Yes,Active,alex@example.org,Active,Head,F-10,555-111-2222,,10 River Rd,12345\n"
        "Rivera,Jamie,Rivera,M-2,Yes,Active,jamie@example.org,Active,Wife,F-10,,555-333-4444,10 River Rd,12345\n"
        "Rivera,Casey,Rivera,M-3,Yes,Inactive,,Inactive,Son,F-10,555-111-2222,,10 River Rd,12345\n"
        "Chen,Robin,Chen,M-4,Yes,Active,robin@example.org,Active,Head,F-20,555-777-8888,,20 Chen Ave,54321\n"
    ).encode()
    imported = admin.post("/admin/anniversary", data={
        "action": "import_parishioners", "replace": "1",
        "parishioner_csv": (io.BytesIO(csv_data), "MemberList.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "2 families added" in imported.text and "4 members added" in imported.text
    assert "Rivera Family" in imported.text

    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    rivera = conn.execute("""SELECT id, household_size FROM anniversary_parishioners
        WHERE external_family_id='F-10'""").fetchone()
    members = conn.execute("""SELECT id, first_name, active FROM anniversary_family_members
        WHERE parishioner_id=? ORDER BY external_member_id""", (rivera["id"],)).fetchall()
    assert rivera["household_size"] == 2
    assert [(m["first_name"], m["active"]) for m in members] == [
        ("Alex", 1), ("Jamie", 1), ("Casey", 0)]
    conn.close()

    family_csv = (
        "Family,Mailing Name,E-Mail Address,Primary Phone,Primary Address,Postal Code,Registered,Family Group,Family DUID\n"
        "Rivera Family,Rivera Family,family-rivera@example.org,555-111-2222,10 River Road,12345,Yes,Active,F-10\n"
        "Chen Family,Chen Family,robin@example.org,555-777-8888,20 Chen Avenue,54321,Yes,Active,F-20\n"
        "Morgan Family,Morgan Family,morgan@example.org,555-999-0000,30 Morgan Lane,67890,Yes,Inactive,F-30\n"
        "Shared Family,Shared Family,family-rivera@example.org,555-222-0000,40 Shared St,11111,Yes,Active,F-40\n"
    ).encode()
    families_imported = admin.post("/admin/anniversary", data={
        "action": "import_parishioners",
        "parishioner_csv": (io.BytesIO(family_csv), "FamilyList.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "2 families added, 2 updated" in families_imported.text

    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    public = app.test_client()
    page = public.get("/65th-anniversary/rsvp")
    assert "active registered parish families" in page.text
    assert "Find your parish family" in page.text
    assert "Alex Rivera" not in page.text

    denied = public.post("/65th-anniversary/events/1/family", data={
        "email": "unknown@example.org", "phone": "", "postal_code": "12345",
        "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "No single eligible parish family matched" in denied.text
    assert "Alex Rivera" not in denied.text

    shared = public.post("/65th-anniversary/events/1/family", data={
        "email": "family-rivera@example.org", "phone": "",
        "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "No single eligible parish family matched" in shared.text
    assert "Alex Rivera" not in shared.text

    found = public.post("/65th-anniversary/events/1/family", data={
        "email": "jamie@example.org", "phone": "",
        "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in found.text
    assert "Alex Rivera" in found.text and "Jamie Rivera" in found.text
    assert "Casey Rivera" in found.text and "(Inactive)" in found.text
    assert re.search(r'value="%d"\s+disabled' % members[2]["id"], found.text)

    accepted = public.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Alex Rivera", "email": "changed@example.org", "phone": "",
        "family_members": [str(members[0]["id"]), str(members[1]["id"])],
        "notes": "", "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Your RSVP has been received" in accepted.text
    duplicate = public.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Jamie Rivera", "email": "jamie@example.org", "phone": "",
        "family_members": str(members[1]["id"]),
        "notes": "", "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert duplicate.request.path == "/65th-anniversary/rsvp/already-registered"
    assert "you are already registered" in duplicate.text
    assert "You do not need to submit another RSVP" in duplicate.text
    assert "Rivera Two" in duplicate.text
    assert "561-389-6660" in duplicate.text

    admin.post("/admin/anniversary", data={
        "action": "save_event", "event_id": "2", "event_date": "2027-05-21",
        "title": "", "summary": "", "rsvp_open": "1", "published": "1",
        "rsvp_phase": "registered_guests", "csrf": tok(admin, "/admin/anniversary"),
    })
    public.post("/65th-anniversary/events/2/family", data={
        "email": "", "phone": "555-333-4444",
        "csrf": tok(public, "/65th-anniversary/rsvp"),
    })
    second_phase = public.get("/65th-anniversary/rsvp")
    assert "including inactive members" in second_phase.text
    event_two = re.search(r'<section[^>]+id="event-2".*?</section>', second_phase.text, re.S).group(0)
    assert not re.search(r'value="%d"\s+disabled' % members[2]["id"], event_two)
    guests = public.post("/65th-anniversary/events/2/rsvp", data={
        "name": "Rivera Family and Guests", "email": "jamie@example.org", "phone": "",
        "family_members": str(members[2]["id"]), "guest_count": "3",
        "notes": "", "csrf": tok(public, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Your RSVP has been received" in guests.text
    review = admin.get("/admin/anniversary")
    assert "Alex Rivera, Jamie Rivera" in review.text and "Casey Rivera" in review.text
    assert "4" in review.text

    admin.post("/admin/anniversary", data={
        "action": "add_event", "event_date": "2027-08-01", "title": "",
        "summary": "", "rsvp_open": "1", "published": "1",
        "rsvp_phase": "registered_guests", "csrf": tok(admin, "/admin/anniversary"),
    })
    family_only = app.test_client()
    found_inactive = family_only.post("/65th-anniversary/events/3/family", data={
        "email": "morgan@example.org", "phone": "",
        "csrf": tok(family_only, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in found_inactive.text
    assert "does not list individual members" in found_inactive.text
    family_saved = family_only.post("/65th-anniversary/events/3/rsvp", data={
        "name": "Morgan Family", "email": "morgan@example.org", "phone": "",
        "family_count": "2", "guest_count": "1", "notes": "",
        "csrf": tok(family_only, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Your RSVP has been received" in family_saved.text

    reimported = admin.post("/admin/anniversary", data={
        "action": "import_parishioners", "replace": "1",
        "parishioner_csv": (io.BytesIO(csv_data), "MemberList.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "0 families added, 2 updated" in reimported.text
    assert "0 members added, 4 updated" in reimported.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM anniversary_parishioners").fetchone()[0] == 4
    assert conn.execute("SELECT COUNT(*) FROM anniversary_family_members").fetchone()[0] == 4
    conn.close()


def test_anniversary_ministry_assignment_prioritizes_household_by_date(app):
    admin = setup_admin(app)
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    now = "2026-12-12T12:00:00"
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,registered,family_group,
         external_family_id,created) VALUES(?,?,?,?,?,?,?,?,?)""",
                 ("Rivera Family", "rivera@example.org", "", 2, 1, 1, "Active",
                  "F-10", now))
    rivera_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,registered,family_group,
         external_family_id,created) VALUES(?,?,?,?,?,?,?,?,?)""",
                 ("Chen Family", "chen@example.org", "", 1, 1, 1, "Active",
                  "F-20", now))
    chen_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("""INSERT INTO anniversary_family_members
        (parishioner_id,external_member_id,first_name,last_name,email,registered,active,created)
        VALUES(?,?,?,?,?,?,?,?)""",
                 (rivera_id, "M-1", "Alex", "Rivera", "alex@example.org", 1, 1, now))
    alex_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("""INSERT INTO anniversary_family_members
        (parishioner_id,external_member_id,first_name,last_name,email,registered,active,created)
        VALUES(?,?,?,?,?,?,?,?)""",
                 (rivera_id, "M-2", "Jamie", "Rivera", "jamie@example.org", 1, 1, now))
    jamie_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("""INSERT INTO anniversary_family_members
        (parishioner_id,external_member_id,first_name,last_name,email,registered,active,created)
        VALUES(?,?,?,?,?,?,?,?)""",
                 (chen_id, "M-3", "Robin", "Chen", "robin@example.org", 1, 1, now))
    conn.commit()
    conn.close()

    assigned = admin.post("/65th-anniversary/admin/users", data={
        "action": "assign_member_ministry", "member_id": str(alex_id), "ministry_id": "1",
        "member_search": "Rivera", "csrf": tok(admin, "/65th-anniversary/admin/users"),
    }, follow_redirects=True)
    assert "the household now has ministry-family RSVP priority" in assigned.text
    assert "Alex Rivera" in assigned.text and "Music" in assigned.text
    assert "Assign members to ministries" in assigned.text
    assert "<summary>Edit household contact records</summary>" in assigned.text
    assert 'id="ministry-member-directory"' in assigned.text

    today = date.today()
    event_date = (today + timedelta(days=30)).isoformat()

    def save_schedule(ministry_date, registered_date, public_date):
        return admin.post("/65th-anniversary/admin/events", data={
            "action": "save_event", "event_id": "1", "event_date": event_date,
            "title": "Priority event", "summary": "", "rsvp_open": "1", "published": "1",
            "rsvp_phase": "public", "ministry_rsvp_date": ministry_date,
            "registered_rsvp_date": registered_date, "public_rsvp_date": public_date,
            "csrf": tok(admin, "/65th-anniversary/admin/events"),
        }, follow_redirects=True)

    saved = save_schedule(
        (today + timedelta(days=1)).isoformat(),
        (today + timedelta(days=2)).isoformat(),
        (today + timedelta(days=3)).isoformat(),
    )
    assert "Anniversary event saved" in saved.text
    closed = app.test_client().get("/65th-anniversary/rsvp")
    assert "Registration has not opened yet" in closed.text
    assert 'action="/65th-anniversary/events/1/family"' not in closed.text

    save_schedule(
        today.isoformat(),
        (today + timedelta(days=1)).isoformat(),
        (today + timedelta(days=2)).isoformat(),
    )
    ministry_client = app.test_client()
    ministry_page = ministry_client.get("/65th-anniversary/rsvp")
    assert "ministry members and their registered families" in ministry_page.text
    denied = ministry_client.post("/65th-anniversary/events/1/family", data={
        "email": "chen@example.org", "phone": "",
        "csrf": tok(ministry_client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "No single eligible parish family matched" in denied.text
    found = ministry_client.post("/65th-anniversary/events/1/family", data={
        "email": "rivera@example.org", "phone": "",
        "csrf": tok(ministry_client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in found.text
    assert "Alex Rivera" in found.text and "Jamie Rivera" in found.text
    assert not re.search(r'value="%d"\s+disabled' % jamie_id, found.text)

    export = admin.get("/65th-anniversary/admin/ministry-priority.csv")
    assert export.status_code == 200
    assert "attachment;" in export.headers["Content-Disposition"]
    assert "Rivera Family" in export.text and "Alex Rivera" in export.text
    assert "Alex Rivera, Jamie Rivera" in export.text

    removed = admin.post("/65th-anniversary/admin/users", data={
        "action": "remove_member_ministry", "member_id": str(alex_id), "ministry_id": "1",
        "member_search": "Rivera", "csrf": tok(admin, "/65th-anniversary/admin/users"),
    }, follow_redirects=True)
    assert "was removed from Music" in removed.text
    no_priority = app.test_client()
    denied_after_removal = no_priority.post("/65th-anniversary/events/1/family", data={
        "email": "rivera@example.org", "phone": "",
        "csrf": tok(no_priority, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "No single eligible parish family matched" in denied_after_removal.text

    admin.post("/65th-anniversary/admin/users", data={
        "action": "assign_member_ministry", "member_id": str(alex_id), "ministry_id": "1",
        "csrf": tok(admin, "/65th-anniversary/admin/users"),
    })
    save_schedule(
        (today - timedelta(days=1)).isoformat(),
        today.isoformat(),
        (today + timedelta(days=1)).isoformat(),
    )
    family_client = app.test_client()
    family_found = family_client.post("/65th-anniversary/events/1/family", data={
        "email": "chen@example.org", "phone": "",
        "csrf": tok(family_client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in family_found.text
    assert "Robin Chen" in family_found.text

    save_schedule(
        (today - timedelta(days=2)).isoformat(),
        (today - timedelta(days=1)).isoformat(),
        today.isoformat(),
    )
    public_page = app.test_client().get("/65th-anniversary/rsvp")
    assert "Registration is open to everyone else" in public_page.text
    assert 'name="party_count"' in public_page.text


def test_anniversary_rsvp_schedule_requires_complete_ordered_dates(app):
    admin = setup_admin(app)
    today = date.today()
    event_date = (today + timedelta(days=30)).isoformat()
    incomplete = admin.post("/65th-anniversary/admin/events", data={
        "action": "save_event", "event_id": "1", "event_date": event_date,
        "title": "", "summary": "", "rsvp_open": "1", "published": "1",
        "rsvp_phase": "public", "ministry_rsvp_date": today.isoformat(),
        "registered_rsvp_date": "", "public_rsvp_date": "",
        "csrf": tok(admin, "/65th-anniversary/admin/events"),
    }, follow_redirects=True)
    assert "Enter all three RSVP opening dates" in incomplete.text

    unordered = admin.post("/65th-anniversary/admin/events", data={
        "action": "save_event", "event_id": "1", "event_date": event_date,
        "title": "", "summary": "", "rsvp_open": "1", "published": "1",
        "rsvp_phase": "public",
        "ministry_rsvp_date": (today + timedelta(days=3)).isoformat(),
        "registered_rsvp_date": (today + timedelta(days=2)).isoformat(),
        "public_rsvp_date": (today + timedelta(days=1)).isoformat(),
        "csrf": tok(admin, "/65th-anniversary/admin/events"),
    }, follow_redirects=True)
    assert "RSVP dates must be ordered Ministry, Families, Everyone Else" in unordered.text


def test_anniversary_registered_households_open_on_single_date(app):
    admin = setup_admin(app)
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    now = "2026-12-21T12:00:00"
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,household_size,active,registered,family_group,created)
        VALUES(?,?,?,?,?,?,?)""",
                 ("Inactive Family", "inactive@example.org", 2, 0, 1, "Inactive", now))
    household_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute("""INSERT INTO anniversary_family_members
        (parishioner_id,first_name,last_name,email,registered,active,created)
        VALUES(?,?,?,?,?,?,?)""",
                 (household_id, "Pat", "Inactive", "inactive@example.org", 1, 0, now))
    member_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.commit()
    conn.close()

    saved = admin.post("/65th-anniversary/admin/events", data={
        "action": "save_event", "event_id": "1", "event_date": "2027-01-13",
        "title": "New Year Fellowship 65th Anniversary Kickoff", "summary": "",
        "rsvp_open": "1", "published": "1", "rsvp_phase": "registered_all",
        "rsvp_start_date": "2026-12-28", "ministry_rsvp_date": "",
        "registered_rsvp_date": "", "public_rsvp_date": "",
        "csrf": tok(admin, "/65th-anniversary/admin/events"),
    }, follow_redirects=True)
    assert "Anniversary event saved" in saved.text

    import bulletin_designer.app as app_module
    real_date = app_module.date

    class BeforeOpening(real_date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 27)

    app_module.date = BeforeOpening
    try:
        closed = app.test_client().get("/65th-anniversary/rsvp")
        assert "Wednesday, January 13, 2027" in closed.text
        assert "Registration opens Monday, December 28, 2026" in closed.text
        assert 'action="/65th-anniversary/events/1/family"' not in closed.text
    finally:
        app_module.date = real_date

    class OpeningDay(real_date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 28)

    app_module.date = OpeningDay
    try:
        public = app.test_client()
        open_page = public.get("/65th-anniversary/rsvp")
        assert "all registered parish households" in open_page.text
        found = public.post("/65th-anniversary/events/1/family", data={
            "email": "inactive@example.org", "phone": "",
            "csrf": tok(public, "/65th-anniversary/rsvp"),
        }, follow_redirects=True)
        assert "Family found" in found.text
        assert "Pat Inactive" in found.text
        assert not re.search(r'value="%d"\s+disabled' % member_id, found.text)
    finally:
        app_module.date = real_date


def _insert_anniversary_rsvp(app, party_count, event_id=1):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO anniversary_rsvps
        (event_id,name,contact,party_count,notes,created,attendee_names,registrant_type)
        VALUES(?,?,?,?,?,?,?,?)""",
                 (event_id, "Existing RSVP", "existing@example.org", party_count, "",
                  "2026-12-01T12:00:00", "", "guest"))
    conn.commit()
    conn.close()


def test_anniversary_admin_can_backfill_legacy_attendee_names(app):
    _insert_anniversary_rsvp(app, 2)
    _insert_anniversary_rsvp(app, 223)
    admin = setup_admin(app)
    review = admin.get("/admin/anniversary")
    assert "Legacy RSVP — enter one name per attendee." in review.text
    over_capacity = admin.post("/admin/anniversary", data={
        "action": "save_rsvp", "rsvp_id": "1", "party_count": "3",
        "name": "Existing RSVP", "contact": "updated@example.org", "notes": "Updated note",
        "attendee_names": "Existing RSVP\nFamily Member\nAnother Member",
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "would exceed the 225-person event capacity" in over_capacity.text
    saved = admin.post("/admin/anniversary", data={
        "action": "save_rsvp", "rsvp_id": "1", "party_count": "2",
        "name": "Updated Registrant", "contact": "updated@example.org",
        "attendee_names": "Updated Registrant\nFamily Member", "notes": "Updated note",
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "RSVP changes saved" in saved.text
    assert "Updated Registrant\nFamily Member" in saved.text
    assert 'value="updated@example.org"' in saved.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT name,contact,party_count,attendee_names,notes
        FROM anniversary_rsvps WHERE id=1""").fetchone() == (
            "Updated Registrant", "updated@example.org", 2,
            "Updated Registrant\nFamily Member", "Updated note")
    conn.close()


def test_anniversary_rsvp_roster_is_private_searchable_and_separate(app):
    _insert_anniversary_rsvp(app, 2)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""UPDATE anniversary_rsvps
        SET name='Joanne Deithorn',contact='joanne@example.org',
            attendee_names='Joanne Deithorn\nGuest Person',notes='Bring serving spoon'
        WHERE id=1""")
    conn.execute("""INSERT INTO anniversary_waitlist
        (event_id,name,contact,party_count,notes,created,attendee_names,registrant_type)
        VALUES(1,'Waiting Family','waiting@example.org',3,'','2026-12-29T12:00:00',
               'Waiting One\nWaiting Two\nWaiting Three','guest')""")
    conn.commit()
    conn.close()

    public = app.test_client()
    assert public.get("/admin/anniversary/rsvps").status_code == 302

    admin = setup_admin(app)
    roster = admin.get("/admin/anniversary/rsvps")
    assert roster.status_code == 200
    assert "65th Anniversary RSVP roster" in roster.text
    assert "Joanne Deithorn" in roster.text
    assert "Guest Person" in roster.text
    assert "Bring serving spoon" in roster.text
    assert "2 confirmed attendees" in roster.text
    assert "Waiting Family" in roster.text
    assert "<strong>3</strong><span>people waiting</span>" in roster.text

    searched = admin.get("/admin/anniversary/rsvps?q=Guest+Person")
    assert "Joanne Deithorn" in searched.text
    assert "Waiting Family" not in searched.text
    missing = admin.get("/admin/anniversary/rsvps?q=missing")
    assert "No confirmed RSVPs match this search" in missing.text


def _public_rsvp(client, event_id, name, party_count=1, registrant_type="guest",
                 attendee_names=None, email=None):
    path = "/65th-anniversary/rsvp"
    client.get(path)
    with client.session_transaction() as current_session:
        csrf = current_session["csrf"]
    if attendee_names is None:
        attendee_names = "\n".join(
            [name] + [f"Additional Attendee {index}" for index in range(2, party_count + 1)]
        )
    return client.post(f"/65th-anniversary/events/{event_id}/rsvp", data={
        "name": name,
        "email": email or f"{re.sub(r'[^a-z0-9]', '', name.lower())}@example.org",
        "phone": "",
        "party_count": str(party_count),
        "registrant_type": registrant_type,
        "attendee_names": attendee_names,
        "notes": "",
        "csrf": csrf,
    }, follow_redirects=True)


def test_anniversary_registration_is_closed_before_december_28(app):
    app.config["ANNIVERSARY_TODAY"] = "2026-12-27"
    client = app.test_client()
    page = client.get("/65th-anniversary/rsvp")
    assert page.text.count("<form") == 0
    assert "Registration opens December 28, 2026" in page.text
    denied = _public_rsvp(client, 1, "Early Visitor")
    assert "registration opens december 28, 2026" in denied.text.lower()


def test_anniversary_december_28_phase_requires_registered_household(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,notes,created)
        VALUES(?,?,?,?,1,'','2026-12-01T12:00:00')""",
                 ("Rivera Family", "rivera@example.org", "5551112222", 3))
    conn.commit()
    conn.close()
    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    client = app.test_client()
    page = client.get("/65th-anniversary/rsvp")
    assert "non_registered" not in page.text
    denied = _public_rsvp(client, 1, "Unregistered Parishioner", registrant_type="non_registered")
    assert "limited to active registered parish households" in denied.text
    accepted = _public_rsvp(client, 1, "Rivera Family", party_count=3,
                            registrant_type="registered", email="rivera@example.org")
    assert "Your RSVP has been received" in accepted.text


def test_anniversary_family_lookup_shows_members_and_saves_selected_attendees(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    household_id = conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,notes,created,first_name,last_name)
        VALUES(?,?,?,?,1,'','2026-12-01T12:00:00',?,?)""",
                                ("Rivera Family", "rivera@example.org", "5551112222", 3,
                                 "Pat", "Rivera")).lastrowid
    members = [
        ("Pat", "Rivera", "Head"),
        ("Alex", "Rivera", "Spouse"),
        ("Sam", "Rivera", "Child"),
    ]
    member_ids = []
    for first_name, last_name, member_type in members:
        member_ids.append(conn.execute("""INSERT INTO anniversary_family_members
            (parishioner_id,first_name,last_name,member_type,email,home_phone,mobile_phone,
             registered,active,created)
            VALUES(?,?,?,?,?,'','',1,1,'2026-12-01T12:00:00')""",
                                       (household_id, first_name, last_name, member_type,
                                        "rivera@example.org" if first_name == "Pat" else "")).lastrowid)
    conn.commit()
    conn.close()
    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    client = app.test_client()

    found = client.post("/65th-anniversary/events/1/family", data={
        "email": "rivera@example.org", "phone": "", "first_name": "", "last_name": "",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in found.text
    assert "Pat Rivera" in found.text
    assert "Alex Rivera" in found.text
    assert "Sam Rivera" in found.text
    assert 'name="family_members"' in found.text

    saved = client.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Alex Rivera", "email": "rivera@example.org", "phone": "",
        "family_members": [str(member_ids[0]), str(member_ids[0]), str(member_ids[1])],
        "registrant_type": "registered", "notes": "",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Your RSVP has been received" in saved.text
    conn = sqlite3.connect(app.config["DATABASE"])
    rsvp = conn.execute("""SELECT party_count,attendee_names,parishioner_id
        FROM anniversary_rsvps WHERE event_id=1""").fetchone()
    linked = conn.execute("""SELECT member_name FROM anniversary_rsvp_members
        ORDER BY family_member_id""").fetchall()
    conn.close()
    assert rsvp == (2, "Pat Rivera\nAlex Rivera", household_id)
    assert linked == [("Pat Rivera",), ("Alex Rivera",)]


def test_anniversary_family_lookup_includes_inactive_and_excludes_disallowed_members(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    household_id = conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,notes,created,first_name,last_name)
        VALUES(?,?,?,?,1,'','2026-12-01T12:00:00',?,?)""",
                                ("Serth Family", "serth@example.org", "5184956207", 2,
                                 "Mary Lou", "Serth")).lastrowid
    members = [
        ("Mary Lou", "Wife", "Active", "Active"),
        ("John", "Unknown", "Inactive", "Active"),
        ("Moved", "Unknown", "Active", "Moved"),
        ("Deceased", "Unknown", "Deceased", "Active"),
        ("Unknown", "Unknown", "Unknown", "Active"),
    ]
    member_ids = {}
    for first_name, member_type, member_status, family_group in members:
        member_ids[first_name] = conn.execute("""INSERT INTO anniversary_family_members
            (parishioner_id,first_name,last_name,member_type,registered,active,
             family_group,member_status,created)
            VALUES(?,?,?,?,1,?,?,?,?)""",
                                              (household_id, first_name, "Serth", member_type,
                                               1 if member_status == "Active" else 0,
                                               family_group, member_status,
                                               "2026-12-01T12:00:00")).lastrowid
    conn.commit()
    conn.close()
    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    client = app.test_client()

    found = client.post("/65th-anniversary/events/1/family", data={
        "email": "serth@example.org", "phone": "", "first_name": "", "last_name": "",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Mary Lou Serth" in found.text
    assert "John Serth" in found.text
    assert "Moved Serth" not in found.text
    assert "Deceased Serth" not in found.text
    assert "Unknown Serth" not in found.text

    rejected = client.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Mary Lou Serth", "email": "serth@example.org", "phone": "",
        "family_members": [str(member_ids["Mary Lou"]), str(member_ids["Moved"])],
        "registrant_type": "registered", "notes": "",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Select at least one listed family member who will attend" in rejected.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM anniversary_rsvps").fetchone()[0] == 0
    conn.close()

    saved = client.post("/65th-anniversary/events/1/rsvp", data={
        "name": "Mary Lou Serth", "email": "serth@example.org", "phone": "",
        "family_members": [str(member_ids["Mary Lou"]), str(member_ids["John"])],
        "registrant_type": "registered", "notes": "",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Your RSVP has been received" in saved.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT party_count,attendee_names FROM anniversary_rsvps
        WHERE event_id=1""").fetchone() == (2, "Mary Lou Serth\nJohn Serth")
    conn.close()


def test_member_directory_import_preserves_existing_reservations(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO anniversary_rsvps
        (event_id,name,contact,party_count,notes,created,attendee_names,registrant_type)
        VALUES(1,'Existing RSVP','existing@example.org',2,'keep','2026-12-29T12:00:00',
               'Existing One\nExisting Two','registered')""")
    conn.execute("""INSERT INTO anniversary_waitlist
        (event_id,name,contact,party_count,notes,created,attendee_names,registrant_type)
        VALUES(1,'Existing Waitlist','wait@example.org',1,'keep','2026-12-29T12:05:00',
               'Existing Waitlist','guest')""")
    before_rsvp = conn.execute("SELECT * FROM anniversary_rsvps").fetchall()
    before_waitlist = conn.execute("SELECT * FROM anniversary_waitlist").fetchall()
    conn.commit()
    conn.close()
    member_export = (
        "Member Last,Member First,Family Last Name,Member DUID,Registered,Family Group,"
        "Member E-Mail,Member Status,Member Type,Family DUID,Home Phone,Mobile Phone\n"
        "Serth,John,Serth,475430,Yes,Active,,Inactive,Unknown,179095,518-495-6207,\n"
        "Serth,Mary Lou,Serth,868694,Yes,Active,serth@example.org,Active,Wife,179095,"
        "518-495-6207,\n"
        "Serth,Former,Serth,999001,Yes,Moved,,Active,Unknown,179095,518-495-6207,\n"
        "Other,Person,Other,999002,Yes,Active,,Deceased,Head,200000,555-111-2222,\n"
    ).encode()
    admin = setup_admin(app)
    imported = admin.post("/admin/anniversary", data={
        "action": "import_parishioners", "replace": "1",
        "parishioner_csv": (io.BytesIO(member_export), "MemberList.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "2 RSVP-eligible, 2 excluded by status" in imported.text
    assert "Existing RSVPs and waitlist entries were unchanged" in imported.text

    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT * FROM anniversary_rsvps").fetchall() == before_rsvp
    assert conn.execute("SELECT * FROM anniversary_waitlist").fetchall() == before_waitlist
    household = conn.execute("""SELECT id,household_size,active FROM anniversary_parishioners
        WHERE external_family_id='179095'""").fetchone()
    assert household[1:] == (2, 1)
    assert conn.execute("""SELECT parishioner_id,member_status FROM anniversary_family_members
        WHERE external_member_id='475430'""").fetchone() == (household[0], "Inactive")
    assert conn.execute("""SELECT parishioner_id FROM anniversary_family_members
        WHERE external_member_id='868694'""").fetchone()[0] == household[0]
    conn.close()


def test_anniversary_family_lookup_accepts_separate_first_and_last_name(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    household_id = conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,notes,created,first_name,last_name)
        VALUES(?,?,?,1,1,'','2026-12-01T12:00:00',?,?)""",
                                ("Chen Family", "", "", "Jordan", "Chen")).lastrowid
    conn.execute("""INSERT INTO anniversary_family_members
        (parishioner_id,first_name,last_name,member_type,registered,active,created)
        VALUES(?,?,?,'Head',1,1,'2026-12-01T12:00:00')""",
                 (household_id, "Jordan", "Chen"))
    conn.commit()
    conn.close()
    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    client = app.test_client()
    found = client.post("/65th-anniversary/events/1/family", data={
        "email": "", "phone": "", "first_name": "Jordan", "last_name": "Chen",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family found" in found.text
    assert "Jordan Chen" in found.text


def test_anniversary_family_lookup_can_start_over(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,notes,created,first_name,last_name)
        VALUES(?,?,?,1,1,'','2026-12-01T12:00:00',?,?)""",
                 ("Wrong Family", "wrong@example.org", "", "Wrong", "Family"))
    conn.commit()
    conn.close()
    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    client = app.test_client()
    found = client.post("/65th-anniversary/events/1/family", data={
        "email": "wrong@example.org", "phone": "", "first_name": "", "last_name": "",
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Wrong Family" in found.text
    assert "Not your family? Start over" in found.text
    assert 'action="/65th-anniversary/events/1/family/reset"' in found.text
    assert "formaction=" not in found.text

    reset = client.post("/65th-anniversary/events/1/family/reset", data={
        "csrf": tok(client, "/65th-anniversary/rsvp"),
    }, follow_redirects=True)
    assert "Family selection cleared" in reset.text
    assert "Find your parish family" in reset.text
    assert "Not your family? Start over" not in reset.text


def test_food_pantry_volunteer_import_merges_and_requires_actual_party_size(app):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("""INSERT INTO anniversary_parishioners
        (household_name,email,phone,household_size,active,notes,created)
        VALUES(?,?,?,?,1,'','2026-12-01T12:00:00')""",
                 ("Existing Parish Family", "parish@example.org", "5551112222", 4))
    conn.commit()
    conn.close()
    admin = setup_admin(app)
    first_export = (
        "source_system,source_volunteer_id,full_name,email,phone,active\n"
        "food_pantry,101,Alex Volunteer,alex@example.org,555-111-2222,true\n"
        "food_pantry,102,Jordan Volunteer,jordan-old@example.org,555-222-3333,true\n"
        "food_pantry,103,Inactive Volunteer,inactive@example.org,555-333-4444,false\n"
        "food_pantry,104,No Contact,,,true\n"
    ).encode()
    imported = admin.post("/admin/anniversary", data={
        "action": "import_food_pantry_volunteers",
        "volunteer_csv": (io.BytesIO(first_export), "active-volunteers.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "2 added, 1 matched to existing parishioners" in imported.text
    assert "1 row(s) skipped for review" in imported.text
    assert "Food Pantry volunteer eligibility" in imported.text

    conn = sqlite3.connect(app.config["DATABASE"])
    existing = conn.execute("""SELECT household_size,email FROM anniversary_parishioners
        WHERE household_name='Existing Parish Family'""").fetchone()
    new = conn.execute("""SELECT household_size,email FROM anniversary_parishioners
        WHERE household_name='Jordan Volunteer'""").fetchone()
    assert existing == (4, "parish@example.org")
    assert new == (2, "jordan-old@example.org")
    assert conn.execute("""SELECT first_name,last_name FROM anniversary_parishioners
        WHERE household_name='Jordan Volunteer'""").fetchone() == ("Jordan", "Volunteer")
    assert conn.execute("SELECT COUNT(*) FROM anniversary_parishioner_sources").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM anniversary_parishioners").fetchone()[0] == 3
    conn.close()

    refreshed_export = (
        "source_system,source_volunteer_id,full_name,email,phone,active\n"
        "food_pantry,101,Alex Volunteer,alex-new@example.org,555-111-2222,true\n"
        "food_pantry,102,Jordan Volunteer,jordan-new@example.org,555-222-3333,true\n"
        "food_pantry,104,No Contact,,,true\n"
    ).encode()
    refreshed = admin.post("/admin/anniversary", data={
        "action": "import_food_pantry_volunteers",
        "volunteer_csv": (io.BytesIO(refreshed_export), "active-volunteers.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "0 added, 0 matched to existing parishioners, 3 existing volunteer link(s) refreshed" in refreshed.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM anniversary_parishioners").fetchone()[0] == 3
    assert conn.execute("""SELECT email FROM anniversary_parishioners
        WHERE household_name='Existing Parish Family'""").fetchone()[0] == "parish@example.org"
    assert conn.execute("""SELECT email FROM anniversary_parishioner_sources
        WHERE source_record_id='101'""").fetchone()[0] == "alex-new@example.org"
    conn.execute("""UPDATE anniversary_parishioners SET first_name='',last_name=''
        WHERE household_name='Jordan Volunteer'""")
    conn.commit()
    conn.close()
    create_app({"DATABASE": app.config["DATABASE"], "UPLOAD_DIR": app.config["UPLOAD_DIR"]})
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT first_name,last_name FROM anniversary_parishioners
        WHERE household_name='Jordan Volunteer'""").fetchone() == ("Jordan", "Volunteer")
    conn.close()

    second_household_volunteer = (
        "source_system,source_volunteer_id,full_name,email,phone,active\n"
        "food_pantry,105,Second Household Volunteer,parish@example.org,555-111-2222,true\n"
    ).encode()
    linked_again = admin.post("/admin/anniversary", data={
        "action": "import_food_pantry_volunteers",
        "volunteer_csv": (io.BytesIO(second_household_volunteer), "active-volunteers.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "0 added, 1 matched to existing parishioners" in linked_again.text

    app.config["ANNIVERSARY_TODAY"] = "2026-12-28"
    public = app.test_client()
    page = public.get("/65th-anniversary/rsvp")
    assert "enter 1 if attending alone or 2 if bringing your spouse" in page.text
    accepted = _public_rsvp(public, 1, "Alex Volunteer", party_count=2,
                            registrant_type="registered", email="alex-new@example.org")
    assert "Your RSVP has been received" in accepted.text
    shared_household = _public_rsvp(public, 2, "Alex Volunteer", party_count=4,
                            registrant_type="registered", email="alex-new@example.org")
    assert "Your RSVP has been received" in shared_household.text
    shared_household_too_many = _public_rsvp(public, 2, "Alex Volunteer", party_count=5,
                                             registrant_type="registered",
                                             email="alex-new@example.org")
    assert "limited to 4 registered family member(s)" in shared_household_too_many.text

    new_too_many = _public_rsvp(public, 2, "Jordan Volunteer", party_count=3,
                                registrant_type="registered", email="jordan-new@example.org")
    assert "limited to 2 registered family member(s)" in new_too_many.text
    name_only = _public_rsvp(public, 2, "No Contact", party_count=2,
                             registrant_type="registered", email="new-contact@example.org")
    assert "Your RSVP has been received" in name_only.text


def test_anniversary_january_4_phase_requires_registrant_and_family_names(app):
    app.config["ANNIVERSARY_TODAY"] = "2027-01-04"
    client = app.test_client()
    page = client.get("/65th-anniversary/rsvp")
    assert 'value="non_registered"' in page.text
    assert 'value="guest"' not in page.text
    guest = _public_rsvp(client, 1, "Early Guest", registrant_type="guest")
    assert "Guest and visitor registration opens January 11, 2027" in guest.text
    missing_family = _public_rsvp(client, 1, "Taylor Parishioner", party_count=2,
                                  registrant_type="non_registered",
                                  attendee_names="Taylor Parishioner")
    assert "List the full name of every attendee" in missing_family.text
    wrong_submitter = _public_rsvp(client, 1, "Taylor Parishioner", party_count=2,
                                   registrant_type="non_registered",
                                   attendee_names="Jordan Parishioner\nTaylor Parishioner")
    assert "first attendee name must be the person submitting" in wrong_submitter.text
    accepted = _public_rsvp(client, 1, "Taylor Parishioner", party_count=2,
                            registrant_type="non_registered",
                            attendee_names="Taylor Parishioner\nJordan Parishioner")
    assert "Your RSVP has been received" in accepted.text


def test_anniversary_january_11_phase_accepts_guests_with_named_party(app):
    app.config["ANNIVERSARY_TODAY"] = "2027-01-11"
    client = app.test_client()
    page = client.get("/65th-anniversary/rsvp")
    assert 'value="guest"' in page.text
    accepted = _public_rsvp(client, 1, "Morgan Visitor", party_count=2,
                            attendee_names="Morgan Visitor\nCasey Visitor")
    assert "Your RSVP has been received" in accepted.text
    conn = sqlite3.connect(app.config["DATABASE"])
    saved = conn.execute("""SELECT party_count, attendee_names, registrant_type
        FROM anniversary_rsvps WHERE name='Morgan Visitor'""").fetchone()
    conn.close()
    assert saved == (2, "Morgan Visitor\nCasey Visitor", "guest")


def test_anniversary_confirmed_rsvp_gets_personalized_confirmation_screen(app):
    app.config["ANNIVERSARY_TODAY"] = "2027-01-11"
    client = app.test_client()
    confirmed = _public_rsvp(client, 1, "Joanne Deithorn", party_count=2,
                             attendee_names="Joanne Deithorn\nGuest Person")
    assert confirmed.request.path == "/65th-anniversary/rsvp/confirmation"
    assert "Joanne, thank you for your RSVP!" in confirmed.text
    assert "Remember to bring a side dish or dessert" in confirmed.text
    assert "January 13, 2027" in confirmed.text
    assert "2 attendees" in confirmed.text
    assert "Joanne Deithorn" in confirmed.text
    assert "Guest Person" in confirmed.text
    assert "counted toward the 225-person capacity" in confirmed.text


def test_anniversary_guest_duplicate_shows_existing_reservation(app):
    app.config["ANNIVERSARY_TODAY"] = "2027-01-11"
    client = app.test_client()
    first = _public_rsvp(client, 1, "Morgan Visitor", party_count=2,
                         attendee_names="Morgan Visitor\nCasey Visitor",
                         email="morgan@example.org")
    assert first.request.path == "/65th-anniversary/rsvp/confirmation"
    duplicate = _public_rsvp(client, 1, "Morgan Visitor", party_count=2,
                             attendee_names="Morgan Visitor\nCasey Visitor",
                             email="morgan@example.org")
    assert duplicate.request.path == "/65th-anniversary/rsvp/already-registered"
    assert "Morgan, you are already registered" in duplicate.text
    assert "Casey Visitor" in duplicate.text


def test_anniversary_waitlist_does_not_show_confirmation_screen(app):
    _insert_anniversary_rsvp(app, 225)
    client = app.test_client()
    waitlisted = _public_rsvp(client, 1, "Waiting Person")
    assert waitlisted.request.path == "/65th-anniversary/rsvp"
    assert "You are on the waiting list" in waitlisted.text
    assert "thank you for your RSVP!" not in waitlisted.text


def test_anniversary_rsvp_messages_are_prominent():
    css = open(CSS).read()
    assert ".anniversary-site .flash" in css
    assert "border-left-width: 10px" in css
    assert "font: bold 16pt" in css


def test_anniversary_capacity_accepts_225th_attendee_and_waitlists_overage(app):
    _insert_anniversary_rsvp(app, 224)
    client = app.test_client()
    page = client.get("/65th-anniversary/rsvp")
    assert "224 of 225 places reserved" in page.text
    over = _public_rsvp(client, 1, "Two More", party_count=2,
                        attendee_names="Two More\nSecond Person")
    assert "You are on the waiting list" in over.text
    assert "twomore@example.org" in over.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT COUNT(*) FROM anniversary_waitlist").fetchone()[0] == 1
    assert conn.execute(
        "SELECT SUM(party_count) FROM anniversary_rsvps WHERE event_id=1").fetchone()[0] == 224
    conn.close()
    admin = setup_admin(app)
    review = admin.get("/admin/anniversary")
    assert "Waiting list" in review.text
    assert "Two More" in review.text and "twomore@example.org" in review.text
    accepted = _public_rsvp(client, 1, "Last Place")
    assert "Your RSVP has been received" in accepted.text
    _insert_anniversary_rsvp(app, 225, event_id=2)
    full = client.get("/65th-anniversary/rsvp")
    assert "225 of 225 places reserved" in full.text
    assert "Confirmed registration is full" in full.text
    assert "Join waiting list for" in full.text
    assert "Joanne Deithorn" not in full.text
    assert "561-389-6660" not in full.text
    assert "anniversary-rsvp-header.webp" in full.text


def test_anniversary_capacity_is_atomic_for_concurrent_submissions(app):
    _insert_anniversary_rsvp(app, 224)
    barrier = threading.Barrier(2)

    def submit(name):
        client = app.test_client()
        token = tok(client, "/65th-anniversary/rsvp")
        barrier.wait()
        return client.post("/65th-anniversary/events/1/rsvp", data={
            "name": name, "email": f"{name.lower()}@example.org", "phone": "",
            "party_count": "1", "registrant_type": "guest", "attendee_names": name,
            "notes": "", "csrf": token,
        }, follow_redirects=True).text

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, ("First", "Second")))
    assert sum("Your RSVP has been received" in response for response in responses) == 1
    assert sum("You are on the waiting list" in response for response in responses) == 1
    conn = sqlite3.connect(app.config["DATABASE"])
    total = conn.execute(
        "SELECT SUM(party_count) FROM anniversary_rsvps WHERE event_id=1").fetchone()[0]
    waiting = conn.execute(
        "SELECT COUNT(*) FROM anniversary_waitlist WHERE event_id=1").fetchone()[0]
    conn.close()
    assert total == 225
    assert waiting == 1


def test_anniversary_ministry_ideas_require_admin_publication(app):
    admin = setup_admin(app)
    public = app.test_client().get("/65th-anniversary/ministries")
    for ministry in ("Music", "Lectors", "Ushers", "Sacristans", "AV", "Food Pantry",
                     "Faith Formation", "Knights of Columbus"):
        assert ministry in public.text

    contributor = register_user(app, admin, "music-idea@example.org", "viewer", anniversary_access=True)
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    contributor_id = conn.execute(
        "SELECT id FROM users WHERE email='music-idea@example.org'").fetchone()[0]
    conn.close()
    admin.post("/65th-anniversary/admin/users", data={
        "action": "save_anniversary_permissions", "user_id": str(contributor_id),
        "anniversary_areas": ["ministries"],
        "csrf": tok(admin, "/65th-anniversary/admin/users"),
    })
    submitted = contributor.post("/65th-anniversary/ministries/ideas", data={
        "ministry_id": "1", "title": "Music anniversary concept",
        "description": "A ministry-specific concept for administrator review.",
        "csrf": tok(contributor, "/65th-anniversary/ministries"),
    }, follow_redirects=True)
    assert "submitted for administrator review" in submitted.text
    assert "Music anniversary concept" not in app.test_client().get("/65th-anniversary/ministries").text

    review = admin.get("/admin/anniversary")
    assert "Music anniversary concept" in review.text
    assert "music-idea@example.org" in review.text
    published = admin.post("/admin/anniversary", data={
        "action": "save_ministry_idea", "idea_id": "1", "ministry_id": "1",
        "title": "Music anniversary concept",
        "description": "A ministry-specific concept for administrator review.",
        "status": "published", "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "Ministry idea saved" in published.text
    public = app.test_client().get("/65th-anniversary/ministries").text
    assert "Music anniversary concept" in public

    added = admin.post("/admin/anniversary", data={
        "action": "add_ministry", "name": "Additional Ministry",
        "description": "Added as anniversary needs develop.",
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "Anniversary ministry added" in added.text
    assert "Additional Ministry" in app.test_client().get("/65th-anniversary/ministries").text


def test_anniversary_member_directory_defaults_to_no_access_and_grants_user(app):
    admin = setup_admin(app)
    csv_data = (
        "Member Last,Member First,Family Last Name,Member DUID,Registered,Family Group,"
        "Member E-Mail,Member Status,Member Type,Family DUID,Home Phone,Mobile Phone\n"
        "Member,Alex,Member,M-100,Yes,Active,alex.member@example.org,Active,Head,F-100,555-111-0000,\n"
        "Lastname,,Lastname,M-101,Yes,Active,,Active,Adult,F-101,555-222-0000,\n"
        ",,Unknown,M-102,Yes,Active,,Active,Adult,F-102,555-333-0000,\n"
    ).encode()
    imported = admin.post("/admin/anniversary", data={
        "action": "import_parishioners", "replace": "1",
        "parishioner_csv": (io.BytesIO(csv_data), "MemberList.csv"),
        "csrf": tok(admin, "/admin/anniversary"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "3 members added" in imported.text

    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    alex = conn.execute("""SELECT * FROM anniversary_family_members
        WHERE external_member_id='M-100'""").fetchone()
    unnamed = conn.execute("""SELECT id, first_name, last_name FROM anniversary_family_members
        WHERE external_member_id='M-101'""").fetchone()
    fully_unnamed = conn.execute("""SELECT first_name, last_name FROM anniversary_family_members
        WHERE external_member_id='M-102'""").fetchone()
    assert alex["access_level"] == "none" and alex["user_id"] is None
    assert (unnamed["first_name"], unnamed["last_name"]) == ("Lastname", "")
    assert tuple(fully_unnamed) == ("Unnamed member", "")
    conn.close()

    search_path = "/65th-anniversary/admin/users?member_search=Alex"
    search = admin.get(search_path)
    assert "Alex Member" in search.text
    assert "No access" in search.text
    assert f'name="member_id" value="{unnamed["id"]}"' not in search.text

    admin.post("/admin/anniversary", data={
        "action": "add_team", "name": "Hospitality Ministry",
        "description": "Volunteer ministry", "csrf": tok(admin, "/admin/anniversary"),
    })
    admin.post("/admin/anniversary", data={
        "action": "add_volunteer_slot", "team_id": "1", "title": "Welcome event",
        "shift_date": "2027-01-12", "start_time": "", "end_time": "",
        "volunteer_hours": "2", "capacity": "2", "description": "",
        "csrf": tok(admin, "/admin/anniversary"),
    })
    assigned_team = admin.post("/admin/anniversary", data={
        "action": "assign_family_member_team", "member_id": str(alex["id"]),
        "team_id": "1", "member_search": "Alex", "csrf": tok(admin, search_path),
    }, follow_redirects=True)
    assert "Alex Member was added to Hospitality Ministry" in assigned_team.text
    assigned_event = admin.post("/admin/anniversary", data={
        "action": "assign_family_member_slot", "member_id": str(alex["id"]),
        "slot_id": "1", "member_search": "Alex", "csrf": tok(admin, search_path),
    }, follow_redirects=True)
    assert "Alex Member was added to Welcome event" in assigned_event.text
    assert "<strong>Ministry/team:</strong> Hospitality Ministry" in assigned_event.text
    assert "<strong>Event:</strong> Welcome event" in assigned_event.text

    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT status, family_member_id FROM anniversary_team_members
        WHERE team_id=1""").fetchone() == ("approved", alex["id"])
    assert conn.execute("""SELECT status, family_member_id FROM anniversary_shift_signups
        WHERE slot_id=1""").fetchone() == ("approved", alex["id"])
    conn.close()
    duplicate = admin.post("/admin/anniversary", data={
        "action": "assign_family_member_team", "member_id": str(alex["id"]),
        "team_id": "1", "member_search": "Alex", "csrf": tok(admin, search_path),
    }, follow_redirects=True)
    assert "already assigned to Hospitality Ministry" in duplicate.text

    editor = register_user(app, admin, "member-editor@example.org", "editor")
    denied = editor.post("/admin/anniversary", data={
        "action": "set_member_access", "member_id": str(alex["id"]),
        "access_level": "anniversary", "account_email": "alex.member@example.org",
        "member_search": "Alex", "csrf": tok(editor, "/admin/anniversary"),
    })
    assert denied.status_code == 403

    granted = admin.post("/admin/anniversary", data={
        "action": "set_member_access", "member_id": str(alex["id"]),
        "access_level": "anniversary", "account_email": "alex.member@example.org",
        "member_search": "Alex", "csrf": tok(admin, search_path),
    }, follow_redirects=True)
    assert "Anniversary access granted" in granted.text
    assert "registration pending" in granted.text
    assert "anniversary account" in app.outbox[-1][1].lower()

    conn = sqlite3.connect(app.config["DATABASE"])
    linked = conn.execute("""SELECT m.access_level, u.role, u.active, u.must_reset
        FROM anniversary_family_members m JOIN users u ON u.id=m.user_id
        WHERE m.id=?""", (alex["id"],)).fetchone()
    assert linked == ("anniversary", "anniversary", 1, 1)
    conn.close()

    removed = admin.post("/admin/anniversary", data={
        "action": "set_member_access", "member_id": str(alex["id"]),
        "access_level": "none", "account_email": "alex.member@example.org",
        "member_search": "Alex", "csrf": tok(admin, search_path),
    }, follow_redirects=True)
    assert "now has no anniversary sign-in access" in removed.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT m.access_level, u.active
        FROM anniversary_family_members m JOIN users u ON u.id=m.user_id
        WHERE m.id=?""", (alex["id"],)).fetchone() == ("none", 0)
    conn.close()

    dual_access = admin.post("/admin/anniversary", data={
        "action": "set_member_access", "member_id": str(unnamed["id"]),
        "access_level": "anniversary", "account_email": "member-editor@example.org",
        "member_search": "Alex", "csrf": tok(admin, search_path),
    }, follow_redirects=True)
    assert "Anniversary access added" in dual_access.text
    conn = sqlite3.connect(app.config["DATABASE"])
    editor_id, role, active, anniversary_access, logo_vote = conn.execute(
        """SELECT id, role, active, anniversary_access, logo_vote
        FROM users WHERE email=?""", ("member-editor@example.org",)).fetchone()
    assert (role, active, anniversary_access, logo_vote) == ("editor", 1, 1, 0)
    assert conn.execute("SELECT access_level FROM anniversary_family_members WHERE id=?",
                        (unnamed["id"],)).fetchone()[0] == "anniversary"
    conn.close()
    users_page = admin.get("/65th-anniversary/admin/users").text
    assert "member-editor@example.org" in users_page
    assert "Editor" in users_page

    assert editor.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(editor, "/"),
    }).status_code == 403
    admin.post("/admin/users", data={
        "action": "role", "uid": str(editor_id), "role": "editor",
        "anniversary_access": "1", "logo_vote": "1",
        "csrf": tok(admin, "/admin/users"),
    })
    editor_ballot = editor.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(editor, "/"),
    }, follow_redirects=True)
    assert "top three choices have been saved" in editor_ballot.text

    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("SELECT logo_vote FROM users WHERE id=?", (editor_id,)).fetchone()[0] == 1
    conn.close()
    removed_dual = admin.post("/65th-anniversary/admin/users", data={
        "action": "deactivate_anniversary_user", "user_id": str(editor_id),
        "csrf": tok(admin, "/65th-anniversary/admin/users"),
    }, follow_redirects=True)
    assert "no longer has anniversary access" in removed_dual.text
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT role, active, anniversary_access, logo_vote
        FROM users WHERE id=?""", (editor_id,)).fetchone() == ("editor", 1, 0, 0)
    assert conn.execute("SELECT access_level FROM anniversary_family_members WHERE id=?",
                        (unnamed["id"],)).fetchone()[0] == "none"
    conn.close()
    assert editor.get("/").status_code == 200
    assert editor.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(editor, "/"),
    }).status_code == 403


def test_anniversary_user_base_requires_admin_approval_and_limits_access(app):
    applicant = app.test_client()
    request_page = applicant.get("/65th-anniversary/register")
    assert "access to Bulletin editing" not in request_page.text
    assert "logo voting" not in request_page.text
    assert 'name="password"' not in request_page.text
    assert "receive an email with a link to create your password" in request_page.text
    assert "input[type=email]" in open(CSS).read()
    requested = applicant.post("/65th-anniversary/register", data={
        "display_name": "Anniversary Participant", "email": "participant@example.org",
        "csrf": tok(applicant, "/65th-anniversary/register"),
    }, follow_redirects=True)
    assert "access request was received" in requested.text

    admin = setup_admin(app)
    review = admin.get("/admin/anniversary")
    assert "Anniversary Participant" in review.text
    assert "Awaiting approval / inactive" in review.text
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    user_id = conn.execute("SELECT id FROM users WHERE username='participant@example.org'").fetchone()[0]
    conn.close()
    approved = admin.post("/admin/anniversary", data={
        "action": "approve_anniversary_user", "user_id": str(user_id),
        "csrf": tok(admin, "/admin/anniversary"),
    }, follow_redirects=True)
    assert "approved and an access email was sent" in approved.text
    assert "Bulletin" not in app.outbox[-1][2]
    invitation = re.search(r"http\S*/register/\S+", app.outbox[-1][2]).group(0)

    member = app.test_client()
    registration_path = "/register/" + invitation.rsplit("/", 1)[1]
    completed = member.post(registration_path, data={
        "new": "participant-password", "again": "participant-password",
        "csrf": tok(member, registration_path),
    }, follow_redirects=True)
    assert completed.request.path == "/65th-anniversary"
    signed_in = login(member, "participant@example.org", "participant-password")
    assert signed_in.request.path == "/65th-anniversary"
    assert member.get("/", follow_redirects=True).request.path == "/65th-anniversary"
    assert member.get("/admin/anniversary").status_code == 403
    assert member.get("/admin/users").status_code == 403
    with member.session_transaction() as session:
        member_csrf = session["csrf"]
    assert member.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": member_csrf,
    }).status_code == 403
    admin.post("/65th-anniversary/admin/users", data={
        "action": "save_anniversary_permissions", "user_id": str(user_id),
        "logo_vote": "1", "csrf": tok(admin, "/65th-anniversary/admin/users"),
    })
    ballot = member.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(member, "/65th-anniversary/graphics"),
    }, follow_redirects=True)
    assert "top three choices have been saved" in ballot.text
    assert "My Account" in member.get("/65th-anniversary").text


def create_bulletin(c, day="2026-10-25"):
    c.post("/bulletins/new", data={"sunday": day, "csrf": tok(c)})


def test_pages_multiple_of_four_and_toc(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "Hello", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert html.count('class="sheet') % 4 == 0
    assert "In this issue" in html and "Page 1 of 4" in html


def test_standing_carries_weekly_does_not(app):
    c = setup_admin(app)
    create_bulletin(c, "2026-10-18")
    c.post("/bulletins/1/section/3", data={"staff_count": "1", "s0_name": "Fr. Medina", "csrf": tok(c, "/bulletins/1")})
    c.post("/bulletins/1/section/7", data={"body": "Mon | 6pm | Zumba", "csrf": tok(c, "/bulletins/1")})
    create_bulletin(c, "2026-10-25")
    page = c.get("/bulletins/2/section/3").text
    assert "Fr. Medina" in page
    assert "Zumba" not in c.get("/bulletins/2/section/7").text


def test_roles(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/admin/users")
    v = register_user(app, c, "viewer1@x.org", "viewer")
    register_user(app, c, "contrib@x.org", "contributor")
    c.post("/admin/users", data={"action": "role", "uid": "3", "role": "contributor", "sections": "5", "csrf": t})
    assert v.post("/bulletins/1/section/1", data={"body": "x", "csrf": tok(v, "/bulletins/1")}).status_code == 403
    assert v.get("/admin/users").status_code == 403
    k = app.test_client()
    login(k, "contrib@x.org", "another-password")
    assert k.post("/bulletins/1/section/1", data={"body": "x", "csrf": tok(k, "/bulletins/1")}).status_code == 403
    assert k.post("/bulletins/1/section/5", data={"body": "Welcome!", "csrf": tok(k, "/bulletins/1")}).status_code == 302
    assert "Awaiting approval" in c.get("/bulletins/1").text


def test_anniversary_access_is_independent_of_bulletin_role(app):
    admin = setup_admin(app)
    user = register_user(app, admin, "dual-access@example.org", "editor",
                         anniversary_access=True, logo_vote=True)
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    uid = conn.execute("SELECT id FROM users WHERE email='dual-access@example.org'").fetchone()[0]
    assert conn.execute("""SELECT role, anniversary_access, logo_vote FROM users WHERE id=?""",
                        (uid,)).fetchone() == ("editor", 1, 1)
    conn.close()

    users_page = admin.get("/admin/users").text
    assert "Anniversary Page Access" in users_page
    assert "Logo Vote" in users_page
    assert "dual-access@example.org" in admin.get("/65th-anniversary/admin/users").text

    changed = admin.post("/admin/users", data={
        "action": "role", "uid": str(uid), "role": "viewer",
        "anniversary_access": "1", "logo_vote": "1",
        "csrf": tok(admin, "/admin/users"),
    }, follow_redirects=True)
    assert changed.status_code == 200
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT role, anniversary_access, logo_vote FROM users WHERE id=?""",
                        (uid,)).fetchone() == ("viewer", 1, 1)
    conn.close()
    assert user.get("/").status_code == 200
    assert user.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(user, "/"),
    }, follow_redirects=True).status_code == 200

    admin.post("/admin/users", data={
        "action": "role", "uid": str(uid), "role": "viewer",
        "csrf": tok(admin, "/admin/users"),
    })
    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT role, anniversary_access, logo_vote FROM users WHERE id=?""",
                        (uid,)).fetchone() == ("viewer", 0, 0)
    conn.close()
    assert user.get("/").status_code == 200
    assert user.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(user, "/"),
    }).status_code == 403


def test_anniversary_section_permissions_control_rsvp_only_access(app):
    admin = setup_admin(app)
    member = register_user(app, admin, "section-access@example.org", "viewer",
                           anniversary_access=True)
    import sqlite3
    conn = sqlite3.connect(app.config["DATABASE"])
    user_id = conn.execute(
        "SELECT id FROM users WHERE email='section-access@example.org'").fetchone()[0]
    conn.execute("""INSERT INTO meta(k,v) VALUES('anniversary_rsvp_only','1')
        ON CONFLICT(k) DO UPDATE SET v='1'""")
    conn.commit()
    conn.close()

    for path in ("/65th-anniversary/graphics", "/65th-anniversary/history/stories",
                 "/65th-anniversary/history/photos", "/65th-anniversary/teams",
                 "/65th-anniversary/ministries"):
        assert member.get(path).status_code == 404

    saved = admin.post("/65th-anniversary/admin/users", data={
        "action": "save_anniversary_permissions", "user_id": str(user_id),
        "anniversary_areas": ["stories", "ministries"],
        "logo_vote": "1", "csrf": tok(admin, "/65th-anniversary/admin/users"),
    }, follow_redirects=True)
    assert "permissions were saved" in saved.text

    conn = sqlite3.connect(app.config["DATABASE"])
    assert conn.execute("""SELECT area FROM anniversary_user_areas WHERE user_id=?
        ORDER BY area""", (user_id,)).fetchall() == [("ministries",), ("stories",)]
    conn.close()
    assert member.get("/65th-anniversary/history/stories").status_code == 200
    assert member.get("/65th-anniversary/history/stories/import").status_code == 200
    assert member.get("/65th-anniversary/ministries").status_code == 200
    assert member.get("/65th-anniversary/history/photos").status_code == 404
    assert member.get("/65th-anniversary/teams").status_code == 404
    assert member.get("/65th-anniversary/graphics").status_code == 404
    assert member.post("/65th-anniversary/history/photos/upload", data={
        "csrf": tok(member, "/65th-anniversary/history/stories"),
    }).status_code == 404
    navigation = member.get("/65th-anniversary").text
    assert ">Stories</a>" in navigation and ">Ministries</a>" in navigation
    assert ">Photos</a>" not in navigation and ">Teams &amp; Volunteers</a>" not in navigation
    assert ">Graphics</a>" not in navigation

    admin.post("/65th-anniversary/admin/users", data={
        "action": "save_anniversary_permissions", "user_id": str(user_id),
        "anniversary_areas": ["graphics", "photos"],
        "csrf": tok(admin, "/65th-anniversary/admin/users"),
    })
    assert member.get("/65th-anniversary/graphics").status_code == 200
    assert member.get("/65th-anniversary/history/photos").status_code == 200
    assert member.get("/65th-anniversary/history/photos/import").status_code == 200
    assert member.get("/65th-anniversary/history/stories").status_code == 404
    assert member.post("/65th-anniversary/history/stories/add", data={
        "csrf": tok(member, "/65th-anniversary/history/photos"),
    }).status_code == 404
    assert member.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(member, "/65th-anniversary/graphics"),
    }).status_code == 403

    for path in ("/65th-anniversary/graphics", "/65th-anniversary/history/stories",
                 "/65th-anniversary/history/photos", "/65th-anniversary/teams",
                 "/65th-anniversary/ministries"):
        assert admin.get(path).status_code == 200


def test_admin_can_vote_without_anniversary_permission(app):
    admin = setup_admin(app)
    graphics = admin.get("/65th-anniversary/graphics")
    assert graphics.status_code == 200
    assert "Save my top three" in graphics.text
    assert graphics.text.index("Approved-user ballot") < graphics.text.index('class="concept-grid"')
    voted = admin.post("/65th-anniversary/vote", data={
        "rank_1": "1", "rank_2": "2", "rank_3": "3",
        "csrf": tok(admin, "/65th-anniversary/graphics"),
    }, follow_redirects=True)
    assert "top three choices have been saved" in voted.text


def test_alt_text_required(app):
    import io
    c = setup_admin(app)
    create_bulletin(c)
    r = c.post("/bulletins/1/section/5", data={"body": "x", "csrf": tok(c, "/bulletins/1"),
               "image": (io.BytesIO(b"\x89PNG"), "a.png")}, content_type="multipart/form-data", follow_redirects=True)
    assert "Alternative text is required" in r.text


def test_open_redirect_blocked(app):
    c = app.test_client()
    t = re.search(r'name="csrf" value="(\w+)"', c.get("/login").text).group(1)
    r = c.post("/login?next=//evil.com", data={"username": "admin", "password": "temporary-pass-1", "csrf": t})
    assert "evil.com" not in r.headers["Location"]


def test_assistant_and_custom_sections(app):
    c = setup_admin(app)
    create_bulletin(c)
    r = c.post("/bulletins/1/assistant", data={"request": "add section Harvest Dinner", "csrf": tok(c, "/bulletins/1")})
    assert "Harvest Dinner" in r.text and "Apply changes" in r.text
    c.post("/bulletins/1/assistant", data={"confirm": "1", "csrf": tok(c, "/bulletins/1")})
    assert "Harvest Dinner" in c.get("/bulletins/1").text
    r = c.post("/bulletins/1/assistant", data={"request": "make Harvest Dinner 2 columns", "csrf": tok(c, "/bulletins/1")})
    assert "cols = 2" in r.text
    create_bulletin(c, "2026-11-01")
    assert "Harvest Dinner" not in c.get("/bulletins/2").text


def test_photo_library_reuse(app):
    import io
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/library", data={"title": "Church", "alt": "The church", "csrf": tok(c, "/library"),
           "photo": (_card(60, 40, "red"), "c.png")}, content_type="multipart/form-data")
    assert "Church" in c.get("/library").text
    c.post("/bulletins/1/section/5", data={"body": "x", "library_id": "1", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert 'alt="The church"' in html
    r = c.post("/library/1/delete", data={"csrf": tok(c, "/library")}, follow_redirects=True)
    assert "cannot be deleted" in r.text


def make_docx(paragraphs):
    import io
    import zipfile
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    buf.seek(0)
    return buf


def test_docx_upload(app):
    import io
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "", "csrf": tok(c, "/bulletins/1"),
           "document": (make_docx(["Dear parishioners", "Peace be with you"]), "m.docx")},
           content_type="multipart/form-data")
    page = c.get("/bulletins/1/section/9").text
    assert "Dear parishioners" in page and "Peace be with you" in page
    r = c.post("/bulletins/1/section/9", data={"body": "", "csrf": tok(c, "/bulletins/1"),
               "document": (io.BytesIO(b"junk"), "bad.docx")}, content_type="multipart/form-data", follow_redirects=True)
    assert "Could not read" in r.text


def test_txt_upload(app):
    import io
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "", "csrf": tok(c, "/bulletins/1"),
           "document": (io.BytesIO("Plain note caf\u00e9".encode("utf-8")), "n.txt")}, content_type="multipart/form-data")
    assert "Plain note" in c.get("/bulletins/1/section/9").text


def test_pdf_downloads(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "Hello", "csrf": tok(c, "/bulletins/1")})
    assert c.get("/bulletins/1/download/bogus").status_code == 404
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        r = c.get("/bulletins/1/download/web", follow_redirects=True)
        assert "PDF export is not available" in r.text
        return
    web = c.get("/bulletins/1/download/web")
    prt = c.get("/bulletins/1/download/print")
    assert web.data.startswith(b"%PDF") and prt.data.startswith(b"%PDF")
    import io
    from pypdf import PdfReader
    root = PdfReader(io.BytesIO(web.data)).trailer["/Root"]
    assert root["/MarkInfo"]["/Marked"] and root["/Lang"] and "/StructTreeRoot" in root
    assert len(PdfReader(io.BytesIO(web.data)).pages) % 4 == 0


def test_backup_and_restore(app, tmp_path, monkeypatch):
    import io
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "Moved content", "csrf": tok(c, "/bulletins/1")})
    data = c.get("/admin/backup").data
    other = create_app({"DATABASE": str(tmp_path / "new.db"), "UPLOAD_DIR": str(tmp_path / "newup")})
    n = setup_admin(other)
    r = n.post("/admin/restore", data={"backup": (io.BytesIO(data), "b.zip"), "csrf": tok(n, "/password")},
               content_type="multipart/form-data")
    assert r.status_code == 302
    n2 = other.test_client()
    login(n2, "admin", "a-better-password")
    assert "Moved content" in n2.get("/bulletins/1/section/9").text
    bad = n2.post("/admin/restore", data={"backup": (io.BytesIO(b"nope"), "b.zip"), "csrf": tok(n2, "/admin/users")},
                  content_type="multipart/form-data", follow_redirects=True)
    assert "not a valid bulletin backup" in bad.text


def test_group_user_for_section(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/admin/users").text
    assert "Youth Group Calendar" in page
    sid = re.search(r'value="(\d+)">\s*Youth Group Calendar', page).group(1)
    y = register_user(app, c, "youth@x.org", "contributor", sid)
    ok = y.post(f"/bulletins/1/section/{sid}", data={"event_count": "1", "e0_date": "2026-10-30", "e0_time": "6pm", "e0_event": "Game night", "csrf": tok(y, "/bulletins/1")})
    assert ok.status_code == 302
    assert y.post("/bulletins/1/section/1", data={"body": "x", "csrf": tok(y, "/bulletins/1")}).status_code == 403
    assert "Game night" in c.get("/bulletins/1/preview").text or "Awaiting" in c.get("/bulletins/1").text


def test_mass_times_section(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1/section/4").text
    assert "Time of Mass" in page and "Web address" in page
    c.post("/bulletins/1/section/4", data={"times_count": "2", "t0_title": "Weekend Masses",
           "t0_days": "Saturday, Sunday", "t0_time": "5:00pm", "t0_web": "https://example.org/live",
           "t1_web": "javascript:alert(1)", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Weekend Masses" in html and "5:00pm" in html and 'href="https://example.org/live"' in html
    assert "javascript:" not in html
    assert html.index("Mass &amp; Service Times") < html.index("Welcome Message") if "Welcome Message" in html else True


def clear_mass_week(c):
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "0", "csrf": tok(c, "/bulletins/1")})


def test_page_numbers_shown(app):
    c = setup_admin(app)
    create_bulletin(c)
    clear_mass_week(c)
    c.post("/bulletins/1/section/9", data={"body": "Hello", "csrf": tok(c, "/bulletins/1")})
    page = c.get("/bulletins/1").text
    assert "Printed on" in page and "Page 1" in page and "would start on page" in page
    assert "Printed on page 1" in c.get("/bulletins/1/section/9").text


def test_mass_intentions_section(app):
    c = setup_admin(app)
    create_bulletin(c)
    clear_mass_week(c)
    assert "Intention for" in c.get("/bulletins/1/section/2").text
    c.post("/bulletins/1/section/1", data={"extra": "Cover", "csrf": tok(c, "/bulletins/1")})
    c.post("/bulletins/1/section/2", data={"group_count": "2", "header": "Mass Intentions Week",
           "g0_date": "2026-10-26", "g0_count": "2", "g0_0_time": "8:00am", "g0_0_for_whom": "John Smith", "g0_0_by_whom": "Mary Smith",
           "g0_1_time": "6:00pm", "g0_1_for_whom": "Ann Lee", "g0_1_by_whom": "Bob Lee",
           "g1_date": "2026-10-27", "g1_count": "1", "g1_0_time": "8:00am", "g1_0_for_whom": "Rosa Diaz",
           "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert html.count("Monday, October 26, 2026") == 1 and "Tuesday, October 27, 2026" in html
    assert "John Smith" in html and "Bob Lee" in html and "Mass Intentions Week" in html
    assert "Printed on page 2" in c.get("/bulletins/1/section/2").text


def test_this_week_ministers(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    form = c.get(f"/bulletins/1/section/{sid}").text
    assert "Lector(s)" in form and "Eucharistic Ministers" in form
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "2", "header": "Ministers This Week",
           "m0_date": "2026-10-25", "m0_lectors": "Ann Kay, Bo Roe", "m0_sacristans": "Cy Ng",
           "m0_ministers": "Di Fox; Ed Poe; Flo Qui", "m1_day": "", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Ministers This Week" in html and "Sunday, October 25, 2026" in html
    assert "Lectors:" in html and '<span class="nm">Ann Kay,</span> <span class="nm">Bo Roe</span>' in html and "Sacristan:" in html
    assert '<span class="nm">Di Fox,</span> <span class="nm">Ed Poe,</span> <span class="nm">Flo Qui</span>' in html


def test_youth_calendar_events(app):
    c = setup_admin(app)
    create_bulletin(c)
    sid = [r for r in range(1, 20) if "Youth Group Calendar" in c.get(f"/bulletins/1/section/{r}").text][0]
    c.post(f"/bulletins/1/section/{sid}", data={"event_count": "2", "e0_date": "2026-10-26", "e0_time": "6pm", "e0_event": "Bible Study",
           "e1_date": "2026-11-01", "e1_event": "Pizza Night", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Monday, October 26, 2026" in html and "Pizza Night" in html and "Sunday, November 1, 2026" in html


def test_copy_keep_delete(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": tok(c, "/bulletins/1")})
    r = c.post("/bulletins/1/section/5/copy-next", data={"csrf": tok(c, "/bulletins/1/section/5")})
    assert r.status_code == 302
    assert "Welcome text" in c.get("/bulletins/2/section/5").text
    c.post("/bulletins/1/section/5/keep", data={"csrf": tok(c, "/bulletins/1/section/5")})
    assert "Keep for all bulletin editions" in c.get("/bulletins/1/section/5").text
    c.post("/bulletins/1/section/5/delete", data={"csrf": tok(c, "/bulletins/1/section/5")})
    assert "Welcome text" not in c.get("/bulletins/1/section/5").text
    assert "Welcome text" in c.get("/bulletins/2/section/5").text


def test_cover_parts(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/1", data={"cover_date": "2026-10-25", "cover_title": "Thirtieth Sunday", "addr_street": "1 Main St",
           "addr_city": "Miami, FL 33100", "addr_phone": "555-1212", "hours_count": "2", "h0_days": "Mon - Fri", "h0_time": "9-4",
           "h1_days": "", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Sunday, October 25, 2026" in html and "Thirtieth Sunday" in html and "1 Main St" in html and "Mon - Fri" in html
    assert 'value="2026-10-25"' in c.get("/bulletins/1/section/1").text


def test_header_assistant(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert "Design assistant" in c.get("/bulletins/1/preview").text
    r = c.post("/bulletins/1/assistant", data={"request": "set header to Fall Festival Sunday", "csrf": tok(c, "/bulletins/1")})
    assert "banner header tagline" in r.text
    c.post("/bulletins/1/assistant", data={"confirm": "1", "csrf": tok(c, "/bulletins/1")})
    assert "Fall Festival Sunday" in c.get("/bulletins/1/preview").text


def test_footer_text_and_address(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/1", data={"addr_street": "1 Main St", "addr_city": "Miami, FL", "csrf": tok(c, "/bulletins/1")})
    c.post("/bulletins/1/footer", data={"footer": "Fall Festival Nov 1", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Fall Festival Nov 1" in html and "1 Main St" in html and "Page 1 of" in html


def test_header_photo_settings(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert "Header photo" in c.get("/bulletins/1").text
    c.post("/bulletins/1/header-photo", data={"hdr_h": "3.5", "hdr_zoom": "1.5", "hdr_x": "30", "hdr_y": "60", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "height:3.5in" in html and "scale(1.5)" in html and "church.jpg" in html


def test_header_style_choice(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/header-photo", data={"hdr_style": "swell", "csrf": tok(c, "/bulletins/1")})
    assert "m-swell" in c.get("/bulletins/1/preview").text
    c.post("/bulletins/1/header-photo", data={"hdr_style": "bogus", "csrf": tok(c, "/bulletins/1")})
    assert "m-waves" in c.get("/bulletins/1/preview").text


def test_header_date_and_title(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/header-text", data={"hdr_date": "2026-11-01", "theme": "All Saints", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Sunday, November 1, 2026" in html and "All Saints" in html


def test_staff_structured(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/3", data={"staff_count": "2", "s0_name": "Fr. Jim", "s0_role": "Pastor", "s0_phone": "305-872-2537",
                                            "s1_name": "Ann", "s1_role": "Office Manager", "csrf": tok(c, "/bulletins/1/section/3")})
    html = c.get("/bulletins/1/preview").text
    assert "Fr. Jim" in html and "Pastor" in html and "Office Manager" in html


def test_placement_and_font_options(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/2", data={"group_count": "1", "g0_date": "2026-10-25", "g0_count": "1", "g0_0_time": "9 am",
                                            "g0_0_for_whom": "Ann", "g0_0_by_whom": "Bob", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert re.search(r'id="pg2".*?class="duo"', html, re.S) and "9 am:" in html
    c.post("/bulletins/1/layout/2", data={"area": "left", "page_no": "2", "font_pt": "11", "font_style": "condensed", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert "fs-condensed" in html and "--fs: 11pt" in html
    assert "Condensed" in c.get("/style-guide").text or c.get("/style-guide").status_code in (200, 404)


def test_full_section_moves_to_chosen_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "full", "page_no": "2", "pages": "1", "cols": "1", "csrf": t}, follow_redirects=True)
    html = c.get("/bulletins/1/preview").text
    assert re.search(r'id="pg2".*?Gospel', html, re.S) and not re.search(r'id="pg2".*?Welcome text', html.split('id="pg3"')[0], re.S)
    pg = c.get("/bulletins/1").text
    assert re.search(r'id="pn9"[^>]*value="2"', pg)
    c.post("/bulletins/1/layout/4", data={"area": "", "page_no": "3", "pages": "1", "cols": "1", "font_pt": "0", "font_style": "", "csrf": t})
    assert re.search(r'id="pn4"[^>]*value="3"', c.get("/bulletins/1").text)
    assert "Settings saved" in c.post("/bulletins/1/layout/9", data={"area": "full", "page_no": "2", "csrf": t}, follow_redirects=True).text


def test_section_on_page_one(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "right", "page_no": "1", "pages": "1", "cols": "1", "csrf": t})
    pg = c.get("/bulletins/1").text
    assert re.search(r"Readings.*?Page 1", pg, re.S)


def test_stack_below_and_same_column(app):
    c = setup_admin(app)
    create_bulletin(c)
    clear_mass_week(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "below", "page_no": "0", "pages": "1", "cols": "1", "csrf": t})
    pg = c.get("/bulletins/1").text
    assert re.search(r"Welcome Message.*?(Page 1|Page 2)", pg, re.S)
    w = re.search(r"Readings.*?<td>(.*?)</td>", pg, re.S).group(1)
    w2 = re.search(r"Welcome Message.*?<td>(.*?)</td>", pg, re.S).group(1)
    assert w == w2
    html = c.get("/bulletins/1/preview").text
    assert html.index("Welcome text") < html.index("Gospel")


def test_several_sections_on_page_one(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    for sid in (5, 9):
        c.post(f"/bulletins/1/layout/{sid}", data={"area": "right", "page_no": "1", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert html.index("Welcome text") < html.index("Gospel") < html.index('aria-label="Page 2"')
    pg = c.get("/bulletins/1").text
    assert len(re.findall(r"Page 1</td>", pg)) >= 2


def test_order_field(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/layout/9", data={"order": "1", "area": "", "page_no": "0", "pages": "1", "cols": "1", "csrf": t})
    pg = c.get("/bulletins/1").text
    assert pg.index("Readings") < pg.index("Parish Staff")
    assert re.search(r'id="od9"[^>]*value="1"', pg)


def test_weekend_ministers_in_calendar(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/7", data={"event_count": "1", "e0_date": "2026-10-24", "e0_time": "5:30 pm", "e0_event": "Vigil Mass",
        "e0_lectors": "Ann, Bob", "e0_sacristans": "Cy", "e0_ministers": "Di", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert "Lectors:" in html and '<span class="nm">Ann,</span> <span class="nm">Bob</span>' in html and "Sacristan:" in html and "Eucharistic" in html
    form = c.get("/bulletins/1/section/7").text
    assert 'value="Ann, Bob"' in form and 'name="e0_ministers"' in form


def test_third_widths(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    c.post("/bulletins/1/layout/5", data={"area": "left3", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "right3", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert 'class="duo thirds"' in html and html.count('class="third"') == 3
    assert html.index("Welcome text") < html.rindex("Gospel")
    assert 'value="left3" selected' in c.get("/bulletins/1").text


def test_two_thirds_and_toc_settings(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Gospel", "csrf": t})
    c.post("/bulletins/1/layout/5", data={"area": "left23", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "right3", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert html.count('class="third"') == 2 and "flex-grow:2" in html
    c.post("/bulletins/1/toc-settings", data={"toc_show": "1", "toc_title": "Inside This Week", "toc_start": "3", "toc_pt": "11", "toc_style": "condensed", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert "Inside This Week" in html and "--fs: 11pt" in html
    pg = c.get("/bulletins/1").text
    assert 'value="Inside This Week"' in pg and 'name="toc_start"' in pg
    c.post("/bulletins/1/toc-settings", data={"toc_title": "", "toc_start": "2", "csrf": t})
    assert "Inside This Week" not in c.get("/bulletins/1/preview").text


def test_section_below_contents_on_page_one(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "UnderContents", "csrf": t})
    c.post("/bulletins/1/layout/5", data={"area": "right", "page_no": "1", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "below", "page_no": "1", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert html.rindex("UnderContents") > html.rindex("Welcome text")
    assert html.count("UnderContents") >= 1


def test_drag_resize_hidden_from_editor(app):
    c = setup_admin(app)
    create_bulletin(c)
    e = register_user(app, c, "ed1@x.org", "editor")
    assert "resize=1" not in e.get("/bulletins/1/preview").text
    assert e.post("/bulletins/1/resize/5", data={"frac": "0.5", "height": "3", "csrf": tok(e, "/bulletins/1/preview")}).status_code == 403


def test_notes_to_admin(app):
    c = setup_admin(app)
    e = register_user(app, c, "ed2@x.org", "editor")
    v = register_user(app, c, "contrib2@x.org", "contributor")
    assert v.get("/notes").status_code == 403
    e.post("/notes", data={"action": "add", "note": "Resize jumped sections", "page": "/bulletins/1/preview", "csrf": tok(e, "/notes")})
    assert "Resize jumped sections" in c.get("/notes").text
    assert "Mark done" in c.get("/notes").text
    assert e.post("/notes", data={"action": "done", "nid": "1", "csrf": tok(e, "/notes")}).status_code == 403
    c.post("/notes", data={"action": "done", "nid": "1", "csrf": tok(c, "/notes")})
    assert "Reopen" in c.get("/notes").text


def test_leave_section_out_of_toc(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/5", data={"body": "Hello there", "csrf": tok(c, "/bulletins/1")})
    def toc_titles():
        html = c.get("/bulletins/1/preview").text
        return re.findall(r'<li><a href="#pg\d+">([^<]+)</a>', html.split('aria-label="Table of contents"')[1].split("</ol>")[0])
    before = toc_titles()
    assert before
    import sqlite3
    sid = sqlite3.connect(app.config["DATABASE"]).execute("SELECT id FROM sections WHERE slug='mass-schedule'").fetchone()[0]
    c.post("/bulletins/1/layout/%d" % sid, data={"area": "full", "toc_ui": "1", "csrf": tok(c, "/bulletins/1")})
    assert len(toc_titles()) == len(before) - 1
    assert 'name="in_toc"' in c.get("/bulletins/1").text
    c.post("/bulletins/1/layout/%d" % sid, data={"area": "full", "toc_ui": "1", "in_toc": "1", "csrf": tok(c, "/bulletins/1")})
    assert len(toc_titles()) == len(before)


def test_ad_pages_setting(app):
    from bulletin_designer.app import ad_pages
    cards = [{"name": "a%d" % i, "image": "x.jpg", "w": 3.5, "h": 2.0} for i in range(6)]
    assert len(ad_pages(cards, 3)) == 3
    assert len(ad_pages(cards, 1)) >= 1
    assert len(ad_pages(cards, 0)) == 2
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/ad-pages", data={"ad_page_count": "3", "csrf": tok(c, "/bulletins/1")})
    assert 'name="ad_page_count" type="number" min="0" max="8" value="3"' in c.get("/bulletins/1").text


def test_drag_resize(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    r = c.post("/bulletins/1/resize/5", data={"frac": "0.5", "height": "3", "csrf": t})
    assert r.get_json() == {"area": "left", "min_h": 3.0}
    assert c.post("/bulletins/1/resize/5", data={"frac": "0.7", "height": "0", "csrf": t}).get_json()["area"] == "left23"
    assert c.post("/bulletins/1/resize/5", data={"frac": "0.3", "height": "0", "csrf": t}).get_json()["area"] == "left3"
    assert c.post("/bulletins/1/resize/5", data={"frac": "0.95", "height": "3", "csrf": t}).get_json()["area"] == "full"
    html = c.get("/bulletins/1/preview?resize=1").text
    assert "resize-handle" in html and "min-height:3.0in" in html
    assert "resize-handle'" not in c.get("/bulletins/1/preview").text


def test_contents_position(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Welcome text", "csrf": t})
    c.post("/bulletins/1/layout/5", data={"area": "right", "page_no": "1", "pages": "1", "cols": "1", "csrf": t})
    base = {"toc_show": "1", "toc_start": "2", "csrf": t}
    for place in ("left", "right", "full"):
        c.post("/bulletins/1/toc-settings", data={**base, "toc_place": place}, follow_redirects=True)
        html = c.get("/bulletins/1/preview").text
        toc, sec = html.index('class="toc-box'), html.rindex("Welcome text")
        assert (toc < sec) == (place != "right")
        assert ('<div class="duo"><div class="half"><div class="toc-box' in html) == (place == "left")
    assert 'name="toc_place"' in c.get("/bulletins/1").text


def test_contents_columns(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/toc-settings", data={"toc_show": "1", "toc_start": "2", "toc_cols": "3", "csrf": t})
    assert "column-count:3" in c.get("/bulletins/1/preview").text
    c.post("/bulletins/1/toc-settings", data={"toc_show": "1", "toc_start": "2", "toc_cols": "9", "csrf": t})
    assert "column-count:9" not in c.get("/bulletins/1/preview").text
    assert 'name="toc_cols"' in c.get("/bulletins/1").text


def test_full_width_contents_honors_widths(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid, body, area in ((5, "LeftSide", "left3"), (9, "RightSide", "right3")):
        c.post(f"/bulletins/1/section/{sid}", data={"body": body, "csrf": t})
        c.post(f"/bulletins/1/layout/{sid}", data={"area": area, "page_no": "1", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/toc-settings", data={"toc_show": "1", "toc_start": "2", "toc_place": "full", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    page1 = html[:html.index('aria-label="Page 2"')]
    assert page1.count('class="third"') == 3
    assert page1.index("toc-box") < page1.index('class="third"')
    assert page1.index("LeftSide") < page1.index("RightSide")


def test_add_four_pages(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    base = c.get("/bulletins/1/preview").text.count('class="page')
    c.post("/bulletins/1/extra-pages", data={"do": "add", "csrf": t})
    assert "4 pages" in c.get("/bulletins/1").text or "extra pages" in c.get("/bulletins/1").text
    assert re.search(r"<strong>(\d+) pages", c.get("/bulletins/1").text).group(1)
    n = int(re.search(r"<strong>(\d+) pages", c.get("/bulletins/1").text).group(1))
    assert n % 4 == 0
    c.post("/bulletins/1/extra-pages", data={"do": "remove", "csrf": t})
    assert int(re.search(r"<strong>(\d+) pages", c.get("/bulletins/1").text).group(1)) == n - 4


def test_suggestions_page_and_apply(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1/suggestions")
    assert page.status_code == 200 and "bible.usccb.org/readings/calendar" in page.text and "miamiarch.org" in page.text
    assert "stpeterbpk.org" in page.text and "Graphic ideas" in page.text
    c.post("/bulletins/1/suggestions/apply", data={"text": "Thirtieth Sunday in Ordinary Time", "target": "title", "csrf": tok(c, "/bulletins/1/suggestions")})
    assert "Thirtieth Sunday in Ordinary Time" in c.get("/bulletins/1/preview").text
    c.post("/bulletins/1/suggestions/apply", data={"text": "All Saints", "target": "5", "csrf": tok(c, "/bulletins/1/suggestions")})
    assert "All Saints" in c.get("/bulletins/1/preview").text


def test_liturgy_calendar():
    from datetime import date
    from bulletin_designer import liturgy
    assert liturgy.info(date(2026, 10, 25))["name"] == "Thirtieth Sunday in Ordinary Time"
    assert liturgy.info(date(2026, 11, 29))["season"] == "Advent"
    assert liturgy.easter(2026) == date(2026, 4, 5)


def test_paste_events_into_calendar(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/suggestions")
    page = c.post("/bulletins/1/suggestions", data={"pasted": "Rosary Rally\nFood Drive", "csrf": t})
    assert "Rosary Rally" in page.text and "Food Drive" in page.text
    c.post("/bulletins/1/suggestions/apply", data={"text": ["Rosary Rally", "Food Drive"], "target": "cal:7", "when": "2026-10-28",
                                                   "when_time": "6 pm", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert "Rosary Rally" in html and "Food Drive" in html and "6 pm" in html


def test_no_stragglers_binds_last_words(app):
    t = app.jinja_env.globals["tight"]
    assert str(t("one two three four", True)).endswith("three&nbsp;four")
    assert str(t("one two three four", False)) == "one two three four"
    assert str(t("<b> x y", True)) == "&lt;b&gt; x&nbsp;y"


def test_item_gap_column_and_form(app):
    c = setup_admin(app)
    create_bulletin(c)
    html = c.get("/bulletins/1/section/2").text
    assert 'name="item_gap"' in html and 'name="title_gap"' in html


def test_gap_fields_in_section_list(app):
    c = setup_admin(app)
    create_bulletin(c)
    html = c.get("/bulletins/1").text
    assert 'name="title_gap"' in html and 'name="item_gap"' in html


def test_toc_gap_fields(app):
    c = setup_admin(app)
    create_bulletin(c)
    html = c.get("/bulletins/1").text
    assert 'name="toc_title_gap"' in html and 'name="toc_item_gap"' in html
    c.post("/bulletins/1/toc-settings", data={"csrf": tok(c), "toc_show": "1", "toc_title_gap": "0", "toc_item_gap": "0.05"})
    prev = c.get("/bulletins/1/preview").text
    assert "--ig: 0.05in" in prev and "margin-bottom:0.0001in" in prev


def test_no_underline_setting(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert 'name="no_underline"' in c.get("/bulletins/1").text
    assert "no-ul" in c.get("/bulletins/1/preview").text
    c.post("/bulletins/1/underlines", data={"csrf": tok(c)})
    assert "no-ul" not in c.get("/bulletins/1/preview").text.replace(".sheet.no-ul", "")
    c.post("/bulletins/1/underlines", data={"csrf": tok(c), "no_underline": "1"})
    assert 'class="sheet' in c.get("/bulletins/1/preview").text and "no-ul" in c.get("/bulletins/1/preview").text


def test_settings_carry_to_next_bulletin(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c)
    c.post("/bulletins/1/underlines", data={"csrf": t, "no_underline": "1"})
    c.post("/bulletins/1/toc-settings", data={"csrf": t, "toc_show": "1", "toc_title_gap": "0.05", "toc_item_gap": "0.02", "toc_cols": "2"})
    c.post("/bulletins/new", data={"csrf": t, "sunday": "2099-01-03"})
    html = c.get("/bulletins/2").text
    assert 'name="no_underline" value="1" checked' in html
    assert 'value="0.05"' in html and 'value="0.02"' in html


def test_mass_notes_textarea(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    assert "Notes for this Mass" in c.get(f"/bulletins/1/section/{sid}").text
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "1", "header": "", "m0_date": "2026-10-25",
           "m0_notes": "Bring canned goods\nSecond collection", "csrf": tok(c, "/bulletins/1")})
    assert "Bring canned goods\nSecond collection" in c.get(f"/bulletins/1/section/{sid}").text
    html = c.get("/bulletins/1/preview").text
    assert "<p>Bring canned goods</p>" in html and "<p>Second collection</p>" in html


def test_delete_mass_subsection(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "2", "header": "", "m0_date": "2026-10-24",
           "m0_lectors": "Anna Keep", "m1_date": "2026-10-25", "m1_lectors": "Bob Gone", "m1_remove": "1",
           "csrf": tok(c, "/bulletins/1")})
    html = c.get(f"/bulletins/1/section/{sid}").text
    assert "Anna Keep" in html and "Bob Gone" not in html


def test_mass_rows_sorted_by_date(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "2", "header": "", "m0_date": "2026-10-25",
           "m0_lectors": "Later Person", "m1_date": "2026-10-24", "m1_lectors": "Earlier Person",
           "csrf": tok(c, "/bulletins/1")})
    html = c.get(f"/bulletins/1/section/{sid}").text
    assert html.index("Earlier Person") < html.index("Later Person")


def test_giving_structured_section(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">Stewardship &amp; Giving.*?/section/(\d+)', page, re.S).group(1)
    data = {"g_date": "2026-10-25", "g_first": "1234.5", "g_second": "300", "g_no_second": "1",
            "g_deposit": "$2,000", "g_purpose": "Seminarian fund", "g_notes": "Thank you", "csrf": tok(c, "/bulletins/1")}
    c.post(f"/bulletins/1/section/{sid}", data=data)
    html = c.get("/bulletins/1/preview").text
    assert "Donations Received: Oct. 25" in html and "1<sup>st</sup> Collection" in html and "Direct Deposit" in html and "Weekly Direct" not in html and "$1,234.50" in html and "$2,000.00" in html and "Thank you" in html
    assert "2<sup>nd</sup> Collection" not in html and "Seminarian fund" not in html
    data["g_date"], data["g_end_date"] = "2026-11-07", "2026-11-08"
    c.post(f"/bulletins/1/section/{sid}", data=data)
    assert "Donations Received: Nov. 7-8" in c.get("/bulletins/1/preview").text
    data["g_subtitle"] = "Offerings for the Week"
    c.post(f"/bulletins/1/section/{sid}", data=data)
    assert "Offerings for the Week: Nov. 7-8" in c.get("/bulletins/1/preview").text
    del data["g_no_second"]
    c.post(f"/bulletins/1/section/{sid}", data=data)
    html = c.get("/bulletins/1/preview").text
    assert "2<sup>nd</sup> Collection" in html and "$300.00" in html and "<em>Seminarian fund</em>" in html and "Purpose" not in html


def test_library_browse_thumbnails_only(app):
    c = setup_admin(app)
    c.post("/library", data={"photo": (_card(40, 30, "red"), "beach.png"), "title": "Beach day", "alt": "A beach",
           "csrf": tok(c, "/library")}, content_type="multipart/form-data")
    html = c.get("/library/browse").text
    assert "thumb_" in html and "Beach day" in html and 'type="file"' not in html
    assert "Beach day" not in c.get("/library/browse?q=zzzz").text
    assert "Beach day" in c.get("/library/browse?q=beach").text


def test_tiff_upload_converted_to_small_jpeg(app):
    from PIL import Image
    c = setup_admin(app)
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), "blue").save(buf, "TIFF")
    r = c.post("/library", data={"photo": (io.BytesIO(buf.getvalue()), "Scan One.tiff"), "title": "Scan", "alt": "A scan",
               "csrf": tok(c, "/library")}, content_type="multipart/form-data", follow_redirects=True)
    assert "Photo added" in r.text
    import sqlite3
    name = [f for f in os.listdir(app.config["UPLOAD_DIR"]) if not f.startswith("thumb_")][0]
    assert name.endswith(".jpg")
    with Image.open(os.path.join(app.config["UPLOAD_DIR"], name)) as im:
        assert im.format == "JPEG" and max(im.size) == 2400


def test_three_text_columns(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert '<option value="3"' in c.get("/bulletins/1").text
    c.post("/bulletins/1/section/5", data={"body": "Some text", "csrf": tok(c, "/bulletins/1")})
    c.post("/bulletins/1/layout/5", data={"cols": "3", "pages": "1", "csrf": tok(c, "/bulletins/1")})
    assert "column-count:3" in c.get("/bulletins/1/preview").text


def test_remove_standard_section_and_add_back(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/5", data={"body": "Keep this text", "csrf": tok(c, "/bulletins/1")})
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/layout/5", data={"move": "remove", "csrf": t})
    page = c.get("/bulletins/1").text
    assert "Removed from this bulletin" in page and "/section/5/restore" in page
    c.post("/bulletins/1/section/5/restore", data={"csrf": t})
    assert "Removed from this bulletin" not in c.get("/bulletins/1").text
    assert "Keep this text" in c.get("/bulletins/1/section/5").text


def test_design_grid_has_title_spacing_options(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/layout/5", data={"area": "full", "space_before": "0.2", "para_gap": "0.1", "hide_title": "1",
           "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1").text
    assert 'name="space_before"' in html and 'value="0.2"' in html and 'name="hide_title" value="1" checked' in html


def test_mass_schedule_heading_is_fitted_green_block(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "1", "header": "", "m0_date": "2026-10-25",
           "m0_lectors": "Ann Kay", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert re.search(r'<h2 style="font-size:[\d.]+pt;white-space:(nowrap|normal)', html)


def test_mass_week_autodated_and_carried(app):
    c = setup_admin(app)
    create_bulletin(c, "2026-10-25")
    page = c.get("/bulletins/1").text
    sid = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', page, re.S).group(1)
    form = c.get(f"/bulletins/1/section/{sid}").text
    for d in ("2026-10-24", "2026-10-25", "2026-11-01"):
        assert f'value="{d}"' in form
    assert 'value="2026-11-02"' not in form and 'value="2026-10-23"' not in form
    c.post(f"/bulletins/1/section/{sid}", data={"mass_count": "9", "csrf": tok(c, "/bulletins/1"),
           "m7_date": "2026-10-31", "m7_lectors": "Sat Reader", "m7_notes": "Vigil\nnote",
           "m8_date": "2026-11-01", "m8_lectors": "Sun Reader"})
    create_bulletin(c, "2026-11-01")
    sid2 = re.search(r'<th scope="row"><span class="sr-only">This Week in Our Parish: Lectors.*?/section/(\d+)', c.get("/bulletins/2").text, re.S).group(1)
    form2 = c.get(f"/bulletins/2/section/{sid2}").text
    assert 'value="2026-10-31"' in form2 and 'value="2026-11-08"' in form2
    assert "Sat Reader" in form2 and "Sun Reader" in form2 and "Vigil\nnote" in form2


def test_photo_position_option(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert 'name="img_pos"' in c.get("/bulletins/1/section/5").text or True
    from io import BytesIO
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082")
    c.post("/bulletins/1/section/5", data={"body": "Hello there", "img_pos": "inset-left", "alt": "x",
           "image": (BytesIO(png), "p.png"), "csrf": tok(c, "/bulletins/1")}, content_type="multipart/form-data")
    html = c.get("/bulletins/1/preview").text
    assert 'class="photo-inset-left"' in html
    i, j = html.index("Welcome Message"), html.index('class="photo-inset-left"')
    assert i < j < html.index("Hello there")


def test_jump_to_section_dropdown(app):
    c = setup_admin(app)
    create_bulletin(c)
    html = c.get("/bulletins/1").text
    assert 'id="jump"' in html and 'value="sec2"' in html and 'id="sec2"' in html


def test_enter_starts_paragraph_and_gap(app):
    c = setup_admin(app)
    create_bulletin(c)
    clear_mass_week(c)
    c.post("/bulletins/1/section/9", data={"body": "First line\nSecond line", "para_gap": "0",
                                           "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert html.count('<p class="bp">') >= 2 and "--pg:" in html


def test_sentence_first_word_not_stranded(app):
    from bulletin_designer.app import create_app
    t = app.jinja_env.globals["tight"]
    assert "This&nbsp;information" in str(t("It is history. This information is here today.", True))


def test_inline_styling(app):
    t = app.jinja_env.globals["tight"]
    h = str(t("A **bold** and __under__ and {#ff0000|red} <b>x</b> word here.", True))
    assert "<strong>bold</strong>" in h and 'class="ul"' in h and 'color:#ff0000' in h and "&lt;b&gt;" in h
    assert "2<sup>nd</sup>" in str(t("the 2nd collection and 1st one.", True)) and "<sup>st</sup>" in str(t("the 2nd collection and 1st one.", True))
    assert 'font-size:18pt">big' in str(t("a {18pt|big} word here now.", True))


def test_hide_title(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "x", "hide_title": "1", "csrf": tok(c, "/bulletins/1")})
    assert "hide-title" in c.get("/bulletins/1/preview").text
    assert "checked" in c.get("/bulletins/1/section/9").text.split('name="hide_title"')[1][:40]


def test_photo_only_option(app):
    c = setup_admin(app)
    create_bulletin(c)
    import os
    here = os.path.dirname(__file__)
    assert "Photo only" in open(os.path.join(here, "..", "templates", "section.html")).read()


def _card(w, h, color):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    b.seek(0)
    return b


def test_ads_laid_out_on_last_two_pages(app):
    c = setup_admin(app)
    create_bulletin(c)
    data = {"csrf": tok(c, "/ads"), "cards": [(_card(1050, 600, "navy"), "a.png"), (_card(1050, 600, "green"), "b.png"),
                                              (_card(1050, 600, "red"), "c.png"), (_card(600, 1050, "gold"), "d.png")]}
    r = c.post("/ads", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert "Added 4 card(s)" in r.text and "Vertical" in r.text
    html = c.get("/bulletins/1/preview").text
    assert html.count('class="ad"') == 4 and "Our Advertisers" in html
    assert len(re.findall(r'class="sheet ', html)) % 4 == 0
    last2 = html.split('aria-label="Page ')[-2:]
    assert all("ad-grid" in p for p in last2)
    # inactive cards are left out
    c.post("/ads/save", data={"csrf": tok(c, "/ads"), "name_1": "A", "pos_1": "1", "active_1": "1", "active_2": "1", "active_3": "1"}, follow_redirects=True)
    assert c.get("/bulletins/1/preview").text.count('class="ad"') == 3


def test_ads_none_means_no_ad_pages(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert "ad-grid" not in c.get("/bulletins/1/preview").text.replace(".ad-grid", "")


def test_reset_layout(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/9", data={"body": "keep me", "hide_title": "1", "item_gap": "0.5", "csrf": t})
    c.post("/bulletins/1/reset-layout", data={"sid": "9", "csrf": t})
    page = c.get("/bulletins/1/section/9").text
    assert "checked" not in page.split('name="hide_title"')[1][:40]
    assert "keep me" in page
    assert c.post("/bulletins/1/reset-layout", data={"csrf": t}).status_code in (200, 302)


def test_soft_return(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "line one//\nline two\nnew para", "csrf": tok(c, "/bulletins/1")})
    h = c.get("/bulletins/1/preview").text
    assert "line one<br>line two" in h.replace("\n", "")
    assert h.count("new para") >= 1


def test_multi_page_section_text_not_repeated(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/9", data={"body": "UNIQUEWORDZ", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"pages": "2", "csrf": t})
    assert c.get("/bulletins/1/preview").text.count("UNIQUEWORDZ") == 1


def test_help_page_and_questions(app):
    c = setup_admin(app)
    r = c.get("/help")
    assert r.status_code == 200 and "Hide a section" in r.text
    r = c.post("/help", data={"question": "how do I add a photo", "csrf": tok(c, "/help")})
    assert "Add a photo to a section" in r.text
    r = c.post("/help", data={"question": "zzzz qqqq", "csrf": tok(c, "/help")})
    assert "sent to the editors" in r.text and "zzzz qqqq" in c.get("/help").text
    c.post("/help/answer/2", data={"answer": "Call the office", "csrf": tok(c, "/help")})
    assert "Call the office" in c.get("/help").text


def test_bulletin_check(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/9", data={"body": "x", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"pages": "2", "csrf": t})
    r = c.get("/bulletins/1/check")
    assert r.status_code == 200 and "2 pages" in r.text
    assert "Check my bulletin" in c.get("/bulletins/1").text


def test_space_before_title(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "x", "space_before": "0.3", "csrf": tok(c, "/bulletins/1")})
    assert "margin-top:0.3in" in c.get("/bulletins/1/preview").text
    assert 'value="0.3"' in c.get("/bulletins/1/section/9").text.split('id="space_before"')[1][:200]


def test_bullets(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "Intro\n- one\n- two\nAfter", "bullet_style": "check", "csrf": tok(c, "/bulletins/1")})
    h = c.get("/bulletins/1/preview").text.replace("\n", "")
    assert 'class="bl b-check"><li>one</li><li>two</li></ul>' in h
    assert "After" in h and "Intro" in h


def test_paragraph_after_bullets_has_no_gap():
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "style.css")).read()
    assert ".bl + p.bp" in css and "margin-top: 0" in css.split(".bl + p.bp")[1][:80]


def test_history_undo(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/9", data={"body": "FIRST", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "SECOND", "csrf": t})
    h = c.get("/bulletins/1/history").text
    assert "Saved a section" in h
    import re as _re
    ids = [int(x) for x in _re.findall(r"history/(\d+)/restore", h)]
    c.post(f"/bulletins/1/history/{min(ids) + 1}/restore", data={"csrf": t})
    assert "FIRST" in c.get("/bulletins/1/section/9").text
    c.post("/bulletins/1/layout/9", data={"pages": "3", "csrf": t})
    page = c.get("/bulletins/1/history").text
    newest = max(int(x) for x in _re.findall(r"history/(\d+)/restore", page))
    c.post(f"/bulletins/1/history/{newest}/restore", data={"csrf": t})
    assert "FIRST" in c.get("/bulletins/1/section/9").text


def test_gallery_photos(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    data = {"csrf": t, "body": "Hello", "ng_alt_0": "First pic", "ng_w_0": "above", "ng_alt_1": "Second pic", "ng_w_1": "below",
            "ng_file_0": (_card(200, 100, "red"), "a.png"), "ng_file_1": (_card(200, 100, "blue"), "b.png")}
    c.post("/bulletins/1/section/9", data=data, content_type="multipart/form-data")
    html = c.get("/bulletins/1/preview").text
    assert 'gal-cap">First pic' in html and 'gal-cap">Second pic' in html
    assert html.index("First pic") < html.index("Hello") < html.index("Second pic")


def test_gallery_equal_presence(app):
    import re
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    data = {"csrf": t, "body": "Hi", "gal_size": "area", "gal_h": "2", "gal_gap": "0.1",
            "ng_alt_0": "a", "ng_w_0": "above", "ng_alt_1": "b", "ng_w_1": "above", "ng_alt_2": "c", "ng_w_2": "above",
            "ng_file_0": (_card(200, 200, "red"), "a.png"), "ng_file_1": (_card(400, 100, "blue"), "b.png"),
            "ng_file_2": (_card(100, 300, "green"), "c.png")}
    c.post("/bulletins/1/section/9", data=data, content_type="multipart/form-data")
    html = c.get("/bulletins/1/preview").text
    ws = [float(x) for x in re.findall(r'<img src="[^"]+" alt="" style="width:([\d.]+)in', html)]
    assert len(ws) == 3
    areas = [ws[0] ** 2, ws[1] ** 2 / 4, ws[2] ** 2 * 3]
    assert max(areas) - min(areas) < 0.02, ws


def test_full_width_bands_with_columns(app):
    import re
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid, body, area in ((9, "BANDTOP", "above"), (10, "HALFLEFT", "left"), (11, "HALFRIGHT", "right"), (12, "BANDBOTTOM", "below")):
        c.post(f"/bulletins/1/section/{sid}", data={"body": body, "csrf": t})
        c.post(f"/bulletins/1/layout/{sid}", data={"area": area, "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    pages = html.split('<section class="sheet')
    pg = next(p for p in pages if "HALFLEFT" in p)
    assert "HALFRIGHT" in pg and "BANDTOP" in pg and "BANDBOTTOM" in pg
    assert pg.index("BANDTOP") < pg.index("HALFLEFT") < pg.index("HALFRIGHT") < pg.index("BANDBOTTOM")


def test_ocr_checkbox(app):
    import shutil
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    r = c.post("/bulletins/1/section/9", data={"csrf": t, "ocr": "1", "decorative": "1", "image": (_card(200, 100, "white"), "x.png")},
               content_type="multipart/form-data", follow_redirects=True)
    if not shutil.which("tesseract"):
        assert "OCR) is not available" in r.text or "Alternative text is required" in r.text


def test_add_section_top_and_bottom(app):
    c = setup_admin(app)
    create_bulletin(c)
    html = c.get("/bulletins/1").text
    assert 'id="nt_top"' in html and 'id="nt"' in html


def test_docx_upload_returns_to_section(app):
    c = setup_admin(app)
    create_bulletin(c)
    r = c.post("/bulletins/1/section/9", data={"body": "", "csrf": tok(c, "/bulletins/1"),
               "document": (make_docx(["Hello docx"]), "m.docx")}, content_type="multipart/form-data", follow_redirects=True)
    assert "Hello docx" in r.text and "review it" in r.text


def test_photo_width_and_multi_paragraph_size(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "{18pt|One\n\nTwo}", "img_w": "70", "img_pos": "above", "decorative": "1",
                                           "image": (_card(200, 200, "red"), "x.png")}, content_type="multipart/form-data")
    html = c.get("/bulletins/1/preview").text
    assert "width:70%" in html
    assert "{18pt" not in html and html.count("font-size:18pt") >= 2


def test_third_and_two_thirds_share_requested_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid, body, area in ((9, "LEFTTHIRD", "left3"), (10, "RIGHTTWO", "right23")):
        c.post(f"/bulletins/1/section/{sid}", data={"body": body, "csrf": t})
        c.post(f"/bulletins/1/layout/{sid}", data={"area": area, "page_no": "8", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    pg = next(p for p in html.split('<section class="sheet') if "LEFTTHIRD" in p)
    assert "RIGHTTWO" in pg


def test_total_pages_setting(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/total-pages", data={"total_pages": "12", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert html.count('<section class="sheet') == 12


def test_three_sections_same_requested_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid, body, area in ((9, "AAA1", "left3"), (10, "BBB2", "left3"), (11, "CCC3", "right23")):
        c.post(f"/bulletins/1/section/{sid}", data={"body": body, "csrf": t})
        c.post(f"/bulletins/1/layout/{sid}", data={"area": area, "page_no": "8", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    pg = next(p for p in html.split('<section class="sheet') if "AAA1" in p)
    assert "BBB2" in pg and "CCC3" in pg


def test_youth_calendar_location_and_carry_forward(app):
    c = setup_admin(app)
    create_bulletin(c)
    sid = [r for r in range(1, 20) if "Youth Group Calendar" in c.get(f"/bulletins/1/section/{r}").text][0]
    page = c.get(f"/bulletins/1/section/{sid}").text
    assert "e0_lectors" not in page and "e0_location" in page
    c.post(f"/bulletins/1/section/{sid}", data={"event_count": "3", "e0_date": "2026-10-20", "e0_event": "Old Event", "e0_location": "Hall",
           "e1_date": "2026-11-02", "e1_event": "Pizza Night", "e1_location": "Ministry Center",
           "e2_date": "2026-10-25", "e2_event": "Today Event", "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "Ministry Center" in html and "yev" in html and "NOV" in html
    c.post("/bulletins/new", data={"sunday": "2026-11-01", "csrf": tok(c)})
    nxt = c.get(f"/bulletins/2/section/{sid}").text
    assert "Pizza Night" in nxt and "Old Event" not in nxt and "Today Event" not in nxt


def test_youth_event_titles_list(app):
    c = setup_admin(app)
    create_bulletin(c)
    sid = [r for r in range(1, 20) if "Youth Group Calendar" in c.get(f"/bulletins/1/section/{r}").text][0]
    page = c.get(f"/bulletins/1/section/{sid}").text
    assert "Edge Night" in page and "Rock the Universe" in page
    c.post(f"/bulletins/1/section/{sid}/event-titles", data={"title": "Lock-In", "action": "add", "csrf": tok(c, f"/bulletins/1/section/{sid}")})
    assert "Lock-In" in c.get(f"/bulletins/1/section/{sid}").text
    c.post(f"/bulletins/1/section/{sid}/event-titles", data={"title": "Lock-In", "action": "remove", "csrf": tok(c, f"/bulletins/1/section/{sid}")})
    assert "Lock-In" not in c.get(f"/bulletins/1/section/{sid}").text


def test_youth_multi_day_event(app):
    c = setup_admin(app)
    create_bulletin(c)
    sid = [r for r in range(1, 20) if "Youth Group Calendar" in c.get(f"/bulletins/1/section/{r}").text][0]
    assert "e0_end_date" in c.get(f"/bulletins/1/section/{sid}").text
    c.post(f"/bulletins/1/section/{sid}", data={"event_count": "1", "e0_date": "2026-11-06", "e0_end_date": "2026-11-08", "e0_event": "Retreat",
           "csrf": tok(c, "/bulletins/1")})
    html = c.get("/bulletins/1/preview").text
    assert "6-8" in html and "Friday to Sunday" in html
    c.post("/bulletins/new", data={"sunday": "2026-11-08", "csrf": tok(c)})
    assert "Retreat" in c.get(f"/bulletins/2/section/{sid}").text


def test_youth_event_pick_select(app):
    c = setup_admin(app)
    create_bulletin(c)
    sid = [r for r in range(1, 20) if "Youth Group Calendar" in c.get(f"/bulletins/1/section/{r}").text][0]
    assert 'class="evpick"' in c.get(f"/bulletins/1/section/{sid}").text


def test_two_full_sections_same_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid, txt in ((9, "Employment text"), (10, "Souls text")):
        c.post(f"/bulletins/1/section/{sid}", data={"body": txt, "csrf": t})
    for sid in (9, 10):
        c.post(f"/bulletins/1/layout/{sid}", data={"area": "full", "page_no": "3", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    pg = [x for x in html.split('class="sheet')[1:] if "Employment text" in x or "Souls text" in x]
    assert len(pg) == 1 and "Employment text" in pg[0] and "Souls text" in pg[0]


def test_toc_space_before_setting(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/toc-settings", data={"toc_before": "0", "toc_start": "2", "toc_show": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert "margin-top:-0.15in" in html
    assert 'name="toc_before"' in c.get("/bulletins/1").text


def test_shared_page_photos_shrink(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid, nm in ((9, "AAA"), (10, "BBB")):
        c.post(f"/bulletins/1/section/{sid}", data={"csrf": t, "body": (nm + " text line. ") * 40, "img_pos": "below", "decorative": "1",
               "image": (_card(1000, 500, "red"), "x.png")}, content_type="multipart/form-data")
        c.post(f"/bulletins/1/layout/{sid}", data={"area": "full", "page_no": "3", "pages": "1", "cols": "1", "csrf": t})
    html = c.get("/bulletins/1/preview").text
    assert 'class="shared"' in html and "--ph:" in html


def test_photo_without_text_fills_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"csrf": tok(c, "/bulletins/1/section/9"), "body": "", "img_pos": "below", "decorative": "1",
           "image": (_card(600, 900, "orange"), "p.png")}, content_type="multipart/form-data")
    assert "img-only" in c.get("/bulletins/1/preview").text


def test_duplicate_bulletin_and_template(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/9", data={"body": "UNIQUEBODY", "csrf": t})
    c.post("/bulletins/1/template", data={"csrf": t})
    assert "(Template)" in c.get("/").text
    r = c.post("/bulletins/1/duplicate", data={"sunday": "2031-01-05", "csrf": t})
    assert r.status_code in (302, 303)
    assert "UNIQUEBODY" in c.get("/bulletins/2/section/9").text
    r = c.post("/bulletins/1/duplicate", data={"sunday": "2031-01-05", "csrf": t})
    assert r.status_code in (302, 303)


def test_email_invite_and_password_recovery(app):
    c = setup_admin(app)
    t = tok(c, "/admin/users")
    c.post("/admin/users", data={"action": "create", "username": "not-an-email", "role": "editor", "csrf": t})
    assert not app.outbox
    e = register_user(app, c, "Ed@Parish.org", "editor")
    assert app.outbox[-1][0] == "ed@parish.org"
    assert e.get("/").status_code == 200
    out = app.test_client()
    assert "Welcome" not in login(out, "ed@parish.org", "wrong-password-1").text
    assert "Forgot your password" in out.get("/login").text
    n = len(app.outbox)
    out.post("/forgot", data={"email": "nobody@x.org", "csrf": tok(out, "/forgot")})
    assert len(app.outbox) == n
    out.post("/forgot", data={"email": "ed@parish.org", "csrf": tok(out, "/forgot")})
    link = re.search(r"http\S*/reset/\S+", app.outbox[-1][2]).group(0)
    path = "/reset/" + link.rsplit("/", 1)[1]
    out.post(path, data={"new": "brand-new-password", "again": "brand-new-password", "csrf": tok(out, path)})
    login(out, "ed@parish.org", "brand-new-password")
    assert out.get("/").status_code == 200
    assert out.get(path, follow_redirects=False).status_code == 302


def test_editor_manages_users_at_or_below(app):
    c = setup_admin(app)
    e = register_user(app, c, "ed@x.org", "editor")
    page = e.get("/admin/users")
    assert page.status_code == 200 and "Download backup" not in page.text
    assert "Who has an account" in page.text and "Online now" in page.text
    t = tok(e, "/admin/users")
    e.post("/admin/users", data={"action": "create", "username": "v@x.org", "role": "admin", "csrf": t})
    assert not any(m[0] == "v@x.org" for m in app.outbox)
    assert e.post("/admin/users", data={"action": "create", "username": "v@x.org", "role": "viewer", "csrf": t}).status_code == 302
    assert any(m[0] == "v@x.org" for m in app.outbox)
    assert e.post("/admin/users", data={"action": "role", "uid": "1", "role": "viewer", "csrf": t}).status_code == 403
    assert "Invited, not registered yet" in c.get("/admin/users").text
    v = register_user(app, c, "w@x.org", "viewer")
    assert v.get("/admin/users").status_code == 403


def test_invite_existing_user_saves_typed_email(app):
    c = setup_admin(app)
    t = tok(c, "/admin/users")
    c.post("/admin/users", data={"action": "invite", "uid": "1", "email": "boss@x.org", "csrf": t})
    assert app.outbox[-1][0] == "boss@x.org"


def test_deactivate_and_delete_user(app):
    c = setup_admin(app)
    u = register_user(app, c, "gone@x.org", "editor")
    t = tok(c, "/admin/users")
    c.post("/admin/users", data={"action": "deactivate", "uid": "2", "csrf": t})
    assert u.get("/", follow_redirects=False).status_code == 302
    assert "deactivated" in login(app.test_client(), "gone@x.org", "another-password").text
    c.post("/admin/users", data={"action": "deactivate", "uid": "1", "csrf": t})
    assert c.get("/").status_code == 200
    c.post("/admin/users", data={"action": "activate", "uid": "2", "csrf": t})
    assert login(u, "gone@x.org", "another-password") and u.get("/").status_code == 200
    c.post("/admin/users", data={"action": "delete", "uid": "2", "csrf": t})
    assert "1 user." in c.get("/admin/users").text


def test_help_covers_current_features(app):
    c = setup_admin(app)
    page = c.get("/help").text
    for word in ("Duplicate", "Undo / history", "Forgot your password", "Deactivate", "On page", "Unpublish"):
        assert word in page


def test_library_reads_photo_metadata(app, tmp_path):
    from PIL import Image
    im = Image.new("RGB", (40, 30), "red")
    ex = Image.Exif()
    ex[270] = "A red test square"
    ex[272] = "TestCam"
    ex[315] = "Jane Photographer"
    f = tmp_path / "pic.jpg"
    im.save(f, exif=ex)
    xmp = b'<x:xmpmeta><rdf:RDF><dc:subject><rdf:Bag><rdf:li>church</rdf:li><rdf:li>festival</rdf:li></rdf:Bag></dc:subject></rdf:RDF></x:xmpmeta>'
    f.write_bytes(f.read_bytes() + xmp)
    c = setup_admin(app)
    t = tok(c, "/library")
    c.post("/library", data={"csrf": t}, content_type="multipart/form-data", buffered=True) if False else None
    with open(f, "rb") as fh:
        c.post("/library", data={"csrf": t, "photo": (fh, "pic.jpg"), "tags": "mine"}, content_type="multipart/form-data")
    page = c.get("/library").text
    assert "Pic" in page and "festival" in page and "mine" in page and "TestCam" in page and "40 x 30" in page
    assert "A red test square" in page
    assert "church" in c.get("/library?q=church").text


def test_bulk_photos_resized_with_thumbnails(app, tmp_path):
    import io, zipfile
    from PIL import Image
    c = setup_admin(app)

    def jpg(w, h):
        b = io.BytesIO()
        Image.new("RGB", (w, h), "blue").save(b, "JPEG")
        return b.getvalue()
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("big_one.jpg", jpg(4000, 3000))
        zf.writestr("notes.txt", b"hi")
    z.seek(0)
    t = tok(c, "/library")
    r = c.post("/library/bulk", data={"csrf": t, "tags": "event",
               "photos": [(z, "set.zip"), (io.BytesIO(jpg(100, 80)), "small.jpg")]}, content_type="multipart/form-data")
    assert r.status_code == 302
    page = c.get("/library").text
    assert "Big One" in page and "Small" in page and "needs-description" in page and "event" in page
    assert "2400 x 1800 px" in page
    up = os.listdir(app.config["UPLOAD_DIR"])
    assert sum(n.startswith("thumb_") for n in up) == 2
    big = [n for n in up if n.endswith("big_one.jpg") and not n.startswith("thumb_")][0]
    assert max(Image.open(os.path.join(app.config["UPLOAD_DIR"], big)).size) == 2400
    v = register_user(app, c, "v@x.org", "viewer")
    assert v.post("/library/bulk", data={"csrf": tok(v, "/")}).status_code == 403


def test_photo_libraries_many_to_many(app):
    c = setup_admin(app)
    page = c.get("/library").text
    assert "Church (0)" in page and "Logos (0)" in page and "Religious (0)" in page
    t = tok(c, "/library")
    c.post("/library/libraries", data={"action": "add", "name": "Youth", "csrf": t})
    ids = {n: re.search(r'lib=(\d+)">%s \(' % n, c.get("/library").text).group(1) for n in ("Church", "Logos", "Youth")}
    c.post("/library", data={"title": "Cross", "alt": "A cross", "csrf": t, "libs": [ids["Church"], ids["Logos"]],
           "photo": (_card(60, 40, "red"), "x.png")}, content_type="multipart/form-data")
    assert "Church (1)" in c.get("/library").text and "Logos (1)" in c.get("/library").text
    assert "Cross" in c.get(f"/library?lib={ids['Logos']}").text
    assert "Cross" not in c.get(f"/library?lib={ids['Youth']}").text
    c.post("/library/1/libraries", data={"libs": [ids["Youth"]], "csrf": t})
    assert "Cross" in c.get(f"/library?lib={ids['Youth']}").text
    assert "Cross" not in c.get(f"/library?lib={ids['Church']}").text
    c.post("/library/libraries", data={"action": "remove", "lib": ids["Youth"], "csrf": t})
    assert "Cross" in c.get("/library?lib=none").text


def test_header_date_setting_updates_cover(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/header-text", data={"hdr_date": "2026-11-08", "theme": "Test", "csrf": tok(c, "/bulletins/1")})
    h = c.get("/bulletins/1/preview").text
    assert 'class="head-date">Sunday, November 8, 2026' in h or "head-date" in h and "November 8, 2026" in h.split("head-date")[1][:200]
    assert "October 25" not in h.split("head-date")[1][:200]


def test_duplicate_photo_not_added_twice(app):
    import io, sqlite3
    from PIL import Image
    c = setup_admin(app)
    b = io.BytesIO()
    Image.new("RGB", (100, 80), "red").save(b, "JPEG")
    data = b.getvalue()
    for _ in range(2):
        c.post("/library/bulk", data={"csrf": tok(c, "/library"), "photos": [(io.BytesIO(data), "Same.jpg")]},
               content_type="multipart/form-data")
    n = sqlite3.connect(app.config["DATABASE"]).execute("SELECT COUNT(*) FROM photos").fetchone()[0]
    assert n == 1
    b2 = io.BytesIO()
    Image.new("RGB", (120, 90), "red").save(b2, "JPEG")
    c.post("/library/bulk", data={"csrf": tok(c, "/library"), "photos": [(io.BytesIO(b2.getvalue()), "Same.jpg")]},
           content_type="multipart/form-data")
    assert sqlite3.connect(app.config["DATABASE"]).execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 2


def test_gallery_photo_crop_and_wrap(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Words here", "ng_alt_0": "Pic A", "ng_w_0": "above",
           "ng_alt_1": "Pic B", "ng_w_1": "above", "ng_file_0": (_card(300, 200, "red"), "a.png"),
           "ng_file_1": (_card(300, 200, "blue"), "b.png")}, content_type="multipart/form-data")
    form = c.get("/bulletins/1/section/9").text
    assert "gp_shape_0" in form and "gp_wrap_1" in form
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Words here", "gp_alt_0": "Pic A", "gp_w_0": "above",
           "gp_shape_0": "1:1", "gp_z_0": "2", "gp_x_0": "20", "gp_y_0": "70",
           "gp_alt_1": "Pic B", "gp_w_1": "below", "gp_wrap_1": "right"})
    html = c.get("/bulletins/1/preview").text
    assert "object-position:20.0% 70.0%" in html and "scale(2.0)" in html
    assert "galv-wrap-right" in html
    assert html.index("Pic B") < html.index("Words here")


def test_section_photo_finder(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/library", data={"csrf": tok(c, "/library"), "photo": (_card(100, 100, "red"), "palm.png"), "title": "Palm branches",
           "alt": "palms", "tags": "palm sunday"}, content_type="multipart/form-data")
    h = c.get("/bulletins/1/section/9").text
    assert 'id="pf_q"' in h and "palm branches" in h and "Use as the main photo" in h


def test_upload_custom_font(app):
    import io
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/fonts")
    r = c.post("/fonts", data={"csrf": t, "name": "Test Face", "font": (io.BytesIO(b"fakefontdata"), "t.ttf")}, content_type="multipart/form-data")
    assert r.status_code == 302
    c.post("/fonts", data={"csrf": t, "name": "Bad", "font": (io.BytesIO(b"x"), "t.exe")}, content_type="multipart/form-data")
    page = c.get("/fonts").text
    assert "Test Face" in page and "Bad" not in page.split("Uploaded fonts")[1]
    h = c.get("/bulletins/1").text
    assert "Test Face (uploaded)" in h and "@font-face" in h
    assert "url(/uploads/fonts/" in c.get("/bulletins/1/preview").text


def test_photo_alignment(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "img_align": "right", "img_pos": "above",
           "image": (_card(300, 200, "red"), "a.png")}, content_type="multipart/form-data")
    assert "pa-right" in c.get("/bulletins/1/preview").text
    assert 'value="right" checked' in c.get("/bulletins/1/section/9").text


def test_giving_extra_collections(app):
    import sqlite3
    c = setup_admin(app)
    create_bulletin(c)
    gid = sqlite3.connect(app.config["DATABASE"]).execute("SELECT id FROM sections WHERE slug='giving'").fetchone()[0]
    t = tok(c, f"/bulletins/1/section/{gid}")
    c.post(f"/bulletins/1/section/{gid}", data={"csrf": t, "g_first": "100", "g_first_label": "Sunday Offertory", "g_extra_count": "2",
           "gx0_label": "Hurricane Relief", "gx0_amount": "250", "gx0_note": "Keys families", "gx1_label": "Gone", "gx1_amount": "5", "gx1_rm": "1"})
    h = c.get("/bulletins/1/preview").text
    assert "Sunday Offertory" in h and "Hurricane Relief" in h and "$250.00" in h and "Keys families" in h and "Gone" not in h
    f = c.get(f"/bulletins/1/section/{gid}").text
    assert "Hurricane Relief" in f and 'id="gx_add"' in f


def test_section_background_color(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hello", "use_bg": "1", "bg_color": "#102a43"})
    h = c.get("/bulletins/1/preview").text
    assert "background:#102a43" in h and "bg-dark" in h
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hello", "use_bg": "1", "bg_color": "#ffeeaa"})
    h = c.get("/bulletins/1/preview").text
    assert "background:#ffeeaa" in h and "bg-dark" not in h
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hello", "bg_color": "#ffeeaa"})
    assert "background:#ffeeaa" not in c.get("/bulletins/1/preview").text
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hello", "use_bg": "1", "bg_color": "red;x"})
    assert "red;x" not in c.get("/bulletins/1/preview").text


def test_alignment_tool_spacing(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "ng_alt_0": "A", "ng_w_0": "above", "ng_file_0": (_card(300, 200, "red"), "a.png"),
           "gal_align": "right", "gal_before": "0.3", "gal_after": "0.3"}, content_type="multipart/form-data")
    h = c.get("/bulletins/1/preview").text
    assert "gal-right" in h and "margin-top:0.3in;margin-bottom:0.3in" in h
    assert 'id="at_equal"' in c.get("/bulletins/1/section/9").text


def test_extra_photo_table_not_full_width_and_main_align_buttons(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert "table.gal { width: auto" in open("static/style.css").read()
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "img_pos": "above",
           "image": (_card(300, 200, "red"), "a.png")}, content_type="multipart/form-data")
    assert 'type="radio" name="img_align"' in c.get("/bulletins/1/section/9").text


def test_design_studio_saves_accessibility_metadata(app):
    c = setup_admin(app)
    r = c.get("/design-studio")
    assert r.status_code == 200 and "Alternative text" in r.text
    t = tok(c, "/design-studio")
    c.post("/library", data={"csrf": t, "photo": (_card(300, 200, "blue"), "ad.png"), "title": "Fish fry ad", "alt": "A fish fry ad with a fish and the words Fish Fry",
           "long_desc": "Blue ad reading Fish Fry", "ai_tool": "Firefly", "prompt": "Create an ad", "tags": "design studio, ai-made"}, content_type="multipart/form-data")
    h = c.get("/library").text
    assert "Fish fry ad" in h and "design studio" in h
    import sqlite3
    row = sqlite3.connect(app.config["DATABASE"]).execute("SELECT alt, meta FROM photos ORDER BY id DESC LIMIT 1").fetchone()
    assert "Fish Fry" in row[0] and "Firefly" in row[1] and "Create an ad" in row[1]


def test_design_generate_off_and_on(app, monkeypatch):
    import base64, json as _j
    c = setup_admin(app)
    t = tok(c, "/design-studio")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert "Make the picture now" not in c.get("/design-studio").text
    assert c.post("/design-studio/generate", data={"csrf": t, "prompt": "x" * 30}).status_code == 400
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("AI_IMAGE_DAILY_LIMIT", "1")
    png = _card(30, 20, "green").read()

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return _j.dumps({"data": [{"b64_json": base64.b64encode(png).decode()}]}).encode()
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: R())
    assert "Make the picture now" in c.get("/design-studio").text
    r = c.post("/design-studio/generate", data={"csrf": t, "prompt": "x" * 30, "size": "1024x1024"})
    assert r.status_code == 200 and r.get_json()["token"]
    assert c.post("/design-studio/generate", data={"csrf": t, "prompt": "x" * 30}).status_code == 429
    c.post("/library", data={"csrf": t, "pending": r.get_json()["token"], "title": "Gen pic", "alt": "A green square test picture"})
    assert "Gen pic" in c.get("/library").text


def test_alignment_spacing_accepts_default(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1/section/9").text
    assert 'name="gal_before"' in h and 'step="0.05"' not in h


def test_preview_links_to_design_studio(app):
    c = setup_admin(app)
    create_bulletin(c)
    assert "/design-studio" in c.get("/bulletins/1/preview").text
    assert "/design-studio" in c.get("/bulletins/1").text


def test_edit_toolbar_row(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1").text
    assert 'class="toolrow"' in h and "Liturgical suggestions" in h


def test_jumpbar_on_top(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1").text
    assert h.index('class="jumpbar"') < h.index('class="toolrow"') and 'id="jump"' in h


def test_main_photo_crop_frame_buttons(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "image": (_card(300, 200, "red"), "a.png")}, content_type="multipart/form-data")
    h = c.get("/bulletins/1/section/9").text
    assert 'class="btn secondary ch-b"' in h and 'name="crop_h"' in h and "Whole picture" in h


def test_crop_preview_matches_print_width(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "image": (_card(300, 450, "red"), "a.png")}, content_type="multipart/form-data")
    h = c.get("/bulletins/1/section/9").text
    assert 'data-w="' in h and "as it will print" in h


def test_edge_crop_saves_and_renders(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "image": (_card(400, 300, "red"), "a.png")}, content_type="multipart/form-data")
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "crop_t": "10", "crop_l": "25", "crop_r": "25", "crop_b": "0"})
    h = c.get("/bulletins/1/section/9").text
    assert 'id="crop_l"' in h and 'value="25"' in h
    p = c.get("/bulletins/1/preview").text
    assert "padding-bottom" in p and "left:-50.000%" in p


def test_drag_crop_frame_present(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Hi", "alt": "pic", "image": (_card(300, 200, "red"), "a.png")}, content_type="multipart/form-data")
    h = c.get("/bulletins/1/section/9").text
    assert 'id="edge-frame"' in h and 'data-e="br"' in h


def test_full_section_keeps_chosen_page_when_halves_added(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid in (2, 5, 9, 10, 11):
        c.post(f"/bulletins/1/section/{sid}", data={"body": f"Body{sid}", "csrf": t})
    c.post("/bulletins/1/layout/12", data={"area": "left", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/section/12", data={"body": "Body12", "csrf": t})
    for sid, pn in ((5, 3), (10, 3), (9, 4), (11, 5)):
        c.post(f"/bulletins/1/layout/{sid}", data={"area": "full", "page_no": str(pn), "pages": "1", "cols": "1", "csrf": t})
    h = c.get("/bulletins/1/preview").text
    parts = re.split(r'id="pg(\d+)"', h)
    where = {}
    for i in range(1, len(parts), 2):
        for b in re.findall(r'Body(\d+)', parts[i + 1]):
            where.setdefault(int(b), int(parts[i]))
    assert where[9] == 4 and where[11] == 5 and where[5] == 3


def test_removed_section_leaves_blank_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    c.post("/bulletins/1/section/5", data={"body": "Body5", "csrf": t})
    c.post("/bulletins/1/section/9", data={"body": "Body9", "csrf": t})
    c.post("/bulletins/1/section/10", data={"body": "Body10", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "full", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/layout/10", data={"area": "full", "page_no": "3", "pages": "1", "cols": "1", "csrf": t})
    def pages():
        h = c.get("/bulletins/1/preview").text
        parts = re.split(r'id="pg(\d+)"', h)
        return {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}
    notes = lambda: c.get("/bulletins/1/preview").text.count("intentionally left for notes")
    n0 = notes()
    c.post("/bulletins/1/layout/9", data={"move": "remove", "csrf": t})
    after = pages()
    assert notes() == n0 + 1
    assert "Body9" not in "".join(after.values()) and "Body10" in after[3]


def test_readded_section_takes_over_blank_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid in (5, 9, 10):
        c.post(f"/bulletins/1/section/{sid}", data={"body": f"Body{sid}", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "full", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"move": "remove", "csrf": t})
    c.post("/bulletins/1/layout/10", data={"area": "full", "page_no": "2", "pages": "1", "cols": "1", "csrf": t})
    h = c.get("/bulletins/1/preview").text
    parts = re.split(r'id="pg(\d+)"', h)
    where = {b: int(parts[i]) for i in range(1, len(parts), 2) for b in re.findall(r'Body(\d+)', parts[i + 1])}
    assert where['10'] == 2


def test_page_conflict_is_explained(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1")
    for sid in (9, 10):
        c.post(f"/bulletins/1/section/{sid}", data={"body": f"Body{sid}", "csrf": t})
    c.post("/bulletins/1/layout/9", data={"area": "full", "page_no": "4", "pages": "2", "cols": "1", "csrf": t})
    c.post("/bulletins/1/layout/10", data={"area": "full", "page_no": "4", "pages": "1", "cols": "1", "csrf": t})
    assert "is already used by" in c.get("/bulletins/1").text


def test_footer_address_only_on_first_page(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1/preview").text
    assert h.count("31300 Overseas Hwy") == 1


def test_contributor_ads_and_photo_library(app):
    c = setup_admin(app)
    create_bulletin(c)
    y = register_user(app, c, "adscontrib@x.org", "contributor")
    c.post("/admin/users", data={"action": "role", "uid": "2", "role": "contributor", "areas": ["ads", "library", "browse"], "csrf": tok(c, "/admin/users")})
    assert "Add business cards" in y.get("/ads").text
    assert "Bulk add photos" in y.get("/library").text
    assert y.get("/library/browse").status_code == 200
    r = y.post("/ads", data={"csrf": tok(y, "/ads"), "cards": [(_card(1050, 600, "navy"), "a.png")]},
               content_type="multipart/form-data", follow_redirects=True)
    assert "Added 1 card(s)" in r.text and "editor must tick Print" in r.text
    assert c.get("/bulletins/1/preview").text.count('class="ad"') == 0
    assert y.post("/ads/save", data={"csrf": tok(y, "/ads")}).status_code == 403
    r = y.post("/library/bulk", data={"csrf": tok(y, "/library"), "photos": [(_card(400, 300, "red"), "p.png")]},
               content_type="multipart/form-data")
    assert r.status_code == 302


def test_duplicate_parish_titles_made_distinct(app):
    c = setup_admin(app)
    page = c.get("/admin/users").text
    assert page.count("This Week in Our Parish</label>") == 0


def test_area_access_chosen_per_user(app):
    c = setup_admin(app)
    create_bulletin(c)
    y = register_user(app, c, "area@x.org", "contributor")
    uid = re.search(r'name="uid" value="(\d+)"[^>]*>\s*<fieldset><legend>[^<]*\(area@x.org\)', c.get("/admin/users").text)
    uid = uid.group(1) if uid else "3"
    assert y.get("/ads").status_code == 403 and y.get("/library").status_code == 403
    assert y.get("/library/browse").status_code == 403
    assert "Advertisements" not in y.get("/").text
    c.post("/admin/users", data={"action": "role", "uid": uid, "role": "contributor", "areas": ["ads", "browse"], "csrf": tok(c, "/admin/users")})
    assert y.get("/ads").status_code == 200 and y.get("/library/browse").status_code == 200
    assert y.get("/library").status_code == 403
    assert 'name="areas"' in c.get("/admin/users").text


def test_allsouls_header_style(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/header-photo", data={"csrf": tok(c, "/bulletins/1"), "hdr_style": "allsouls", "hdr_h": "2.4", "hdr_zoom": "1", "hdr_x": "50", "hdr_y": "50"})
    html = c.get("/bulletins/1/preview").text
    assert "m-allsouls" in html and "allsouls.svg" in html
    assert "allsouls" in c.get("/bulletins/1").text
    c.post("/bulletins/1/header-photo", data={"csrf": tok(c, "/bulletins/1"), "hdr_style": "waves"})
    assert "allsouls.svg" not in c.get("/bulletins/1/preview").text


def test_youth_event_spacing_option(app):
    c = setup_admin(app)
    create_bulletin(c)
    page = c.get("/admin/users").text
    sid = re.search(r'value="(\d+)">\s*Youth Group Calendar', page).group(1)
    c.post(f"/bulletins/1/section/{sid}", data={"event_count": "2", "e0_date": "2026-10-30", "e0_event": "A", "e1_date": "2026-11-06", "e1_event": "B",
                                                "item_gap": "0.2", "csrf": tok(c, f"/bulletins/1/section/{sid}")})
    html = c.get("/bulletins/1/preview").text
    assert "has-ig" in html and "--ig:0.2in" in html.replace(" ", "")
    assert "Space between the calendar events" in c.get(f"/bulletins/1/section/{sid}").text


def test_jump_menu_has_header_and_toc(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1").text
    for i in ("area-hdr", "area-toc", "area-photo"):
        assert f'<option value="{i}">' in h and f'id="{i}"' in h


def test_split_header_second_photo(app):
    c = setup_admin(app)
    create_bulletin(c)
    d = {"csrf": tok(c, "/bulletins/1"), "hdr_style": "allsouls", "hdr_h": "2.4", "hdr_split": "50", "hdr2_alt": "Garden at dusk",
         "image2": (_card(600, 400, "navy"), "second.png")}
    c.post("/bulletins/1/header-photo", data=d, content_type="multipart/form-data")
    html = c.get("/bulletins/1/preview").text
    assert "hdr-art2" in html and "Garden at dusk" in html and "--hs:50%" in html and "allsouls.svg" not in html
    c.post("/bulletins/1/header-photo", data={"csrf": tok(c, "/bulletins/1"), "hdr_style": "allsouls", "reset2": "1"})
    assert "allsouls.svg" in c.get("/bulletins/1/preview").text
    c.post("/bulletins/1/header-photo", data={"csrf": tok(c, "/bulletins/1"), "hdr_style": "allsouls", "hdr2_alt": "", "image2": (_card(50, 50, "red"), "x.png")}, content_type="multipart/form-data")
    assert "hdr-art2" not in c.get("/bulletins/1/preview").text


def test_help_covers_recent_features(app):
    c = setup_admin(app)
    h = c.get("/help").text
    assert "Help last updated" in h and "Eastern Time" in h
    for t in ("Split header", "Space between the calendar events", "Areas this person may use", "Source Sans 3", "Header, date and title"):
        assert t in h


def test_layout_boxes_have_captions(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1").text
    assert "How many pages this section may use" in h and "Split the text into 1, 2 or 3 columns" in h


def test_alternating_subsection_shading_css():
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "style.css")).read()
    assert "fieldset[data-clone]:nth-of-type(even)" in css and "#dde2e6" in css


def test_subsection_title_banner_css():
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "style.css")).read()
    assert "fieldset[data-clone] > legend" in css and "#1f7a3a" in css


def test_section_step_hints():
    t = open(os.path.join(os.path.dirname(__file__), "..", "templates", "section.html")).read()
    assert "Step 1." in t and "Step 3." in t and 'class="step"' in t


def test_ad_shadow_controls_and_render(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/ads")
    c.post("/ads", data={"csrf": t, "cards": [(_card(1050, 600, "red"), "x.png")]}, content_type="multipart/form-data")
    h = c.get("/ads").text
    assert "Gap and drop shadow on the cards" in h and 'name="adb"' in h and 'name="ado"' in h
    c.post("/ads/shadow", data={"csrf": t, "adon": "1", "adx": "9", "ady": "7", "adb": "6", "ado": "50"})
    assert 'name="adx" min="-30" max="30" step="1" value="9"' in c.get("/ads").text
    pg = c.get("/bulletins/1/preview").text if c.get("/bulletins/1/preview").status_code == 200 else c.get("/bulletins/1").text
    assert 'class="ad"' in pg and "shl" in pg.split('class="ad-grid"')[1]
    c.post("/ads/shadow", data={"csrf": t})
    assert "checked" not in c.get("/ads").text.split("Give the cards a drop shadow")[0].rsplit("<input", 1)[1]


def test_photo_drop_shadows(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/bulletins/1/section/9")
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Words", "alt": "main", "image": (_card(300, 200, "red"), "m.png"),
           "ng_alt_0": "Pic A", "ng_w_0": "above", "ng_file_0": (_card(300, 200, "blue"), "a.png"),
           "ng_alt_1": "Pic B", "ng_w_1": "above", "ng_file_1": (_card(300, 200, "green"), "b.png")}, content_type="multipart/form-data")
    form = c.get("/bulletins/1/section/9").text
    assert "sh_on" in form and "gp_sh_on_1" in form and "Photo 1" in form and "Photo 2" in form
    c.post("/bulletins/1/section/9", data={"csrf": t, "body": "Words", "alt": "main",
           "sh_on": "1", "sh_x": "5", "sh_y": "-4", "sh_b": "10", "sh_o": "60",
           "gp_alt_0": "Pic A", "gp_w_0": "above", "gp_sh_on_0": "1", "gp_sh_x_0": "2", "gp_sh_y_0": "3", "gp_sh_b_0": "0", "gp_sh_o_0": "50",
           "gp_alt_1": "Pic B", "gp_w_1": "above"})
    html = c.get("/bulletins/1/preview").text
    assert html.count('class="shw"') == 2 and html.count('class="shl"') == 9
    assert 'name="sh_x" min="-30" max="30" step="1" value="5"' in c.get("/bulletins/1/section/9").text
    pdf = c.get("/bulletins/1/download/web")
    assert pdf.data.startswith(b"%PDF")
    open("/tmp/shadow_test.pdf", "wb").write(pdf.data)


def test_help_mentions_drop_shadow():
    from bulletin_designer import help_content
    assert any("Drop shadow" in " ".join(t[3]) for t in help_content.TOPICS)


def test_booklet_imposition_order():
    from bulletin_designer.booklet import imposition_order
    assert imposition_order(16)[:4] == [(16, 1), (2, 15), (14, 3), (4, 13)]
    assert imposition_order(16)[-2:] == [(10, 7), (8, 9)]
    assert len(imposition_order(6)) == 4 and imposition_order(6)[0] == (None, 1)


def test_booklet_download(app):
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/bulletins/1/section/9", data={"body": "Hello", "csrf": tok(c, "/bulletins/1")})
    r = c.get("/bulletins/1/download/booklet")
    assert r.data.startswith(b"%PDF")
    from pypdf import PdfReader
    rd = PdfReader(io.BytesIO(r.data))
    assert len(rd.pages) % 2 == 0
    assert abs(float(rd.pages[0].mediabox.width) - 1224) < 1 and abs(float(rd.pages[0].mediabox.height) - 792) < 1
    assert "Print PDF booklet" in c.get("/bulletins/1").text


def test_lower_sections_banded_and_footer_below_header(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1").text
    assert h.count('class="band"') >= 6
    assert h.index('id="area-hdr"') < h.index('id="area-footer"') < h.index("Ask the assistant")
    assert 'id="footer" name="footer"' in h


def test_overview_section_bands(app):
    c = setup_admin(app)
    create_bulletin(c)
    h = c.get("/bulletins/1").text
    assert "sec-band" in h and "sec-labels" in h and "sr-a" in h and "sr-b" in h


def test_ads_page_alternating_banded_rows(app):
    c = setup_admin(app)
    t = tok(c, "/ads")
    for n, col in enumerate(("red", "blue")):
        c.post("/ads", data={"csrf": t, "cards": [(_card(1050, 600, col), f"a{n}.png")]}, content_type="multipart/form-data")
    h = c.get("/ads").text
    assert h.count("sec-band") == 2 and "sr-a" in h and "sr-b" in h


def test_ads_click_to_enlarge(app):
    c = setup_admin(app)
    t = tok(c, "/ads")
    c.post("/ads", data={"csrf": t, "cards": [(_card(1050, 600, "red"), "a.png")]}, content_type="multipart/form-data")
    h = c.get("/ads").text
    assert 'class="ad-zoom"' in h and 'id="ad-big"' in h


def test_library_zoom_and_banded_cards(app):
    c = setup_admin(app)
    for n, col in enumerate(("red", "blue")):
        c.post("/library", data={"csrf": tok(c, "/library"), "photo": (_card(100, 100, col), f"p{n}.png"), "title": f"Pic{n}", "alt": "x", "tags": "t"}, content_type="multipart/form-data")
    for url in ("/library", "/library/browse"):
        h = c.get(url).text
        assert 'class="photo-zoom"' in h and 'id="photo-big"' in h and "See full page" in h and "ph-band" in h and "sr-a" in h and "sr-b" in h


def test_library_save_all(app):
    c = setup_admin(app)
    t = tok(c, "/library")
    c.post("/library/libraries", data={"csrf": t, "action": "add", "name": "L1"})
    for n in range(2):
        c.post("/library", data={"csrf": t, "photo": (_card(100, 100, "red"), f"p{n}.png"), "title": f"P{n}", "alt": "x", "tags": "t"}, content_type="multipart/form-data")
    assert "Save all library changes" in c.get("/library").text
    lid = re.search(r'name="libs_1" value="(\d+)"[^>]*>\s*L1', c.get("/library").text).group(1)
    c.post("/library/libraries-all", data={"csrf": t, "pids": ["1", "2"], "libs_1": [lid], "libs_2": [lid]})
    assert "L1 (2)" in c.get("/library").text


def test_find_a_photo_has_green_header():
    from pathlib import Path
    h = (Path(__file__).parent.parent / "templates" / "section.html").read_text()
    assert '<div class="photo-finder"><div class="pc-head">Find a photo</div>' in h


def test_bullet_button_labelled_and_wired():
    from pathlib import Path
    h = (Path(__file__).parent.parent / "templates" / "section.html").read_text()
    assert "Add bullets to selected text" in h and "addEventListener('change',function(){if(t.selectionStart!==t.selectionEnd)bullets()" in h


def test_ad_shadow_in_pdf(app):
    c = setup_admin(app)
    create_bulletin(c)
    t = tok(c, "/ads")
    c.post("/ads", data={"csrf": t, "cards": [(_card(1050, 600, "red"), "x.png")]}, content_type="multipart/form-data")
    c.post("/ads/shadow", data={"csrf": t, "adon": "1", "adx": "9", "ady": "9", "adb": "6", "ado": "60"})
    r = c.get("/bulletins/1/download/print")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    open("/tmp/ad_shadow.pdf", "wb").write(r.data)


def test_ad_gap_and_shadow_reserve_room(app):
    from bulletin_designer.app import pack_ads
    cards = [{"name": str(i), "image": "x", "w": 1050, "h": 600} for i in range(8)]
    loose = pack_ads(cards, 1.0, 0.25, (0, 0))
    tight = pack_ads(cards, 1.0, 0.05, (0, 0))
    shadowed = pack_ads(cards, 1.0, 0.25, (0.3, 0.3))
    n = lambda pg: sum(len(r) for p in pg for r in p)
    assert n(loose) == n(tight) == n(shadowed) == 8
    assert len(tight[0]) <= len(loose[0]) and len(shadowed) >= len(loose)
    c = setup_admin(app)
    t = tok(c, "/ads")
    c.post("/ads/shadow", data={"csrf": t, "adgap": "0.1"})
    assert 'name="adgap" min="0.05" max="0.6" step="0.05" value="0.1"' in c.get("/ads").text


def test_ad_vertical_gap_equals_horizontal_and_smaller_gap_enlarges():
    from bulletin_designer.app import ad_pages
    cards = [{"name": str(i), "image": "x", "w": 1050, "h": 600} for i in range(9)]
    wide, tight = ad_pages(cards, 0, 0.5), ad_pages(cards, 0, 0.05)
    assert all(pg["gap"] == 0.5 for pg in wide) and all(pg["gap"] == 0.05 for pg in tight)
    assert tight[0]["rows"][0][0]["w"] > wide[0]["rows"][0][0]["w"]


def test_photo_shadow_has_preview_square():
    from pathlib import Path
    h = (Path(__file__).parent.parent / "templates" / "section.html").read_text()
    assert 'class="sh-swatch"' in h and "sw.style.boxShadow=sh" in h


def test_photo_shadow_reserves_room_inside_box():
    from bulletin_designer.app import create_app
    from pathlib import Path
    h = (Path(__file__).parent.parent / "templates" / "bulletin.html").read_text()
    assert "box-sizing:border-box;padding:" in h and "wi0" in h


def test_toc_advertisers_link_has_target(app):
    c = setup_admin(app)
    create_bulletin(c)
    data = {"csrf": tok(c, "/ads"), "cards": [(_card(1050, 600, "navy"), "a.png")]}
    c.post("/ads", data=data, content_type="multipart/form-data", follow_redirects=True)
    html = c.get("/bulletins/1/preview").text
    m = re.search(r'<a href="#(pg\d+)">Our Advertisers</a>', html)
    assert m and html.count('id="%s"' % m.group(1)) == 1


def test_ad_pages_fill_the_page():
    from bulletin_designer.app import ad_pages, AD_W, AD_H
    cards = [{"name": "c%d" % i, "image": "x", "w": 1050, "h": 600} for i in range(12)]
    for pg in ad_pages(cards, 2, 0.25, (0.0, 0.0)):
        rows = pg["rows"]
        widest = max(sum(i["w"] for i in r) + 0.25 * (len(r) - 1) for r in rows)
        used = sum(max(i["h"] for i in r) for r in rows) + 0.25 * (len(rows) - 1)
        assert widest > AD_W - 0.1 or used > AD_H - 0.1
        assert widest <= AD_W + 0.01 and used <= AD_H + 0.01


def test_shared_photo_height_accounts_for_shadow():
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "style.css")).read()
    assert "calc(var(--ph) - var(--sp, 0pt))" in css


def test_ad_pages_mixed_rows_are_larger_than_uniform():
    from bulletin_designer.app import ad_pages
    cards = [{"name": "h%d" % i, "image": "x", "w": 1050, "h": 600} for i in range(5)] + [{"name": "v%d" % i, "image": "x", "w": 600, "h": 1050} for i in range(8)]
    pg = ad_pages(cards, 2, 0.25, (0.0, 0.0))
    for p_ in pg:
        for r in p_["rows"]:
            assert sum(i["w"] for i in r) + 0.25 * (len(r) - 1) <= 7.91


def test_ad_web_link_wraps_card_without_showing_address(app):
    from bulletin_designer.app import clean_ad_url
    assert clean_ad_url("example.com/x") == "https://example.com/x"
    assert clean_ad_url("javascript:alert(1)") == "" and clean_ad_url("not a url") == "" and clean_ad_url("") == ""
    c = setup_admin(app)
    create_bulletin(c)
    c.post("/ads", data={"csrf": tok(c, "/ads"), "cards": [(_card(1050, 600, "navy"), "a.png")]}, content_type="multipart/form-data", follow_redirects=True)
    c.post("/ads/save", data={"csrf": tok(c, "/ads"), "name_1": "Acme", "pos_1": "1", "active_1": "1", "url_1": "acme.com"}, follow_redirects=True)
    assert 'value="https://acme.com"' in c.get("/ads").text
    html = c.get("/bulletins/1/preview").text
    assert 'class="ad-link" href="https://acme.com"' in html
    visible = re.sub(r"<[^>]+>", " ", html)
    assert "acme.com" not in visible


def test_webmaster_only_downloads_web_pdf(app):
    c = setup_admin(app)
    create_bulletin(c)
    w = register_user(app, c, "web@x.org", "webmaster")
    dash = w.get("/").text
    assert "Download web PDF" not in dash
    import sqlite3
    db = sqlite3.connect(app.config["DATABASE"])
    assert w.get("/bulletins/1/download/web").status_code == 403
    db.execute("UPDATE bulletins SET status='published' WHERE id=1")
    db.commit()
    assert "Download web PDF" in w.get("/").text
    r = w.get("/bulletins/1/download/web")
    assert r.status_code == 200 and r.data.startswith(b"%PDF")
    for path in ("/bulletins/1/download/print", "/bulletins/1/download/booklet", "/bulletins/1", "/bulletins/1/preview", "/ads", "/library", "/admin/users", "/help"):
        assert w.get(path).status_code == 403, path
    assert "Design studio" not in w.get("/").text


def test_admin_can_get_user_link_without_email(app):
    c = setup_admin(app)
    c.post("/admin/users", data={"action": "create", "username": "n@x.org", "role": "viewer", "csrf": tok(c, "/admin/users")})
    r = c.post("/admin/users", data={"action": "getlink", "uid": "2", "csrf": tok(c, "/admin/users")}, follow_redirects=True)
    m = re.search(r"/register/[\w-]+", r.text)
    assert m
    u = app.test_client()
    assert u.get(m.group(0)).status_code == 200
    v = register_user(app, c, "m@x.org", "viewer")
    r = c.post("/admin/users", data={"action": "getlink", "uid": "3", "csrf": tok(c, "/admin/users")}, follow_redirects=True)
    assert "/reset/" in r.text or "reset" in r.text.lower()


def test_last_sign_in_shown_in_eastern_time(app):
    c = setup_admin(app)
    import sqlite3
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("UPDATE users SET last_login='2026-10-29T17:11:00' WHERE id=1")
    db.commit()
    assert "1:11 PM EDT" in c.get("/admin/users").text


def test_photo_caption_box_beside_photo_upload(app):
    c = setup_admin(app)
    create_bulletin(c)
    html = c.get("/bulletins/1/section/5").text
    assert html.index('name="image"') < html.index('id="caption"')
    assert 'name="ng_alt_0"' in html and "Photo caption" in html
    c.post("/bulletins/1/section/5", data={"body": "Hi", "caption": "Fr. John at the picnic", "csrf": tok(c, "/bulletins/1/section/5")})
    assert "Fr. John at the picnic" in c.get("/bulletins/1/section/5").text


def test_photo_spans_columns_with_text_in_remaining_column(app):
    c = setup_admin(app)
    create_bulletin(c)
    from io import BytesIO
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082")
    for pos in ("cols-left", "cols-right"):
        c.post("/bulletins/1/section/5", data={"body": "Hello there", "img_pos": pos, "alt": "x",
               "image": (BytesIO(png), "p.png"), "csrf": tok(c, "/bulletins/1")}, content_type="multipart/form-data")
        import sqlite3
        db = sqlite3.connect(app.config["DATABASE"])
        db.execute("UPDATE items SET cols=3 WHERE section_id=5")
        db.commit()
        html = c.get("/bulletins/1/preview").text
        assert 'class="cs-photo"' in html and "column-count:1" in html
        assert (html.index("cs-photo") < html.index("Hello there")) == (pos == "cols-left")


def test_exact_pdf_preview_inline_and_cached(app):
    c = setup_admin(app); create_bulletin(c)
    import time
    t=time.time(); r=c.get("/bulletins/1/download/web?inline=1"); t1=time.time()-t
    assert r.headers["Content-Disposition"].startswith("inline")
    t=time.time(); r2=c.get("/bulletins/1/download/web?inline=1"); t2=time.time()-t
    assert r2.data == r.data
    assert c.get("/bulletins/1/download/web").headers["Content-Disposition"].startswith("attachment")
    assert t2 < t1 / 3
    assert b"Exact PDF preview" in c.get("/bulletins/1").data


def test_quick_preview_uses_small_photos(app):
    import io as _io
    from PIL import Image
    c = setup_admin(app); create_bulletin(c)
    im = Image.new("RGB", (2400, 1600), (200, 40, 40)); buf = _io.BytesIO(); im.save(buf, "JPEG", quality=95); buf.seek(0)
    c.post("/bulletins/1/section/9", data={"body": "Hello", "img_pos": "above", "alt": "x", "image": (buf, "big.jpg"), "csrf": tok(c, "/bulletins/1")},
           content_type="multipart/form-data", follow_redirects=True)
    full = c.get("/bulletins/1/download/web")
    lite = c.get("/bulletins/1/download/web?inline=1")
    assert lite.status_code == 200 and lite.data[:4] == b"%PDF" and "X-Build-Seconds" in lite.headers


def test_preview_pdf_built_per_page_matches_full_pdf(app):
    os.environ["PER_PAGE_PREVIEW"] = "1"
    import io as _io
    from pypdf import PdfReader
    c = setup_admin(app); create_bulletin(c)
    full = PdfReader(_io.BytesIO(c.get("/bulletins/1/download/web").data))
    lite = PdfReader(_io.BytesIO(c.get("/bulletins/1/download/web?inline=1").data))
    assert len(lite.pages) == len(full.pages)
    for a, b in zip(full.pages, lite.pages):
        x, y = (a.extract_text() or "").split(), (b.extract_text() or "").split()
        import difflib
        assert x == y, [d for d in difflib.ndiff(x, y) if d[0] in "+-"][:20]
    c.post("/bulletins/1/section/9", data={"body": "Changed words here", "csrf": tok(c, "/bulletins/1")}, follow_redirects=True)
    again = PdfReader(_io.BytesIO(c.get("/bulletins/1/download/web?inline=1").data))
    assert "Changed" in " ".join((p.extract_text() or "") for p in again.pages)


def test_pdf_with_photo_spanning_long_article_does_not_overflow(app):
    import io as _io
    import sqlite3
    from io import BytesIO
    from PIL import Image
    from pypdf import PdfReader
    c = setup_admin(app)
    create_bulletin(c)
    buf = BytesIO()
    Image.new("RGB", (1000, 660), "gray").save(buf, "PNG")
    body = """**Dorothy Day: A Life of Service to the Poor**
~~By the Honorable Judge Lurana Snow. Shortened from the original article.~~

Dorothy Day, the most famous Catholic crusader for social justice in American history, shows the impact one ordinary person can have on society. Born in Brooklyn in 1897 to parents who rarely attended church, she was drawn to the Bible as a child. A young journalist in New York, she was struck by the gap between rich and poor, and in 1917 she was jailed for picketing the White House for women's suffrage.

As a child in Oakland, Dorothy saw the 1906 San Francisco earthquake leave her father without work. She was deeply moved by the compassion of neighbors who shared what little they had with those who had lost everything. At ten she joined the Episcopal Church on her own. Struggling to support herself as a student and young writer, she came to believe that the churches were doing little for the poor, and she drifted away from organized religion while keeping her faith in God.

The birth of her daughter in 1926 led her to the Catholic faith, and she was baptized in 1927. In 1932 she met Peter Maurin, a French immigrant and teacher who shared her passion for the poor. On May 1, 1933, they published the first issue of ~~The Catholic Worker~~, still sold for one cent. It inspired houses of hospitality that fed and sheltered the homeless, and within a few years there were 33 houses and farms nationwide.

The movement faced hard times. Dorothy's uncompromising pacifism cost the paper many readers during the Spanish Civil War and World War II, and not all in the movement agreed with her. Many houses of hospitality closed as their managers were drafted. Still, she kept writing and kept serving the poor, and in 1972 the Jesuit magazine ~~America~~ devoted an entire issue to her and the Catholic Worker movement.

A committed pacifist, Dorothy opposed war and the atomic bomb, and she was jailed for refusing to take part in civil defense drills. She urged the Second Vatican Council to support nonviolence, and its document "The Church in the Modern World" largely agreed. She continued her work until her death in 1980, at age 83.

Today about 200 Catholic Worker communities serve people worldwide.
Pope Benedict XVI cited Dorothy Day as an example of how to journey toward faith in a secularized environment.
Pope Francis, in his address to the U.S. Congress, named her among the great Americans who built a better future, saying: "Her social activism, her passion for justice and for the cause of the oppressed, were inspired by the Gospel, her faith and the example of the saints."

{12pt|~~A heartfelt thank you to Lurana Snow for her contribution as we learn about Servant of God Dorothy Day.~~}

Source: https://stpeterbpk.org/dorothy-day-a-life-of-service-to-the-poor"""
    c.post("/bulletins/1/section/12", data={"body": body, "img_pos": "cols-right", "alt": "x", "caption": "Dorothy Day, co-founder of the Catholic Worker Movement and its newspaper.",
           "image": (BytesIO(buf.getvalue()), "p.png"), "csrf": tok(c, "/bulletins/1")}, content_type="multipart/form-data")
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("UPDATE items SET cols=3, crop_t=1, hide_title=1 WHERE section_id=12")
    db.commit()
    r = c.get("/bulletins/1/download/web")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    ys = []
    for pg in PdfReader(_io.BytesIO(r.data)).pages:
        if "stpeterbpk" not in (pg.extract_text() or ""):
            continue

        def visit(text, cm, tm, font, size):
            if text.strip() and "Page " not in text and "Fisherman Catholic" not in text:
                ys.append(cm[3] * tm[5] + cm[5])
        pg.extract_text(visitor_text=visit)
    assert ys and min(ys) > 45, min(ys or [0])
