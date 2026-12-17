"""Reads lists of links and downloads the PDFs behind them. No interface code here."""
import csv
import hashlib
import io
import json
import re
import threading
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor, wait
from email.message import Message
from pathlib import Path
from urllib.parse import unquote, urlsplit

import openpyxl
import requests
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill

ATTEMPTS = 4
TIMEOUT = (15, 30)  # seconds to connect, seconds without receiving any data
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; pdf-downloader/1.0)",
    "Accept": "application/pdf,*/*;q=0.8",
}
MANIFEST = "_downloaded.jsonl"
PROJECT = "_project.json"
REPORT = "_download-report.xlsx"
HTTP_PROBLEMS = {
    401: "Needs a sign-in (401)",
    403: "The website refused access (403)",
    404: "File not found on the website (404)",
    410: "File was removed from the website (410)",
    429: "The website asked us to slow down (429)",
}

URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"]+", re.I)
BARE_RE = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}/\S+", re.I)  # site.com/file.pdf
RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{i}" for p in ("com", "lpt") for i in range(1, 10))}


class ListError(Exception):
    """A problem with the list that the person can fix; the message is shown as is."""


# ---------- reading the list ----------

def trim(url):
    """Drop punctuation that belongs to the sentence around a link."""
    while url and (url[-1] in ".,;'" or any(url[-1] == c and url.count(c) > url.count(o)
                                            for o, c in ("()", "[]", "{}"))):
        url = url[:-1]
    return url


def urls_in_text(text):
    text = str(text).strip()
    # One link with unescaped spaces: "https://site/My File.pdf"
    if (re.match(r"(https?://|www\.)\S", text, re.I) and not re.search(r"[\n\t]", text)
            and text.lower().endswith(".pdf") and text.lower().count(".pdf") == 1
            and len(URL_RE.findall(text)) == 1):
        found = [text]
    else:
        found = [trim(u) for u in URL_RE.findall(text)]
        if not found and BARE_RE.fullmatch(text):
            found = [text]
    return [u if u.lower().startswith("http") else "https://" + u for u in found]


def excel_cells(data):
    """Yield (location, visible text, formula or None, hyperlink target or None)."""
    values = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    formulas = openpyxl.load_workbook(io.BytesIO(data))
    for sheet in formulas.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                link = getattr(cell, "hyperlink", None)
                if cell.value is None and not link:
                    continue
                shown = values[sheet.title][cell.coordinate].value
                formula = cell.value if cell.data_type == "f" else None
                yield f"{sheet.title}!{cell.coordinate}", shown, formula, link.target if link else None


def text_cells(text, is_csv=False):
    lines = text.splitlines()
    if is_csv:  # Greek Excel separates CSV columns with ; instead of ,
        first = lines[0] if lines else ""
        rows = csv.reader(lines, delimiter=max(",;\t", key=first.count))
    else:
        rows = (line.split("\t") for line in lines)
    for number, row in enumerate(rows, 1):
        for value in row:
            yield f"line {number}", value, None, None


def collect(cells):
    """Return [{"url", "where", "usable"}], each link once, in the order of the list."""
    items = {}
    for where, shown, formula, target in cells:
        shown = "" if shown is None else str(shown).strip()
        found = urls_in_text(shown) or urls_in_text(target or "") or urls_in_text(formula or "")
        usable = bool(found)
        if not found and shown.lower().endswith(".pdf"):
            found = [shown]  # mentions a PDF but has no web address: report it, don't hide it
        for url in found:
            item = items.setdefault(url, {"url": url, "where": [], "usable": usable})
            if where not in item["where"]:
                item["where"].append(where)
    return list(items.values())


def read_file(name, data):
    kind = Path(name).suffix.lower()
    if kind in (".xlsx", ".xlsm"):
        try:
            return collect(excel_cells(data))
        except Exception as error:
            raise ListError("This Excel file can't be read. It may be damaged or password-protected. "
                            "Open it in Excel, save a copy, and try the copy.") from error
    if kind in (".csv", ".txt"):
        try:
            text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1253", errors="replace")  # Greek Windows exports
        return collect(text_cells(text, kind == ".csv"))
    if kind == ".xls":
        raise ListError("This is an old .xls file. Open it in Excel, save it as .xlsx, and add that one.")
    raise ListError("Only Excel (.xlsx), CSV and text files work here.")


def read_text(text):
    return collect(text_cells(text))


# ---------- file names ----------

def clean(name):
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if name.split(".")[0].lower() in RESERVED:
        name = "_" + name
    return name


