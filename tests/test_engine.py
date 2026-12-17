import io
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import quote, unquote

import openpyxl

sys.path.insert(0, str(Path(__file__).parents[1] / "source"))
import engine

PDF = b"%PDF-1.4\n" + b"x" * 5000


class Website(BaseHTTPRequestHandler):
    visits = {}

    def log_message(self, *args):
        pass

    def answer(self, code, body, kind="application/pdf", length=None, **headers):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length or len(body)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(self.path)
        visit = self.visits[path] = self.visits.get(path, 0) + 1
        if "missing" in path:
            self.answer(404, b"no", "text/html")
        elif "webpage" in path:
            self.answer(200, b"<html>home</html>" * 200, "text/html")
        elif "busy" in path and visit < 3:
            self.answer(503, b"busy", "text/plain")
        elif "cut" in path:
            self.answer(200, PDF, length=len(PDF) + 999)
            self.close_connection = True
        elif "download?id=7" in path:
            self.answer(200, PDF, Content_Disposition="attachment; filename*=UTF-8''" + quote("Όροι χρήσης.pdf"))
        else:
            self.answer(200, PDF)


class ReadingLists(unittest.TestCase):
    def links(self, items):
        return [i["url"] for i in items if i["usable"]]

    def test_excel(self):
        book = openpyxl.Workbook()
        sheet = book.active
        for value in ("Title", "https://h/a.pdf", "https://h/a.pdf", "https://h/My File.pdf",
                      "https://h/b.pdf\nhttps://h/c.pdf", '=HYPERLINK("https://h/d.pdf","Open")', "/no/site.pdf"):
            sheet.append([value])
        other = book.create_sheet("Other")
        other["C5"] = "Click here"
        other["C5"].hyperlink = "https://h/e.pdf"
        data = io.BytesIO()
        book.save(data)
        items = engine.read_file("list.xlsx", data.getvalue())
        self.assertEqual(self.links(items), ["https://h/a.pdf", "https://h/My File.pdf", "https://h/b.pdf",
                                             "https://h/c.pdf", "https://h/d.pdf", "https://h/e.pdf"])
        self.assertEqual(items[0]["where"], ["Sheet!A2", "Sheet!A3"])
        self.assertEqual([i["url"] for i in items if not i["usable"]], ["/no/site.pdf"])

    def test_csv_with_either_separator(self):
        for text in ('Name,Link\nA,"https://h/y,z.pdf"\n', "Name;Link\nA;https://h/y,z.pdf\n"):
            self.assertEqual(self.links(engine.read_file("list.csv", text.encode())), ["https://h/y,z.pdf"])

    def test_pasted_text(self):
        items = engine.read_text("See https://h/a.pdf, (https://h/b.pdf).\nwww.h.com/c.pdf\nh.com/d.pdf\nhello")
        self.assertEqual(self.links(items), ["https://h/a.pdf", "https://h/b.pdf",
                                             "https://www.h.com/c.pdf", "https://h.com/d.pdf"])

    def test_unreadable_files(self):
        for name in ("broken.xlsx", "old.xls", "notes.docx"):
            with self.assertRaises(engine.ListError):
                engine.read_file(name, b"nope")


class Downloading(unittest.TestCase):
    def setUp(self):
        Website.visits = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Website)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.site = f"http://127.0.0.1:{self.server.server_port}"
        folder = tempfile.TemporaryDirectory()
        self.out = Path(folder.name)
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def download(self, *paths, keep_folders=False):
        items = [{"url": self.site + p, "where": ["A1"], "usable": True, "status": "waiting",
                  "file": "", "size": 0, "problem": "", "detail": ""} for p in paths]
        run = engine.Run(items, self.out, keep_folders, 4)
        with mock.patch.object(run.stop, "wait", return_value=False):  # don't sit through retry pauses
            report = run.run()
        self.assertEqual(list(self.out.glob("*.part")), [])
        self.assertEqual(openpyxl.load_workbook(report).active.max_row, len(paths) + 1)
        return items

    def test_names(self):
        items = self.download("/a/terms.pdf", "/b/terms.pdf", "/CON.pdf", "/download?id=7")
        self.assertEqual({i["file"] for i in items}, {"terms.pdf", "terms-2.pdf", "_CON.pdf", "Όροι χρήσης.pdf"})

    def test_website_folders(self):
        items = self.download("/a/terms.pdf", "/b/terms.pdf", keep_folders=True)
        self.assertEqual([i["file"] for i in items], ["a/terms.pdf", "b/terms.pdf"])

    def test_problems_are_reported_and_not_saved(self):
        items = self.download("/missing.pdf", "/webpage.pdf", "/cut.pdf", "/busy.pdf")
        self.assertEqual([i["status"] for i in items], ["failed", "failed", "failed", "saved"])
        self.assertEqual([p.name for p in self.out.glob("*.pdf")], ["busy.pdf"])

    def test_second_run_skips_what_is_there(self):
        self.download("/a.pdf", "/b.pdf")
        (self.out / "b.pdf").unlink()
        items = self.download("/a.pdf", "/b.pdf")
        self.assertEqual([i["status"] for i in items], ["existing", "saved"])
        self.assertEqual(Website.visits, {"/a.pdf": 1, "/b.pdf": 2})


    def test_each_set_of_links_has_its_own_folder(self):
        home, first, second = self.out, ["https://h/a.pdf", "https://h/b.pdf"], ["https://h/c.pdf"]

        def start(name, links):
            folder = engine.project_folder(home, name, links)
            engine.Run([{"url": link} for link in links], folder, False, 1)
            return folder.name
        (home / "somebody's folder").mkdir()
        self.assertEqual(start("list", first), "list")
        self.assertEqual(start("list", second), "list (2)")
        self.assertEqual(start("renamed", first[::-1]), "list")
        self.assertEqual(start("somebody's folder", ["https://h/d.pdf"]), "somebody's folder (2)")
        self.assertEqual(start("a/b: c. ", ["https://h/e.pdf"]), "a_b_ c")

    def test_zip(self):
        out = self.out / "list v1.0 - PDFs"
        for name in ("a/Όροι.pdf", "b.pdf", "_download-report.xlsx"):
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_bytes(PDF + name.encode())
        names, stop = ["a/Όροι.pdf", "b.pdf", "deleted.pdf"], threading.Event()
        path, missing = engine.make_zip(out, names, stop)
        self.assertEqual((path.name, missing), ("list v1.0 - PDFs.zip", 1))
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), names[:2])
            self.assertEqual(archive.read(names[0]), PDF + names[0].encode())
        self.assertEqual(engine.make_zip(out, names, stop)[0].name, "list v1.0 - PDFs-2.zip")
        stop.set()
        self.assertIsNone(engine.make_zip(out, names, stop))
        with self.assertRaises(OSError):
            engine.make_zip(out, ["deleted.pdf"], stop)
        self.assertEqual(len(list(self.out.iterdir())), 3)  # the folder and two zips, nothing half-made


if __name__ == "__main__":
    unittest.main()
