"""Isolated PDF parser; parent enforces wall-clock and output bounds."""
import json
import sys

from pypdf import PdfReader


def main():
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    reader = PdfReader(sys.argv[1], strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDFs unsupported")
    if len(reader.pages) > 30:
        raise ValueError("Resume exceeds 30 pages")
    output = []
    for page in reader.pages:
        output.append((page.extract_text() or "")[:8000])
    print(json.dumps({"text": "\n".join(output)[:40000], "pages": len(reader.pages)}))


if __name__ == "__main__":
    main()
