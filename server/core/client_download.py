"""Serve the client to developer machines, built from client/agov at request time.

Two forms of the same code:

* A Python package index holding one wheel, so engineers install it as a tool
  and get updates through the same channel:

      uv tool install agov --default-index https://<server>/simple/

* `agov.pyz`, a single-file zip application for machines without uv:

      python3 agov.pyz setup ...

The wheel is written by hand (it is a zip with three small metadata files), so
the server needs no build tools.
"""
import base64
import hashlib
import io
import re
import zipfile

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseNotFound

PACKAGE = "agov"
REQUIRES_PYTHON = ">=3.9"
_MAIN = "import sys\n\nfrom agov.cli import main\n\nsys.exit(main())\n"
_cache = {}


def _source_files():
    source = settings.BASE_DIR.parent / "client" / PACKAGE
    return sorted(source.glob("*.py")) if source.is_dir() else []


def _stamp(files):
    return tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files)


def client_version():
    """The version in client/agov/__init__.py, or None when the client is not deployed here."""
    for path in _source_files():
        if path.name == "__init__.py":
            match = re.search(r'__version__\s*=\s*"([^"]+)"', path.read_text(encoding="utf-8"))
            return match.group(1) if match else None
    return None


def _cached(kind, build):
    files = _source_files()
    if not files:
        return None
    key = (kind, _stamp(files))
    if _cache.get(kind, (None, None))[0] != key:
        _cache[kind] = (key, build(files))
    return _cache[kind][1]


def client_archive():
    """`agov.pyz` as bytes, or None when the client source is not deployed here."""

    def build(files):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                if path.name == "__main__.py":
                    continue  # The package's own entry point is for running from a folder.
                archive.write(path, f"{PACKAGE}/{path.name}")
            archive.writestr("__main__.py", _MAIN)
        return buffer.getvalue()

    return _cached("pyz", build)


def wheel_name():
    version = client_version()
    return f"{PACKAGE}-{version}-py3-none-any.whl" if version else None


def client_wheel():
    """The wheel as bytes, or None."""

    def build(files):
        version = client_version()
        info = f"{PACKAGE}-{version}.dist-info"
        members = {f"{PACKAGE}/{path.name}": path.read_bytes() for path in files}
        members[f"{info}/METADATA"] = (
            f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: {version}\n"
            "Summary: Governance client for AI coding agents: local rule checks and activity reporting.\n"
            f"Requires-Python: {REQUIRES_PYTHON}\n"
        ).encode()
        members[f"{info}/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: agov-server\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        members[f"{info}/entry_points.txt"] = f"[console_scripts]\n{PACKAGE} = {PACKAGE}.cli:main\n".encode()

        record = []
        for name, data in members.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            record.append(f"{name},sha256={digest},{len(data)}")
        record.append(f"{info}/RECORD,,")
        members[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode()

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                # A fixed timestamp keeps the file, and so its hash, identical between builds.
                archive.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
        return buffer.getvalue()

    return _cached("wheel", build)


def download_client(request):
    data = client_archive()
    if data is None:
        return HttpResponseNotFound("The client is not available from this server.")
    response = HttpResponse(data, content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="agov.pyz"'
    return response


def download_wheel(request, filename):
    data = client_wheel()
    if data is None or filename != wheel_name():
        raise Http404("No such file.")
    response = HttpResponse(data, content_type="application/octet-stream")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _page(title, links):
    body = "".join(f"    {link}<br>\n" for link in links)
    return HttpResponse(
        f'<!DOCTYPE html>\n<html>\n  <head><meta name="pypi:repository-version" content="1.0"><title>{title}</title></head>\n'
        f"  <body>\n{body}  </body>\n</html>\n"
    )


def index_root(request):
    """PEP 503 index: the list of projects (one)."""
    if client_wheel() is None:
        raise Http404("The client is not available from this server.")
    return _page("Simple index", [f'<a href="{PACKAGE}/">{PACKAGE}</a>'])


def index_project(request, project):
    """PEP 503 index: the files of one project."""
    data = client_wheel()
    if data is None or re.sub(r"[-_.]+", "-", project).lower() != PACKAGE:
        raise Http404("No such project.")
    digest = hashlib.sha256(data).hexdigest()
    name = wheel_name()
    return _page(
        f"Links for {PACKAGE}",
        [f'<a href="/download/{name}#sha256={digest}" data-requires-python="&gt;=3.9">{name}</a>'],
    )
