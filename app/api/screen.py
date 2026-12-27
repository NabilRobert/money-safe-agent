"""Serving the approval screen (`web/`, built by Vite) from the API's own origin.

Same origin means no CORS to configure. The bearer token lives in the page's session
storage (D28, D30), so the one thing that could steal it is a script injected into the
page. The Content-Security-Policy allows scripts and styles from this origin only, and
images from here or from `blob:` (the page images, fetched with the token, are shown as
blob URLs). Vue escapes what it renders, so supplier text shows as text.
"""

from pathlib import Path
from typing import Final

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Where `npm run build` in web/ writes the screen: the same place in a checkout and in the
# image (the Dockerfile copies it there), so it needs no setting.
BUILT_SCREEN_DIR: Final = Path(__file__).resolve().parents[2] / "web" / "dist"

SCREEN_HEADERS: Final = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class ScreenFiles(StaticFiles):
    """The built screen's files, each with SCREEN_HEADERS."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(SCREEN_HEADERS)
        return response


def screen_files(built_dir: Path) -> ScreenFiles | None:
    """The screen to mount at `/`; None when it hasn't been built (`npm run build` in web/),
    as in the tests and a checkout without Node."""
    if not (built_dir / "index.html").is_file():
        return None
    return ScreenFiles(directory=built_dir, html=True)
