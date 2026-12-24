"""Bounded in-memory label image preparation; hashes identify original bytes."""

import base64
from dataclasses import dataclass
import hashlib
import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.exceptions import HTTPException


IMAGE_BYTES = 6 * 1024 * 1024
BATCH_BYTES = 18 * 1024 * 1024
# Engineering limits, below Pillow's bomb threshold. Never resize/crop silently.
MAX_PIXELS = 20_000_000
MAX_SIDE = 12_000
# Allow a maximally populated previous Label, including JSON-escaped Unicode,
# in addition to three images. Arbitrary whitespace/headers remain bounded.
FORM_BYTES = 16 * 1024 * 1024
BODY_BYTES = BATCH_BYTES + FORM_BYTES + 64 * 1024


@dataclass(frozen=True)
class PreparedImage:
    sha256: str
    data_url: str


def prepare_image(raw: bytes, content_type: str):
    if len(raw) > IMAGE_BYTES:
        raise HTTPException(413)
    digest = hashlib.sha256(raw).hexdigest()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise HTTPException(422)
                if content_type != Image.MIME[image.format] or getattr(image, "is_animated", False):
                    raise HTTPException(422)
                width, height = image.size
                if width * height > MAX_PIXELS or max(width, height) > MAX_SIDE:
                    raise HTTPException(413)
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
                with ImageOps.exif_transpose(image) as upright:
                    with upright.convert("RGB") as clean:
                        clean.info.clear()
                        output = io.BytesIO()
                        clean.save(output, format="PNG")
                        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        return PreparedImage(digest, "data:image/png;base64," + encoded)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(413) from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise HTTPException(422) from None
