"""Add ?v=<content hash> to every local asset referenced from site/index.html.

Assets are then served with a one-year cache (nginx/default.conf), and a changed file gets a
new URL, so visitors never see a stale stylesheet or screenshot.
"""

import hashlib
import pathlib
import re

HERE = pathlib.Path(__file__).parent
HTML = HERE / "site" / "index.html"
DIRS = [HERE / "site", HERE / "img"]


def stamp(match: re.Match[str]) -> str:
    name = match.group(1)
    for folder in DIRS:
        path = folder / name
        if path.is_file():
            return f"/{name}?v={hashlib.sha256(path.read_bytes()).hexdigest()[:10]}"
    raise SystemExit(f"missing asset referenced from index.html: {name}")


text = re.sub(r"/([\w.-]+)\?v=[0-9a-f]*", stamp, HTML.read_text(encoding="utf-8"))

# "Download CV" is visible only when the (git-ignored) cv.pdf is there to be deployed.
has_cv = (HERE / "cv.pdf").is_file()
cv_attr = "" if has_cv else " hidden"
text = re.sub(r"(<(?:a|li)\b[^>]*data-cv)( hidden)?>", lambda m: f"{m.group(1)}{cv_attr}>", text)

HTML.write_text(text, encoding="utf-8", newline="\n")
print(f"index.html: assets stamped, CV button {'shown' if has_cv else 'hidden'}")
