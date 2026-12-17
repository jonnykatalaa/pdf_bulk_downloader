"""PDF Downloader: the window, and the functions its page (ui.html) can call."""
import base64
import ctypes
import os
import subprocess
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


# In the user's own folder, because Documents is often copied to OneDrive
HOME = Path.home() / "PDF Downloader"


class Api:
    def __init__(self):
        self._window = self._run = self._thread = None
        self._events, self._result = [], None
        self._zipping, self._zip_stop, self._zip_share = threading.Lock(), threading.Event(), 0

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
            return {"name": name, "items": engine.read_file(name, data), "project": Path(name).stem}
        except engine.ListError as error:
            return {"error": str(error)}

    def read_text(self, text):
        return {"items": engine.read_text(text), "project": "Pasted links " + time.strftime("%Y-%m-%d %H.%M")}

    # ----- downloading -----

    # home is the folder that holds all projects; empty means the usual one

    def project_folder(self, home, project, links):
        return {"out": str(engine.project_folder(home or HOME, project, links))}

    def open_home(self, home):
        try:
            Path(home or HOME).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return {"error": f"That folder can't be opened: {error.strerror}."}
        return self.open_path(home or HOME)

    def choose_home(self, home):
        folder = Path(home or HOME)
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(folder if folder.exists() else folder.parent))
        return picked[0] if picked else None

    def start(self, items, home, project, keep_folders, workers):
        if self._busy():
            return {"error": "A download is already running."}
        self._events, self._result = [], None
        try:
            out = engine.project_folder(home or HOME, project, [i["url"] for i in items])
            self._run = engine.Run(items, out, bool(keep_folders), int(workers), self._notify)
        except OSError as error:
            return {"error": f"Can't save to that folder: {error.strerror}. Choose another one."}
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()
        return {"out": str(out)}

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

    # ----- zip -----

    def make_zip(self, out, files):
        if not self._zipping.acquire(blocking=False):
            return {"error": "A ZIP is already being made."}
        try:
            self._zip_share = 0
            made = engine.make_zip(out, files, self._zip_stop, self._zip_progress)
            if not made:
                return None
            return {"path": str(made[0]), "size": made[0].stat().st_size, "missing": made[1]}
        except OSError as error:
            return {"error": f"The ZIP couldn't be made: {error.strerror or error}"}
        finally:
            self._zipping.release()

    def _zip_progress(self, share):
        self._zip_share = share

    def zip_progress(self):
        return self._zip_share

    # ----- opening things -----

    def show_file(self, name):
        path = Path(name)
        if not path.exists():
            return {"error": f"{path.name} isn't there any more. It may have been moved or deleted."}
        subprocess.Popen(f'explorer /select,"{path}"')
        return {}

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
        if self._busy():
            question = "PDFs are still downloading. Stop and close?\n\nThe ones already saved will stay in the folder."
        elif self._zipping.locked():
            question = "The ZIP isn't finished. Stop and close?\n\nThe PDFs will stay in the folder."
        else:
            return True
        yes_no, warning, topmost, yes = 0x4, 0x30, 0x40000, 6
        answer = ctypes.windll.user32.MessageBoxW(
            None, question, "PDF Downloader", yes_no | warning | topmost)
        return answer == yes

    def _shut_down(self):
        self.stop()
        self._zip_stop.set()
        self._zipping.acquire(timeout=3)  # lets a half-made ZIP be removed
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
        min_size=(880, 620), background_color="#121826" if dark else "#F5F7FB", text_select=True)
    api._window.events.closing += api._closing
    return api._window


if __name__ == "__main__":
    api = Api()
    create(api)
    webview.start()
    api._shut_down()
    os._exit(0)  # don't wait for a website that is slow to answer
