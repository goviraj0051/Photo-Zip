PHOTO BATCH 50MB TOOL - QUICK GUIDE
===================================

Files:
- photo_batch_50mb.py : Main Python script
- requirements.txt    : Needed Python package (Pillow)
- run_photo_batch.bat : Double-click panni run panna (Windows)

Setup & Run:
1. photo_batch_50mb.py file-ah VS Code / Notepad-la open pannunga.
2. Top-la irukura SETTINGS edit pannunga:
   - INPUT_PATH         : Unga photo folder path illa .zip file path
   - OUTPUT_FOLDER      : Output save aaga vendiya fresh empty folder path
   - MAX_MB             : Default 48 (strictly 50 MB-kulla safe margin)
   - KEEP_BATCH_FOLDERS : True (folders/ + zips/ rendum) | False (zips/ mattum)
   - DEDUP_GLOBAL       : False (year group-kulla duplicate skip) | True (ella year serthu)
3. run_photo_batch.bat double-click pannunga, illa terminal-la:
      pip install -r requirements.txt
      python photo_batch_50mb.py

Features:
- Input: Folder, .zip file, illa rendu mix-ah irundhalum direct-ah read pannum.
- Structure: 101/, 102/ subfolders maintain aagum; flat photos-um clean-ah pack aagum.
- Rotation: EXIF Orientation tag thappa irukura photos-ah mattum nera rotate panni save pannum.
- Duplicate Skip: Exact same photo (MD5 hash) vandha skip pannidum; filename mattum same-ah irundha _1, _2 nu rename pannum.
- Year-wise Naming: Folder/ZIP name-la year irundha 2024_Batch_1, 2024_Batch_2... illa na BATCH_1, BATCH_2...
- Reports: summary_report.csv (batch count & MB) matrum skipped_log.csv (skip aana files irundha).
