from bulletin_designer import choir
from tests.test_bulletin import setup_admin, tok, app  # noqa: F401


def _song(label, title, setting=""):
    return {"label": label, "title": title, "setting": setting, "composer": ""}


def test_diff_songs_detects_swapped_song():
    old = [_song("Entrance", "For All the Saints"), _song("Communion", "Look Beyond")]
    new = [_song("Entrance", "For All the Saints"), _song("Communion", "I Am the Bread of Life")]
    added, removed = choir.diff_songs(old, new)
    assert [s["title"] for s in added] == ["I Am the Bread of Life"]
    assert [s["title"] for s in removed] == ["Look Beyond"]


def test_choir_pages_load_for_admin(app):
    c = setup_admin(app)
    for url in ("/choir", "/choir/find", "/choir/library"):
        assert c.get(url).status_code == 200, url
    t = tok(c, "/choir")
    r = c.post("/choir/outline", data={"csrf": t, "outline_text": "ALL SAINTS\nNovember 01, 2026\nINTRODUCTORY RITES\nEntrance For All the Saints (SINE NOMINE) BB26-718\n"})
    assert r.status_code == 302 and "/choir/draft/" in r.headers["Location"]
    assert c.get(r.headers["Location"]).status_code == 200


def test_unknown_packet_link_is_404(app):
    assert app.test_client().get("/choir/get/" + "a" * 22).status_code == 404


def test_separate_packets_per_instrument_and_share_message(app):
    import io
    import os
    from datetime import date

    from pypdf import PdfReader
    from reportlab.pdfgen import canvas

    folder = os.path.join(choir.library_dir(app), "books")
    books = []
    for bid, edition in (("k", "keyboard"), ("g", "guitar"), ("s", "solo")):
        buf = io.BytesIO()
        cv = canvas.Canvas(buf)
        cv.drawString(72, 720, f"{edition} page")
        cv.save()
        with open(os.path.join(folder, bid + ".pdf"), "wb") as f:
            f.write(buf.getvalue())
        books.append({"id": bid, "name": edition, "code": "BB26", "edition": edition, "file": bid + ".pdf",
                      "page_offset": 0, "entries": []})
    choir.save_library(app, {"books": books})

    def src(bid, ed):
        return {"book_id": bid, "book_name": ed, "edition": ed, "start": 1, "end": 1, "entry_title": "X", "entry_number": ""}

    songs = [
        {"label": "Entrance", "title": "Song A", "include": True, "primary": src("k", "keyboard"),
         "guitar": src("g", "guitar"), "solo": None},
        {"label": "Psalm", "title": "Psalm B", "kind": "psalm", "include": True, "primary": src("k", "keyboard"),
         "guitar": None, "solo": None},
    ]
    header = {"title": "Test Sunday", "date": date(2026, 11, 8)}
    kb, _ = choir.build_packet(app, header, songs, False, edition="keyboard")
    gt, miss_g = choir.build_packet(app, header, songs, False, edition="guitar")
    so, _ = choir.build_packet(app, header, songs, False, edition="solo")
    assert len(PdfReader(io.BytesIO(kb)).pages) == 3  # cover + 2 songs
    assert len(PdfReader(io.BytesIO(gt)).pages) == 3  # cover + guitar song + psalm
    assert "Entrance: Song A" not in miss_g
    assert len(PdfReader(io.BytesIO(so)).pages) == 2  # cover + psalm only
    nothing, _ = choir.build_packet(app, header, [dict(songs[0], guitar=None)], False, edition="guitar")
    assert nothing is None

    metas = [choir.publish_packet(app, header, pdf, songs, edition=e) for e, pdf in (("keyboard", kb), ("guitar", gt), ("solo", so))]
    assert len({m["token"] for m in metas}) == 3
    again = choir.publish_packet(app, header, kb, songs, edition="keyboard")
    assert again["token"] == metas[0]["token"]

    c = setup_admin(app)
    page = c.get("/choir").get_data(as_text=True)
    assert page.count("sheet music for November 8:") == 3
    for m in metas:
        assert c.get("/choir/get/" + m["token"]).status_code == 200


