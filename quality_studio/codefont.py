"""One code font for every place the app shows code.

Streamlit ships "Source Code Pro" and uses it for st.code and inline `code`. The main page
names it directly (assets/style.css, --code-font). The code viewer and the side-by-side diff
are drawn inside their own iframes, which do not see the page's fonts, so they get an
@font-face rule that points at the same font file Streamlit already serves.

The fallbacks are monospace fonts found on Ubuntu, Windows and macOS. The generic name
`monospace` comes last: on some browser setups it resolves to a serif font, which is how code
ended up in a Times-like face on Ubuntu.
"""
from __future__ import annotations

import functools
import importlib.util
from pathlib import Path

FAMILY = "Source Code Pro"
STACK = f'"{FAMILY}", "DejaVu Sans Mono", "Liberation Mono", "Ubuntu Mono", Menlo, Consolas, monospace'


def _weight(name: str) -> str:
    if "VF" in name:  # variable font: one file covers every weight
        return "100 900"
    if "SemiBold" in name:
        return "600"
    if "Bold" in name:
        return "700"
    return "400"


@functools.lru_cache(maxsize=1)
def font_face() -> str:
    """@font-face rules for Streamlit's bundled code font, or "" when Streamlit is not installed.

    File names carry a build hash that changes between Streamlit releases, so they are looked
    up in the installed package instead of being written here. The URL is relative: an iframe
    drawn from a string resolves it against the page that holds it, which serves /static/media/.
    """
    spec = importlib.util.find_spec("streamlit")
    if spec is None or not spec.origin:
        return ""
    media = Path(spec.origin).parent / "static" / "static" / "media"
    files = sorted(f for f in media.glob("SourceCode*.woff2") if "Italic" not in f.name)
    return "".join(f'@font-face{{font-family:"{FAMILY}";font-weight:{_weight(f.name)};font-style:normal;'
                   f'src:url("static/media/{f.name}") format("woff2")}}' for f in files)
