# Makes "PDF Downloader.exe" in this folder.
$root = $PSScriptRoot
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "PDF Downloader" `
    --icon "$root\source\icon.ico" --add-data "$root\source\ui.html;." `
    --exclude-module tkinter --exclude-module PIL --exclude-module numpy `
    --distpath $root --workpath "$root\build" --specpath "$root\build" "$root\source\app.py"
exit $LASTEXITCODE