def test_book_page_images_for_psalm_by_date(app):
    import io
    import os
    from datetime import date

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf)
    cv.drawString(72, 720, "psalm page")
    cv.showPage()
    cv.drawString(72, 720, "acclamation page")
    cv.save()
    with open(os.path.join(choir.library_dir(app), "books", "ra.pdf"), "wb") as f:
        f.write(buf.getvalue())
    entries = [{"number": "", "title": "X – Responsorial Psalm", "start": 1, "end": 1, "kind": "psalm", "date": "2026-11-08"},
               {"number": "", "title": "X – Gospel Acclamation", "start": 2, "end": 2, "kind": "acclamation", "date": "2026-11-08"}]
    choir.save_library(app, {"books": [{"id": "ra", "name": "RA", "code": "RA26", "edition": "keyboard", "file": "ra.pdf",
                                        "page_offset": 0, "entries": entries}]})
    song = {"label": "Responsorial Psalm", "title": "Lord, This Is the People", "setting": "", "composer": "", "book": "", "number": "", "kind": "psalm"}
    imgs = choir.book_page_images(app, song, date(2026, 11, 8))
    assert len(imgs) == 1 and imgs[0][:4] == b"\x89PNG"
    assert choir.book_page_images(app, song, date(2026, 11, 15)) == []


