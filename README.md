# GeoTIFF Flask Portal

Local Flask web app for processing and visualizing GeoTIFF metadata with a user-facing report and an admin dashboard for uploads.

## Features
- User view: metadata report + bounding box preview on an interactive map.
- Admin view: upload, delete, and set default GeoTIFF files.
- Bootstrap 5 UI with responsive layout.
- Basic error handling for missing or unreadable files.

## Project Structure
```
.
├── app.py
├── requirements.txt
├── uploads/
└── templates/
    ├── admin.html
    ├── base.html
    └── index.html
```

## Setup
### 1) Create and activate a virtual environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2) Install dependencies
```powershell
pip install -r requirements.txt
```

### 3) Add a default GeoTIFF (optional but recommended)
Place a GeoTIFF named `default.tif` in the `uploads/` folder or upload one via the Admin page and click "Set Default".

### 4) Run the app
```powershell
python app.py
```

Open the app at `http://127.0.0.1:5000`.

## Usage
- User View: `http://127.0.0.1:5000/`
- Admin View: `http://127.0.0.1:5000/admin`

## GitHub نشر (Initialize and push to GitHub)
```powershell
git init
git add .
git commit -m "Initial GeoTIFF Flask app"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

## Notes
- Max upload size is 100 MB (set in `app.py`).
- Supported formats: `.tif`, `.tiff`.
