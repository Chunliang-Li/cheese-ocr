"""CPU-only support for the static reader. No legacy training profile or Paddle."""
import hashlib
import cv2

DEFAULT = "cheeseocrV1.1"
DICT19 = "1aa1987a5b76e7813f0a05f6aa80d2d2187faa3f6673566f9ba90ead872afcbe"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def gray_line(image):
    return cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
