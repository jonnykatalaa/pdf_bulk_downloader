# Makes "PDF Downloader.exe" in this folder.
$root = $PSScriptRoot
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "PDF Downloader" `
    --icon "$root\source\icon.ico" --add-data "$root\source\ui.html;." `
    --add-data "$root\source\ui.css;." --add-data "$root\source\ui.js;." `
    --add-data "$root\source\folder.svg;." --add-data "$root\source\DMSans.ttf;." --add-data "$root\source\OFL.txt;." `
    --exclude-module tkinter --exclude-module PIL --exclude-module numpy `
    --distpath $root --workpath "$root\build" --specpath "$root\build" "$root\source\app.py"
exit $LASTEXITCODE
