# PDF Downloader

A Windows app that downloads every PDF in a list of links. Give it an Excel file or paste the links.

### [Download PDF-Downloader.exe](https://github.com/jonnykatalaa/pdf_bulk_downloader/releases/latest/download/PDF-Downloader.exe)

There is nothing to install: open the file and it runs. The app isn't code-signed, so Windows may show "Windows protected your PC" the first time. Choose **More info**, then **Run anyway**.

![The app partway through a list of links](docs/screenshot.png)

## Using it

1. Drop an Excel file on the window, or choose **Paste links** and paste them in.
2. Check the list on the right, and where the PDFs will be saved.
3. Press **Download**.

Afterwards, **Open report** shows an Excel file with every link, the name it was saved under, and what went wrong with any that failed.

## Good to know

- **Excel files** need no special layout. Every sheet and column is checked, including "click here" cells. CSV and text files work too. Old `.xls` files must be saved as `.xlsx` first.
- **Repeated links** are downloaded once. Different PDFs with the same name are all kept: `terms.pdf`, `terms-2.pdf`.
- **Every file is checked** to be a real PDF. A dead link that opens a web page is reported as failed.
- **Stopping is safe.** Use the same list and folder again, and PDFs you already have are skipped.
- **Keep website folders** saves `site.com/forms/a.pdf` as `forms/a.pdf`, instead of putting everything in one folder.
- **If a website starts refusing**, set *Downloads at once* to 2 and try the failed ones again.

## Working on the code

Needs Windows and Python 3.13.

```powershell
py -m pip install -r requirements.txt
py source/app.py                        # run it
py -m unittest discover tests           # test it
./build.ps1                             # make "PDF Downloader.exe"
```

| File | What it does |
| --- | --- |
| `source/engine.py` | Reads lists, downloads, writes the report |
| `source/app.py` | The window, and what the page can ask it to do |
| `source/ui.html` | Everything you see |

To publish a new version, push a tag such as `v1.1.0`. GitHub tests the code, builds the app and adds it to the [releases](https://github.com/jonnykatalaa/pdf_bulk_downloader/releases).