def test_respond_acclaim_upload_generates_entries(app):
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf)
    cv.drawString(72, 720, "2027 Keyboard Edition")
    cv.drawString(72, 700, "November 29, 2026 - November 27, 2027")
    cv.showPage()
    cv.drawString(72, 750, "4")
    cv.drawString(72, 730, "Home | Indexes | List of Page Numbers")
    cv.drawString(72, 710, "First Sunday of Advent")
    cv.drawString(72, 690, "November 29")
    cv.drawString(72, 670, "Responsorial Psalm: Psalm 80")
    cv.showPage()
    cv.drawString(72, 750, "5")
    cv.drawString(72, 730, "FIRST SUNDAY OF ADVENT, cont. (2)")
    cv.drawString(72, 710, "Gospel Acclamation: Psalm 85:8")
    cv.showPage()
    cv.drawString(72, 750, "32")
    cv.drawString(72, 730, "Third Sunday in Ordinary Time")
    cv.drawString(72, 710, "January 24")
    cv.drawString(72, 690, "Responsorial Psalm: Psalm 19")
    cv.showPage()
    cv.drawString(72, 750, "33")
    cv.drawString(72, 730, "THIRD SUNDAY IN ORDINARY TIME, cont. (2)")
    cv.drawString(72, 710, "Gospel Acclamation: Luke 4:18")
    cv.save()
    buf.seek(0)

    c = setup_admin(app)
    r = c.post("/choir/library/add", data={
        "csrf": tok(c, "/choir/library"),
        "name": "Respond and Acclaim 2027",
        "code": "RA27",
        "edition": "keyboard",
        "page_offset": "0",
        "entries": "",
        "pdf": (buf, "Respond_And_Acclaim_2027.pdf"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert r.status_code == 200
    entries = choir.load_library(app)["books"][0]["entries"]
    assert [(e["kind"], e["date"], e["start"]) for e in entries] == [
        ("psalm", "2026-11-29", 4),
        ("acclamation", "2026-11-29", 5),
        ("psalm", "2027-01-24", 32),
        ("acclamation", "2027-01-24", 33),
    ]


def test_library_page_repairs_existing_empty_respond_acclaim_book(app):
    import io
    import os

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf)
    cv.drawString(72, 720, "2027 Keyboard Edition")
    cv.drawString(72, 700, "November 29, 2026 - November 27, 2027")
    cv.showPage()
    cv.drawString(72, 750, "4")
    cv.drawString(72, 710, "First Sunday of Advent")
    cv.drawString(72, 690, "November 29")
    cv.drawString(72, 670, "Responsorial Psalm: Psalm 80")
    cv.showPage()
    cv.drawString(72, 750, "5")
    cv.drawString(72, 710, "Gospel Acclamation: Psalm 85:8")
    cv.save()
    folder = os.path.join(choir.library_dir(app), "books")
    with open(os.path.join(folder, "ra27.pdf"), "wb") as fh:
        fh.write(buf.getvalue())
    choir.save_library(app, {"books": [{
        "id": "ra27",
        "name": "Respond & Acclaim 2027",
        "code": "RA27",
        "edition": "keyboard",
        "file": "ra27.pdf",
        "page_offset": 0,
        "entries": [],
    }]})

    c = setup_admin(app)
    page = c.get("/choir/library")
    assert b"Generated entries from the PDF" in page.data
    assert len(choir.load_library(app)["books"][0]["entries"]) == 2


def test_breaking_bread_upload_generates_song_entries(app):
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    cv = canvas.Canvas(buf)
    for _ in range(12):
        cv.drawString(72, 720, "Front matter")
        cv.showPage()
    cv.drawString(72, 720, "101 Amazing Grace")
    cv.showPage()
    cv.drawString(72, 720, "101 - Amazing Grace, cont.")
    cv.showPage()
    cv.drawString(72, 720, "102 Be Not Afraid")
    cv.save()
    buf.seek(0)

    c = setup_admin(app)
    c.post("/choir/library/add", data={
        "csrf": tok(c, "/choir/library"),
        "name": "Breaking Bread 2027 Keyboard",
        "code": "BB27",
        "edition": "keyboard",
        "page_offset": "0",
        "entries": "",
        "pdf": (buf, "Breaking_Bread_2027_Keyboard.pdf"),
    }, content_type="multipart/form-data")
    entries = choir.load_library(app)["books"][0]["entries"]
    assert entries == [
        {"number": "101", "title": "Amazing Grace", "start": 13, "end": 14},
        {"number": "102", "title": "Be Not Afraid", "start": 15, "end": 15},
    ]
    path = choir.book_path(app, choir.load_library(app)["books"][0])
    assert choir.generate_book_entries(path, "CP4", "Choral Praise 4") == entries
    assert choir.generate_book_entries(path, "SSAIDE", "Spirit & Psalm") == entries
    assert c.get("/choir/library/add", follow_redirects=True).status_code == 200


def test_numbered_song_ranges_include_complete_two_page_song():
    texts = ["Front matter"] * 12 + [
        "101 Amazing Grace",
        "101 - Amazing Grace, cont. (2)",
        "102 Be Not Afraid",
    ]
    assert choir._numbered_entries_from_texts(texts) == [
        {"number": "101", "title": "Amazing Grace", "start": 13, "end": 14},
        {"number": "102", "title": "Be Not Afraid", "start": 15, "end": 15},
    ]


def test_numbered_song_range_recovers_opening_page_when_match_is_continuation():
    texts = ["Front matter"] * 12 + [
        "Opening score whose title extraction was missed",
        "201 - Behold the Lamb, cont. (2)",
        "202 God Has Chosen Me",
    ]
    entries = choir._numbered_entries_from_texts(texts)
    assert entries == [
        {"number": "201", "title": "Behold the Lamb", "start": 13, "end": 14},
        {"number": "202", "title": "God Has Chosen me", "start": 15, "end": 15},
    ]
    matched = choir.match_songs(
        {"books": [{"id": "book", "name": "Keyboard", "code": "BB27", "edition": "keyboard",
                    "file": "book.pdf", "entries": entries}]},
        [{"label": "Communion", "title": "Behold the Lamb", "setting": "", "composer": "",
          "book": "BB27", "number": "201"}],
        None,
    )
    assert (matched[0]["primary"]["start"], matched[0]["primary"]["end"]) == (13, 14)


def test_numbered_song_range_recovers_three_pages_without_absorbing_neighbors():
    texts = ["Front matter"] * 12 + [
        "300 Previous Song",
        "Opening score whose title extraction was missed",
        "301 - Save Us, O Lord, cont. (2)",
        "301 - Save Us, O Lord, cont. (3)",
        "302 Next Song",
    ]
    assert choir._numbered_entries_from_texts(texts) == [
        {"number": "300", "title": "Previous Song", "start": 13, "end": 13},
        {"number": "301", "title": "Save Us, o Lord", "start": 14, "end": 16},
        {"number": "302", "title": "Next Song", "start": 17, "end": 17},
    ]


def test_december_keyboard_packet_keeps_opening_and_continuation_pages(app):
    import io
    import os
    from datetime import date

    from pypdf import PdfReader
    from reportlab.pdfgen import canvas

    page_texts = ["Front matter"] * 12 + [
        "Behold the Lamb opening page",
        "201 - Behold the Lamb, cont. (2)",
        "Save Us, O Lord opening page",
        "301 - Save Us, O Lord, cont. (2)",
        "301 - Save Us, O Lord, cont. (3)",
        "302 Adjacent Song",
    ]
    source = io.BytesIO()
    cv = canvas.Canvas(source)
    for index, text in enumerate(page_texts):
        cv.drawString(72, 720, text)
        if index < len(page_texts) - 1:
            cv.showPage()
    cv.save()
    path = os.path.join(choir.library_dir(app), "books", "bb27.pdf")
    with open(path, "wb") as fh:
        fh.write(source.getvalue())

    entries = choir.generate_book_entries(path, "BB27", "Breaking Bread 2027")
    choir.save_library(app, {"books": [{
        "id": "bb27",
        "name": "Breaking Bread 2027",
        "code": "BB27",
        "edition": "keyboard",
        "file": "bb27.pdf",
        "page_offset": 0,
        "entries": entries,
    }]})
    songs = choir.match_songs(
        choir.load_library(app),
        [
            {"label": "Communion", "title": "Behold the Lamb", "setting": "", "composer": "",
             "book": "BB27", "number": "201"},
            {"label": "Final Song", "title": "Save Us, O Lord", "setting": "", "composer": "",
             "book": "BB27", "number": "301"},
        ],
        date(2026, 12, 13),
    )
    packet, missing = choir.build_packet(
        app, {"title": "Third Sunday of Advent", "date": date(2026, 12, 13)},
        songs, False, edition="keyboard",
    )

    assert missing == []
    texts = [(page.extract_text() or "").strip() for page in PdfReader(io.BytesIO(packet)).pages]
    assert texts[1:] == page_texts[12:17]


def test_requested_book_code_wins_until_that_edition_is_unavailable():
    from datetime import date

    def book(book_id, code):
        return {"id": book_id, "name": code, "code": code, "edition": "keyboard", "file": book_id + ".pdf",
                "entries": [{"number": "459", "title": "Companions on the Journey", "start": 10, "end": 11}]}

    song = {"label": "Final Song", "title": "Companions on the Journey", "setting": "", "composer": "",
            "book": "BB27", "number": "459"}
    matched = choir.match_songs({"books": [book("old", "BB26"), book("new", "BB27")]}, [song], date(2027, 1, 24))[0]
    assert matched["primary"]["book_id"] == "new"

    unavailable = book("empty", "BB27")
    unavailable["entries"] = []
    fallback = choir.match_songs({"books": [book("old", "BB26"), unavailable]}, [song], date(2027, 1, 24))[0]
    assert fallback["primary"]["book_id"] == "old"


def test_requested_book_code_prevents_cross_source_page_matching():
    from datetime import date

    books = [
        {"id": "bb", "name": "Breaking Bread 2027", "code": "BB27", "edition": "keyboard", "file": "bb.pdf",
         "entries": [{"number": "201", "title": "Behold the Lamb", "start": 13, "end": 14}]},
        {"id": "ra", "name": "Respond and Acclaim 2027", "code": "RA27", "edition": "keyboard", "file": "ra.pdf",
         "entries": [
             {"number": "201", "title": "Behold the Lamb", "start": 99, "end": 99},
             {"number": "", "title": "Third Sunday of Advent - Responsorial Psalm",
              "start": 28, "end": 28, "kind": "psalm", "date": "2026-12-13"},
         ]},
    ]
    bb_song = {"label": "Communion", "title": "Behold the Lamb", "setting": "", "composer": "",
               "book": "BB27", "number": "201"}
    ra_song = {"label": "Responsorial Psalm", "title": "Lord, Make Us Turn to You", "setting": "",
               "composer": "", "book": "RA27", "number": "", "kind": "psalm"}

    bb_match, ra_match = choir.match_songs(
        {"books": books}, [bb_song, ra_song], date(2026, 12, 13)
    )
    assert bb_match["primary"]["book_id"] == "bb"
    assert (bb_match["primary"]["start"], bb_match["primary"]["end"]) == (13, 14)
    assert ra_match["primary"]["book_id"] == "ra"
    assert (ra_match["primary"]["start"], ra_match["primary"]["end"]) == (28, 28)


def test_choir_director_role_sees_only_choir(app):
    import sqlite3
    from tests.test_bulletin import setup_admin, tok
    c = setup_admin(app)
    c.post("/admin/users", data={"action": "create", "role": "choir", "username": "dir@example.com", "display_name": "Director",
                                 "csrf": tok(c, "/admin/users")})
    db = sqlite3.connect(app.config["DATABASE"])
    row = db.execute("SELECT id FROM users WHERE username='dir@example.com'").fetchone()
    assert row
    from bulletin_designer.app import ROLES
    assert "choir" in ROLES
    d = app.test_client()
    with d.session_transaction() as sess:
        sess["uid"] = row[0]
        sess["csrf"] = "x"
    db.execute("UPDATE users SET must_reset=0 WHERE id=?", (row[0],)); db.commit()
    page = d.get("/choir/find")
    assert page.status_code == 200 and "Design studio" not in page.text and "Bulletins" not in page.text
    assert d.get("/bulletins/1/preview").status_code == 403
    assert d.get("/").status_code in (302, 308)


def test_year_plan_hides_past_and_links_started_weeks(app):
    from datetime import date, timedelta
    c = setup_admin(app)
    html = c.get("/slides/year").text
    assert 'id="yr-search"' in html and "yr-scroll" in html
    t = date.today().isoformat()
    upcoming = html.split('id="yr-past"')[0]
    assert all(d < t for d in __import__("re").findall(r'<td>(\d{4}-\d{2}-\d{2})</td>', html.split('id="yr-past"')[1])) if 'id="yr-past"' in html else True
    assert not any(d < t for d in __import__("re").findall(r'<td>(\d{4}-\d{2}-\d{2})</td>', upcoming))
