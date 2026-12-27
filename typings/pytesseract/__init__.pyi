# Typed stub for the one pytesseract call the OCR step makes; the package ships no types.
from PIL import Image

def image_to_string(image: Image.Image, lang: str | None = ..., config: str = ...) -> str: ...
