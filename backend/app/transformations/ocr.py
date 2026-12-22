"""Text inside pictures, read with Tesseract when it is installed on the server.

Optional by design: without Tesseract a picture is reported, never guessed at. Set DOCUMENT_OCR=off
to turn it off where it is installed. Runs as a separate process with a time limit, reading only the
picture's bytes; nothing leaves the server.
"""
import io
import os
import shutil
import subprocess
import time

from PIL import Image, UnidentifiedImageError

MAX_PICTURES = 25          # Per document: OCR is slow, and a document rarely has more sample pictures than this.
MAX_PIXELS = 12_000_000    # Larger pictures are scaled down first.
TIMEOUT = 20
BUDGET = 30                # Seconds from the start of a document in which pictures are still read: proxies usually stop waiting after 60.


def available():
    return os.getenv('DOCUMENT_OCR', 'auto').lower() not in ('off', 'false', '0', 'no') and shutil.which('tesseract') is not None


class Allowance:
    """How many pictures of one document may still be read. The rest are reported like any unreadable picture, never guessed."""

    def __init__(self):
        self.seen, self.until = 0, time.monotonic() + BUDGET

    def another(self):
        self.seen += 1
        return self.seen <= MAX_PICTURES and time.monotonic() < self.until and available()


def worth_reading(width, height):
    """Icons, logos and thin rules hold no sample."""
    return width >= 160 and height >= 50 and width / max(height, 1) < 25


def read(data):
    """The picture's text, or '' when it cannot be read."""
    if not available():
        return ''
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return ''
    if not worth_reading(*image.size):
        return ''
    image = image.convert('L')
    if image.width * image.height > MAX_PIXELS:
        scale = (MAX_PIXELS / (image.width * image.height)) ** .5
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    elif image.width < 1200:
        # Small screenshots read far better at twice the size.
        image = image.resize((image.width * 2, image.height * 2), Image.LANCZOS)
    png = io.BytesIO()
    image.save(png, 'PNG')
    try:
        # --psm 6: one block of text, which keeps a sample's lines and indentation in order.
        done = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '6', '-c', 'preserve_interword_spaces=1'],
                              input=png.getvalue(), capture_output=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.decode('utf-8', errors='replace').strip() if done.returncode == 0 else ''
