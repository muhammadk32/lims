"""Patient photo upload helpers."""
import os
import uuid
from datetime import datetime

from flask import current_app

ALLOWED_EXT = {'.jpg', '.jpeg', '.png'}
MAX_BYTES = 8 * 1024 * 1024  # 8 MB raw upload cap
MAX_DIM = 1600               # px — resized down on save
JPEG_QUALITY = 82


def _upload_root():
    return os.path.join(current_app.instance_path, 'uploads', 'patients')


def _validate(file_storage):
    """Return lowercase ext or raise ValueError."""
    if not file_storage or not file_storage.filename:
        raise ValueError('empty')
    ext = os.path.splitext(file_storage.filename)[1].lower()
    if ext not in ALLOWED_EXT:
        raise ValueError('Only JPG or PNG photos are allowed.')
    file_storage.seek(0, os.SEEK_END)
    size = file_storage.tell()
    file_storage.seek(0)
    if size > MAX_BYTES:
        raise ValueError('Photo is too large (max 8 MB).')
    return ext


def save_patient_photo(patient, file_storage):
    """Save an uploaded photo for `patient` and set patient.photo_path.

    Returns True if a photo was saved, False if no file was provided.
    Raises ValueError with a user-facing message on invalid input.
    Caller is responsible for db.session.commit().
    """
    if not file_storage or not file_storage.filename:
        return False

    ext = _validate(file_storage)

    from PIL import Image
    import io

    try:
        img = Image.open(file_storage.stream)
        img.load()
    except Exception:
        raise ValueError('Could not read the image file.')

    # Normalise to RGB (PNG may be RGBA/P)
    if img.mode not in ('RGB', 'L'):
        img = img.convert('RGB')

    # Downscale oversized photos
    if max(img.size) > MAX_DIM:
        img.thumbnail((MAX_DIM, MAX_DIM), Image.LANCZOS)

    # Always store as JPEG for consistent size
    out_name = f'{patient.id}_{uuid.uuid4().hex[:8]}.jpg'
    out_dir = _upload_root()
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, out_name)

    img.save(out_path, 'JPEG', quality=JPEG_QUALITY, optimize=True)

    # Remove previous photo file if replacing
    if patient.photo_path:
        old = os.path.join(current_app.instance_path, 'uploads', patient.photo_path)
        try:
            if os.path.exists(old):
                os.remove(old)
        except OSError:
            pass

    patient.photo_path = os.path.join('patients', out_name).replace('\\', '/')
    return True
