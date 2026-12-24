"""Static checks of the web pages: scripts parse, and every element they use exists."""
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = ["index_rebound.html", "index_v2.html"]
# Created while running, or looked up defensively
DYNAMIC = {"typing", "preset-menu"}


def script(page):
    return "\n".join(re.findall(r"<script>(.*?)</script>", (ROOT / page).read_text(encoding="utf-8"), re.S))


@pytest.mark.parametrize("page", PAGES)
def test_scripts_parse(page, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    file = tmp_path / "page.js"
    file.write_text(script(page), encoding="utf-8")
    result = subprocess.run([node, "--check", str(file)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("page", PAGES)
def test_every_element_the_script_uses_exists(page):
    html = (ROOT / page).read_text(encoding="utf-8")
    used = set(re.findall(r"getElementById\('([^']+)'\)", script(page)))
    present = set(re.findall(r'\bid="([^"]+)"', html))
    assert used - present - DYNAMIC == set()


def test_page_handles_every_message_the_server_sends():
    server = (ROOT / "websocket_server.py").read_text(encoding="utf-8")
    sent = set(re.findall(r'\.send\("(\w+)"', server))
    handled = set(re.findall(r"msg\.type === '(\w+)'", script("index_rebound.html")))
    assert sent and sent <= handled


def test_server_and_model_text_is_never_inserted_as_html():
    values = re.findall(r"innerHTML\s*\+?=\s*(.*)", script("index_rebound.html"))
    assert values and all(re.fullmatch(r"'[^']*';", v.strip()) for v in values)
