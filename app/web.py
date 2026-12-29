"""Serves the Next.js interface, and gives it the data of every page.

The interface lives in `web/`. `npm run build` writes it to `web/out`, and `python -m app.web` packs
that folder into `app/ui.zip`, so the app starts without Node.js. The browser gets a page from here
and then asks for its data under /api/app, where the same routes, roles and phases apply.
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote

from starlette.responses import PlainTextResponse, RedirectResponse, Response

HERE = Path(__file__).parent
OUT, PACK = HERE.parent / "web" / "out", HERE / "ui.zip"
PREFIX = "/api/app"
SAFE = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN", "Referrer-Policy": "same-origin"}
# addresses in emails and older bookmarks
OLD = [(r"/(alarm|machine|ticket)/(\d+)", r"/\1?id=\2"), (r"/machine/(\d+)/(setup|connect)", r"/machine/\2?id=\1"),
       (r"/run/([a-f0-9]{12})", r"/report?id=\1"), (r"/run/([a-f0-9]{12})/setup", r"/report/setup?id=\1")]


def read_files():
    if OUT.is_dir():
        return {p.relative_to(OUT).as_posix(): p.read_bytes() for p in OUT.rglob("*") if p.is_file()}
    if PACK.exists():
        with zipfile.ZipFile(PACK) as z:
            return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    return {}


def pack():
    if not (OUT / "index.html").exists():
        sys.exit("Build the interface first: cd web && npm install && npm run build")
    files = read_files()
    with zipfile.ZipFile(PACK, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), files[name], zipfile.ZIP_DEFLATED)
    print(f"{PACK}: {len(files)} files, {PACK.stat().st_size / 1e6:.1f} MB")


class Web:
    """Sends /api/app/... to the pages of the app, other /api/ paths straight on, and the rest to the interface."""

    def __init__(self, app):
        self.app, self.files = app, read_files()

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and (path == PREFIX or path.startswith(PREFIX + "/")):
            inner = path[len(PREFIX):] or "/"
            scope = dict(scope, path=inner, raw_path=quote(inner).encode(), pages=True)
        elif scope["type"] == "http" and not path.startswith("/api/") and path != "/health":
            return await self.page(scope["method"], path)(scope, receive, send)
        await self.app(scope, receive, send)

    def page(self, method, path):
        if method not in ("GET", "HEAD"):
            return PlainTextResponse("Not found", 404, headers=SAFE)
        if not self.files:
            return PlainTextResponse("The interface is not built yet. Run: cd web && npm install && npm run build", 503, headers=SAFE)
        for old, new in OLD:
            if m := re.fullmatch(old, path):
                return RedirectResponse(m.expand(new), 302)
        name = path.strip("/") or "index"
        found = next((n for n in (name, f"{name}.html", f"{name}/index.html") if n in self.files), None)
        body = self.files[found or "404.html"] if found or "404.html" in self.files else b"Not found"
        kind = mimetypes.guess_type(found or "404.html")[0] or "application/octet-stream"
        fixed = path.startswith("/_next/static/")
        return Response(body, 200 if found else 404, media_type=kind, headers={
            **SAFE, "Cache-Control": "public, max-age=31536000, immutable" if fixed and found else "no-cache",
            "ETag": f'"{hashlib.md5(body, usedforsecurity=False).hexdigest()}"'})


if __name__ == "__main__":
    pack()
