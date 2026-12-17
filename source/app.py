"""PDF Downloader: the window, and the functions its page (ui.html) can call."""
import base64
import ctypes
import os
import sys
import threading
import time
import webbrowser
import winreg
from pathlib import Path

import truststore
truststore.inject_into_ssl()  # trust what Windows trusts, including company proxies

import webview

import engine

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))


def downloads_folder():
    try:
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            value = winreg.QueryValueEx(handle, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
        return Path(os.path.expandvars(value))
    except OSError:
        return Path.home() / "Downloads"


def default_out(name):
    return str(downloads_folder() / f"{engine.clean(name)[:80].strip(' .')} - PDFs")


class Api:
    def __init__(self):
        self._window = self._run = self._thread = None
        self._events, self._result = [], None

    # ----- the list -----

    def choose_file(self):
        picked = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Lists of links (*.xlsx;*.xlsm;*.csv;*.txt)",))
        if not picked:
            return None
        path = Path(picked[0])
        try:
            data = path.read_bytes()
        except PermissionError:
            return {"error": "Windows won't let this file be read. If it's open in Excel, close it and try again."}
        except OSError as error:
            return {"error": f"This file can't be opened: {error.strerror}."}
        return self._read(path.name, data)

    def drop_file(self, name, content):
        return self._read(name, base64.b64decode(content))

    def _read(self, name, data):
        try:
            return {"name": name, "items": engine.read_file(name, data), "out": default_out(Path(name).stem)}
        except engine.ListError as error:
            return {"error": str(error)}

    def read_text(self, text):
        return {"items": engine.read_text(text),
                "out": default_out("Pasted links " + time.strftime("%Y-%m-%d %H.%M"))}

    # ----- downloading -----

    def choose_folder(self):
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(downloads_folder()))
        return picked[0] if picked else None

    def start(self, items, out, keep_folders, workers):
        if self._busy():
            return {"error": "A download is already running."}
        self._events, self._result = [], None
        try:
            self._run = engine.Run(items, out, bool(keep_folders), int(workers), self._notify)
        except OSError as error:
            return {"error": f"Can't save to that folder: {error.strerror}. Choose another one."}
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()
        return {}

    def _notify(self, index, item):
        self._events.append([index, item["status"], item["file"], item["size"], item["problem"], item["detail"]])

    def _work(self):
        try:
            self._result = {"report": str(self._run.run())}
        except Exception as error:
            self._result = {"report": "", "error": f"The report couldn't be saved: {error}"}

    def _busy(self):
        return bool(self._thread and self._thread.is_alive())

    def poll(self, cursor):
        result = self._result  # read before the events, so none is missed
        return {"events": self._events[cursor:], "result": result}

    def stop(self):
        if self._run:
            self._run.stop.set()

    # ----- opening things -----

    def open_path(self, *parts):
        path = Path(*parts)
        if not path.exists():
            return {"error": f"{path.name} isn't there any more. It may have been moved or deleted."}
        os.startfile(path)
        return {}

    def open_link(self, url):
        if url.lower().startswith(("http://", "https://")):
            webbrowser.open(url)

    # ----- closing -----

    def _closing(self):
        if not self._busy():
            return True
        yes_no, warning, topmost, yes = 0x4, 0x30, 0x40000, 6
        answer = ctypes.windll.user32.MessageBoxW(
            None, "PDFs are still downloading. Stop and close?\n\nThe ones already saved will stay in the folder.",
            "PDF Downloader", yes_no | warning | topmost)
        return answer == yes

    def _shut_down(self):
        self.stop()
        if self._thread:
            self._thread.join(3)
            self._run.remove_partial_files()


def create(api):
    dark = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as handle:
            dark = winreg.QueryValueEx(handle, "AppsUseLightTheme")[0] == 0
    except OSError:
        pass
    api._window = webview.create_window(
        "PDF Downloader", str(HERE / "ui.html"), js_api=api, width=1120, height=740,
        min_size=(880, 620), background_color="#161C19" if dark else "#FFFFFF", text_select=True)
    api._window.events.closing += api._closing
    return api._window


if __name__ == "__main__":
    api = Api()
    create(api)
    webview.start()
    api._shut_down()
    os._exit(0)  # don't wait for a website that is slow to answer
