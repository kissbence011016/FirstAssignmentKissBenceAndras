import os
from datetime import datetime

import folium
import numpy as np
import rasterio
from flask import Flask, flash, redirect, render_template, request, url_for
from rasterio.errors import RasterioIOError
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds
from werkzeug.utils import secure_filename
from PIL import Image


APP_ROOT = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(APP_ROOT, "uploads")
DEFAULT_TIFF = os.path.join(UPLOAD_FOLDER, "default.tif")
PREVIEW_FOLDER = os.path.join(APP_ROOT, "static", "previews")
ALLOWED_EXTENSIONS = {".tif", ".tiff"}

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024  # 500 MB
app.secret_key = "change-me-in-production"


def ensure_upload_folder():
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(PREVIEW_FOLDER, exist_ok=True)


def allowed_file(filename: str) -> bool:
    _, ext = os.path.splitext(filename.lower())
    return ext in ALLOWED_EXTENSIONS


def list_geotiffs():
    ensure_upload_folder()
    files = []
    for name in os.listdir(app.config["UPLOAD_FOLDER"]):
        if allowed_file(name):
            path = os.path.join(app.config["UPLOAD_FOLDER"], name)
            files.append(
                {
                    "name": name,
                    "size_kb": round(os.path.getsize(path) / 1024, 2),
                    "modified": datetime.fromtimestamp(os.path.getmtime(path)),
                }
            )
    files.sort(key=lambda x: x["modified"], reverse=True)
    return files


def extract_metadata(tiff_path: str):
    with rasterio.open(tiff_path) as dataset:
        bounds = dataset.bounds
        if dataset.crs is None:
            raise ValueError("GeoTIFF has no CRS; cannot render on map.")
        bounds_wgs84 = transform_bounds(
            dataset.crs, "EPSG:4326", bounds.left, bounds.bottom, bounds.right, bounds.top, densify_pts=21
        )
        metadata = {
            "crs": str(dataset.crs) if dataset.crs else "Unknown",
            "bounds": bounds,
            "bounds_wgs84": bounds_wgs84,
            "width": dataset.width,
            "height": dataset.height,
            "count": dataset.count,
        }
    return metadata


def build_bbox_map(metadata):
    left, bottom, right, top = metadata["bounds_wgs84"]
    if not (-90 <= bottom <= 90 and -90 <= top <= 90 and -180 <= left <= 180 and -180 <= right <= 180):
        raise ValueError("GeoTIFF bounds are outside WGS84 ranges; check the dataset CRS.")
    center_lat = (top + bottom) / 2
    center_lng = (left + right) / 2

    m = folium.Map(
        location=[center_lat, center_lng],
        zoom_start=8,
        tiles="OpenStreetMap",
        width="100%",
        height="420px",
    )

    polygon = [
        [bottom, left],
        [bottom, right],
        [top, right],
        [top, left],
        [bottom, left],
    ]
    folium.Polygon(
        locations=polygon,
        color="#2563eb",
        weight=2,
        fill=True,
        fill_color="#60a5fa",
        fill_opacity=0.4,
        tooltip="GeoTIFF bounding box",
    ).add_to(m)

    if metadata.get("preview_path") and os.path.exists(metadata["preview_path"]):
        folium.raster_layers.ImageOverlay(
            image=metadata["preview_path"],
            bounds=[[bottom, left], [top, right]],
            opacity=0.7,
            name="GeoTIFF preview",
        ).add_to(m)

    folium.LayerControl().add_to(m)
    m.fit_bounds([[bottom, left], [top, right]])
    return m._repr_html_()


def _stretch_to_uint8(arr: np.ndarray) -> np.ndarray:
    arr = np.nan_to_num(arr, nan=0.0)
    low = np.percentile(arr, 2)
    high = np.percentile(arr, 98)
    if high - low < 1e-6:
        return np.zeros_like(arr, dtype=np.uint8)
    scaled = (arr - low) / (high - low)
    scaled = np.clip(scaled, 0, 1)
    return (scaled * 255).astype(np.uint8)


