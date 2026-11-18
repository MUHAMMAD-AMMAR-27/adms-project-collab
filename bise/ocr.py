"""Unified OCR Engine for BISE Board CAPTCHAs.

Uses a prioritized dual-engine approach:
1. Primary: ddddocr (specialized neural model, ~98% accuracy on text CAPTCHAs)
2. Fallback: Tesseract 5 (with contrast enhancement, thresholding, and LANCZOS upscaling)
"""
import io
import re
import sys
from PIL import Image

_DDDD_INSTANCE = None


def solve_text_captcha(img_bytes: bytes) -> str:
    """Solve an alphanumeric image CAPTCHA from raw image bytes."""
    global _DDDD_INSTANCE

    # Primary: ddddocr (specialized deep learning model)
    try:
        import ddddocr

        if _DDDD_INSTANCE is None:
            _DDDD_INSTANCE = ddddocr.DdddOcr(show_ad=False)
        result = _DDDD_INSTANCE.classification(img_bytes)
        if result:
            return re.sub(r"[^A-Z0-9]", "", result.upper().strip())
    except ImportError:
        pass  # ddddocr not installed; use Tesseract fallback
    except Exception as e:
        print(f"[ddddocr] note: {e}, falling back to Tesseract", file=sys.stderr)

    # Fallback: Tesseract 5 with dedicated preprocessing pipeline
    try:
        import pytesseract
        from PIL import ImageEnhance

        img = Image.open(io.BytesIO(img_bytes)).convert("L")
        # Enhance contrast
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(2.0)
        # Binary thresholding
        threshold = 135
        img = img.point(lambda p: 255 if p > threshold else 0)
        # 2x upscale with LANCZOS filter for optimal OCR recognition
        img = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)

        text = pytesseract.image_to_string(
            img, config="--psm 8 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        ).strip()
        return re.sub(r"[^A-Z0-9]", "", text.upper())
    except Exception as e:
        print(f"[Tesseract] OCR error: {e}", file=sys.stderr)
        return ""