def relative_name(url, response, keep_folders):
    parts = [p for p in urlsplit(url).path.split("/") if p]
    name = unquote(parts[-1]) if parts else ""
    if not name.lower().endswith(".pdf"):
        # e.g. /download?id=12 - the server usually supplies the real name
        header = response.headers.get("Content-Disposition", "")
        try:
            header = header.encode("latin-1").decode("utf-8")
        except UnicodeError:
            pass
        message = Message()
        message["Content-Disposition"] = header
        try:
            name = message.get_filename() or name
        except (LookupError, ValueError):
            pass
    stem = clean(re.sub(r"\.pdf$", "", name, flags=re.I)) or "document"
    folders = [clean(unquote(p))[:60].strip(" .") or "_" for p in parts[:-1]] if keep_folders else []
    return folders, stem


# ---------- project folders ----------

def fingerprint(links):
    return hashlib.sha256("\n".join(sorted(set(links))).encode()).hexdigest()


def project_folder(home, name, links):
    """Each set of links has its own folder in home: the one it had before, or a new one."""
    home, mark = Path(home), fingerprint(links)
    for marker in home.glob(f"*/{PROJECT}"):
        try:
            if json.loads(marker.read_text("utf-8"))["links"] == mark:
                return marker.parent
        except (OSError, ValueError, KeyError, TypeError):
            pass  # not a marker this app can read, so not this project
    name = clean(clean(name)[:80]) or "Links"
    folder, number = home / name, 2
    while folder.exists():
        folder = home / f"{name} ({number})"
        number += 1
    return folder


# ---------- downloading ----------

class Run:
    """Downloads the waiting items of a list. Each item is a dict that is updated in place."""

    def __init__(self, items, out, keep_folders, workers, notify=lambda index, item: None):
        self.items, self.out, self.keep_folders = items, Path(out), keep_folders
        self.workers, self.notify = workers, notify
        self.lock, self.local, self.stop = threading.Lock(), threading.local(), threading.Event()
        self.done = {}
        self.out.mkdir(parents=True, exist_ok=True)
        self.remove_partial_files()
        (self.out / PROJECT).write_text(json.dumps({"links": fingerprint(i["url"] for i in items)}), "utf-8")
        manifest = self.out / MANIFEST
        if manifest.exists():
            for line in manifest.read_text("utf-8").splitlines():
                try:
                    entry = json.loads(line)
                    self.done[entry["url"], entry["folders"]] = entry
                except (ValueError, KeyError):
                    pass  # line cut short by an interrupted run

    def run(self):
        with ThreadPoolExecutor(self.workers) as pool:
            wait([pool.submit(self.work, i, item) for i, item in enumerate(self.items)
                  if item["status"] == "waiting"])
        return write_report(self.out, self.items)

    def work(self, index, item):
        if self.stop.is_set():
            return
        item.update(status="downloading", problem="", detail="")
        self.notify(index, item)
        try:
            self.fetch(item)
        except Exception as error:  # one bad link must never end the whole run
            self.fail(item, "Unexpected problem", f"{type(error).__name__}: {error}")
        if item["status"] == "downloading":
            item["status"] = "waiting"  # stopped partway
        self.notify(index, item)

    def fetch(self, item):
        before = self.done.get((item["url"], self.keep_folders))
        if before:
            file = self.out / before["file"]
            if file.is_file() and file.stat().st_size == before["size"]:
                item.update(status="existing", file=before["file"], size=before["size"])
                return
        for attempt in range(1, ATTEMPTS + 1):
            retry, pause = False, 2 ** attempt
            try:
                retry, after = self.attempt(item)
                pause = min(after or pause, 120)
            except requests.exceptions.SSLError as error:
                self.fail(item, "The website's security certificate isn't trusted", error)
            except (requests.exceptions.InvalidURL, requests.exceptions.InvalidSchema, UnicodeError) as error:
                self.fail(item, "Not a valid web address", error)
            except requests.Timeout as error:
                self.fail(item, "The website took too long to answer", error)
                retry = True
            except requests.exceptions.ChunkedEncodingError as error:
                self.fail(item, "The connection dropped partway through", error)
                retry = True
            except requests.ConnectionError as error:
                self.fail(item, "Couldn't reach the website", error)
                retry = True
            except OSError as error:
                self.fail(item, "Couldn't save the file to the folder", error)
            if not retry or attempt == ATTEMPTS:
                return
            item["status"] = "downloading"
            if self.stop.wait(pause):
                return

    @staticmethod
    def fail(item, problem, detail=""):
        item.update(status="failed", problem=problem, detail=str(detail))

    def attempt(self, item):
        """Try once. Returns (worth retrying, seconds the server asked us to wait)."""
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
            self.local.session.headers.update(HEADERS)
        with self.local.session.get(item["url"], stream=True, timeout=TIMEOUT) as response:
            code = response.status_code
            if code != 200:
                other = f"The website had an error ({code})" if code >= 500 else f"The website answered with code {code}"
                self.fail(item, HTTP_PROBLEMS.get(code, other), f"HTTP {code} {response.reason or ''}".strip())
                after = response.headers.get("Retry-After", "")
                return code in RETRY_STATUS, int(after) if after.isdigit() else None

            temp = self.out / f"_{threading.get_ident()}.part"
            try:
                head, size = b"", 0
                with temp.open("wb") as file:
                    for chunk in response.iter_content(256 * 1024):
                        if self.stop.is_set():
                            return False, None
                        if len(head) < 1024:
                            head += chunk[:1024]
                            if len(head) >= 1024 and b"%PDF-" not in head[:1024]:
                                break
                        file.write(chunk)
                        size += len(chunk)
                if b"%PDF-" not in head[:1024]:
                    kind = response.headers.get("Content-Type", "unknown type").split(";")[0].strip()
                    moved = f", redirected to {response.url}" if response.history else ""
                    self.fail(item, "The link opens a web page, not a PDF" if "html" in kind
                              else "The file isn't a PDF", f"Server sent {kind}{moved}")
                    return False, None
                self.save(item, response, temp, size)
            finally:
                temp.unlink(missing_ok=True)
        return False, None

    def save(self, item, response, temp, size):
        folders, stem = relative_name(item["url"], response, self.keep_folders)
        with self.lock:
            folder = self.out.joinpath(*folders)
            folder.mkdir(parents=True, exist_ok=True)
            # Windows stops at 260 characters for the whole path
            stem = stem[:min(120, max(20, 240 - len(str(folder))))].strip(" .") or "document"
            target, number = folder / f"{stem}.pdf", 2
            while target.exists():  # different link, same file name
                target = folder / f"{stem}-{number}.pdf"
                number += 1
            temp.rename(target)
            file = target.relative_to(self.out).as_posix()
            with (self.out / MANIFEST).open("a", encoding="utf-8") as manifest:
                manifest.write(json.dumps({"url": item["url"], "file": file, "size": size,
                                           "folders": self.keep_folders}, ensure_ascii=False) + "\n")
        item.update(status="saved", file=file, size=size, problem="", detail="")

    def remove_partial_files(self):
        for part in self.out.glob("_*.part"):
            try:
                part.unlink()
            except OSError:
                pass