def generate_preview(tiff_path: str, metadata: dict) -> str | None:
    ensure_upload_folder()
    base = os.path.splitext(os.path.basename(tiff_path))[0]
    stamp = int(os.path.getmtime(tiff_path))
    out_name = f"{base}_{stamp}.png"
    out_path = os.path.join(PREVIEW_FOLDER, out_name)

    if os.path.exists(out_path):
        return out_path

    with rasterio.open(tiff_path) as src:
        if src.crs is None:
            return None
        dst_crs = "EPSG:4326"
        transform, width, height = calculate_default_transform(
            src.crs, dst_crs, src.width, src.height, *src.bounds
        )

        max_size = 1024
        if max(width, height) > max_size:
            scale = max_size / max(width, height)
            width = max(1, int(width * scale))
            height = max(1, int(height * scale))
            transform, width, height = calculate_default_transform(
                src.crs, dst_crs, src.width, src.height, *src.bounds, dst_width=width, dst_height=height
            )

        if src.count >= 3:
            dest = np.zeros((3, height, width), dtype=np.float32)
            for band in range(3):
                reproject(
                    source=rasterio.band(src, band + 1),
                    destination=dest[band],
                    src_transform=src.transform,
                    src_crs=src.crs,
                    dst_transform=transform,
                    dst_crs=dst_crs,
                    resampling=Resampling.bilinear,
                )
            r = _stretch_to_uint8(dest[0])
            g = _stretch_to_uint8(dest[1])
            b = _stretch_to_uint8(dest[2])
            rgb = np.dstack([r, g, b])
        else:
            dest = np.zeros((height, width), dtype=np.float32)
            reproject(
                source=rasterio.band(src, 1),
                destination=dest,
                src_transform=src.transform,
                src_crs=src.crs,
                dst_transform=transform,
                dst_crs=dst_crs,
                resampling=Resampling.bilinear,
            )
            gray = _stretch_to_uint8(dest)
            rgb = np.dstack([gray, gray, gray])

        image = Image.fromarray(rgb, mode="RGB")
        image.save(out_path, format="PNG")

    return out_path


@app.route("/")
def index():
    ensure_upload_folder()
    tiff_path = DEFAULT_TIFF if os.path.exists(DEFAULT_TIFF) else None
    if tiff_path is None:
        files = list_geotiffs()
        if files:
            tiff_path = os.path.join(app.config["UPLOAD_FOLDER"], files[0]["name"])
    data = {
        "metadata": None,
        "map_html": None,
        "missing": False,
        "error": None,
        "tiff_name": os.path.basename(tiff_path) if tiff_path else "default.tif",
        "tiff_note": None,
    }

    if not tiff_path or not os.path.exists(tiff_path):
        data["missing"] = True
        data["error"] = "Default GeoTIFF file not found."
        return render_template("index.html", **data)

    if os.path.basename(tiff_path) != os.path.basename(DEFAULT_TIFF):
        data["tiff_note"] = "Showing latest uploaded GeoTIFF because default.tif was not found."

    try:
        metadata = extract_metadata(tiff_path)
        data["metadata"] = metadata

        try:
            preview_path = generate_preview(tiff_path, metadata)
            if preview_path:
                metadata["preview_path"] = preview_path
        except Exception as exc:
            data["error"] = f"Preview generation failed: {exc}"

        try:
            data["map_html"] = build_bbox_map(metadata)
        except Exception as exc:
            data["error"] = f"Map render failed: {exc}"
    except RasterioIOError as exc:
        data["error"] = f"Unable to read GeoTIFF: {exc}"
    except Exception as exc:
        data["error"] = f"Unexpected error while reading GeoTIFF: {exc}"

    return render_template("index.html", **data)


@app.route("/admin", methods=["GET", "POST"])
def admin():
    ensure_upload_folder()

    if request.method == "POST":
        if "upload" in request.form:
            file = request.files.get("file")
            if not file or file.filename == "":
                flash("Please choose a GeoTIFF file to upload.", "warning")
            elif not allowed_file(file.filename):
                flash("Only .tif or .tiff files are allowed.", "danger")
            else:
                filename = secure_filename(file.filename)
                save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
                try:
                    file.save(save_path)
                    if os.path.exists(save_path) and os.path.getsize(save_path) > 0:
                        flash(f"Uploaded {filename}.", "success")
                    else:
                        flash("Upload failed: file was empty.", "danger")
                except OSError as exc:
                    flash(f"Upload failed: {exc}", "danger")

        if "delete" in request.form:
            filename = request.form.get("filename")
            if filename and allowed_file(filename):
                path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
                if os.path.exists(path):
                    os.remove(path)
                    flash(f"Deleted {filename}.", "success")
                else:
                    flash("File not found.", "warning")

        return redirect(url_for("admin"))

    files = list_geotiffs()
    return render_template("admin.html", files=files)


@app.errorhandler(413)
def request_entity_too_large(error):
    flash("Upload failed: file is too large for the current limit.", "danger")
    return redirect(url_for("admin"))


@app.route("/set-default/<filename>", methods=["POST"])
def set_default(filename):
    ensure_upload_folder()
    if not allowed_file(filename):
        flash("Invalid file type.", "danger")
        return redirect(url_for("admin"))

    src = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    if not os.path.exists(src):
        flash("File not found.", "warning")
        return redirect(url_for("admin"))

    try:
        with open(src, "rb") as rf, open(DEFAULT_TIFF, "wb") as wf:
            wf.write(rf.read())
        flash(f"{filename} is now the default GeoTIFF.", "success")
    except OSError as exc:
        flash(f"Could not set default file: {exc}", "danger")

    return redirect(url_for("admin"))


if __name__ == "__main__":
    ensure_upload_folder()
    app.run(debug=True)
