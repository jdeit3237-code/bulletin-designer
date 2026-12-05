"""Rebuild page ranges for every PDF already registered in the choir library."""
import argparse
import os
import shutil
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bulletin_designer import choir  # noqa: E402


def default_library_dir():
    configured = os.environ.get("CHOIR_LIBRARY_DIR")
    if configured:
        return configured
    uploads = os.environ.get("BULLETIN_UPLOADS")
    if uploads:
        return os.path.join(os.path.dirname(os.path.abspath(uploads)), "private_music")
    return os.path.join(ROOT, "private_music")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library-dir", default=default_library_dir())
    args = parser.parse_args()
    app = SimpleNamespace(config={
        "CHOIR_LIBRARY_DIR": os.path.abspath(args.library_dir),
        "UPLOAD_DIR": os.path.join(ROOT, "uploads"),
    })
    index_path = os.path.join(choir.library_dir(app), "library.json")
    if not os.path.exists(index_path):
        raise SystemExit(f"Choir library index not found: {index_path}")

    shutil.copy2(index_path, index_path + ".bak")
    library = choir.load_library(app)
    rebuilt = 0
    for book in library.get("books", []):
        path = choir.book_path(app, book)
        if not os.path.exists(path):
            print(f"SKIP missing PDF: {book.get('name', book.get('file', 'unknown'))}")
            continue
        entries = choir.generate_book_entries(path, book.get("code", ""), book.get("name", ""))
        if not entries:
            print(f"SKIP no entries found: {book.get('name', book.get('file', 'unknown'))}")
            continue
        book["entries"] = entries
        rebuilt += 1
        print(f"REBUILT {book.get('code', '')} {book.get('edition', '')}: {len(entries)} entries")
    choir.save_library(app, library)
    print(f"Updated {rebuilt} book(s); backup: {index_path}.bak")


if __name__ == "__main__":
    main()