# ---------- zip ----------

def make_zip(out, files, stop, progress=lambda share: None):
    """Zip the given files of a download folder, next to that folder.

    Returns (path, number of files that were no longer there), or None if stopped.
    """
    out = Path(out)
    there = [(name, out / name) for name in files if (out / name).is_file()]
    if not there:
        raise FileNotFoundError("The PDFs aren't in the folder any more.")
    total, written = sum(path.stat().st_size for _, path in there) or 1, 0
    temp = out.with_name(out.name + ".zip.part")
    try:
        # PDFs are already compressed, so the fastest level loses almost nothing
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for name, path in there:
                info = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
                info.compress_type = zipfile.ZIP_DEFLATED
                with path.open("rb") as source, archive.open(info, "w") as target:
                    while chunk := source.read(1024 * 1024):
                        if stop.is_set():
                            return None
                        target.write(chunk)
                        written += len(chunk)
                        progress(written / total)
        path, number = out.with_name(out.name + ".zip"), 2
        while path.exists():  # never replace an earlier zip
            path = out.with_name(f"{out.name}-{number}.zip")
            number += 1
        temp.rename(path)
        return path, len(files) - len(there)
    finally:
        temp.unlink(missing_ok=True)


# ---------- report ----------

STATUS_NAMES = {"failed": "Failed", "waiting": "Not downloaded yet",
                "saved": "Downloaded", "existing": "Already downloaded"}


def write_report(out, items):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Downloads"
    sheet.append(["Status", "Link", "Saved as", "Size (KB)", "Problem", "Technical detail", "Found in"])
    red = PatternFill("solid", fgColor="F8D7DA")
    order = list(STATUS_NAMES)
    for item in sorted(items, key=lambda i: order.index(i["status"])):  # failures first
        row = [STATUS_NAMES[item["status"]], item["url"], item["file"],
               round(item["size"] / 1024, 1) if item["size"] else None,
               item["problem"], item["detail"], ", ".join(item["where"])]
        sheet.append([ILLEGAL_CHARACTERS_RE.sub("", v)[:32000] if isinstance(v, str) else v for v in row])
        for cell in sheet[sheet.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"
        if item["status"] == "failed":
            sheet.cell(sheet.max_row, 1).fill = red
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEFG", (20, 80, 50, 12, 45, 50, 30)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    path = out / REPORT
    try:
        book.save(path)
    except PermissionError:  # the previous report is open in Excel
        path = out / f"_download-report-{time.strftime('%Y%m%d-%H%M%S')}.xlsx"
        book.save(path)
    return path
