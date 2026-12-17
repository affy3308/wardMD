import re
import sys
import urllib.request
from pathlib import Path

FONT_CSS_URL = "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=40) as response:
        return response.read()


def install_fonts(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    css = download(FONT_CSS_URL).decode("utf-8")
    blocks = re.findall(r"/\* (cyrillic|latin) \*/\s*(@font-face\s*\{[^}]+\})", css)
    output = []
    for subset, block in blocks:
        family = re.search(r"font-family:\s*'([^']+)'", block).group(1)
        weight = re.search(r"font-weight:\s*(\d+)", block).group(1)
        remote = re.search(r"url\((https://[^)]+\.woff2)\)", block).group(1)
        name = f"{family.lower().replace(' ', '-')}-{weight}-{subset}.woff2"
        target = directory / name
        if not target.exists():
            target.write_bytes(download(remote))
        output.append(block.replace(remote, f"/static/fonts/{name}"))
    if not output:
        raise RuntimeError("Google Fonts did not return Cyrillic/Latin woff2 files")
    (directory / "fonts.css").write_text("\n".join(output), encoding="utf-8")
    license_path = directory / "OFL.txt"
    if not license_path.exists():
        license_path.write_bytes(download("https://raw.githubusercontent.com/IBM/plex/master/LICENSE.txt"))


if __name__ == "__main__":
    install_fonts(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "static" / "fonts")
