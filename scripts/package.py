"""Create a source-only archive. Never include data, credentials, caches or environments."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    root = Path(__file__).resolve().parents[1]
    output = root.parent / "personal-ai-agent-source.zip"
    allowed = {"README.md", "requirements.txt", "requirements-dev.txt", "requirements.lock.txt",
               "requirements-dev.lock.txt", "requirements-research.txt", "requirements-research.lock.txt",
               "pyproject.toml", ".env.example", ".gitignore"}
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if not path.is_file() or any(part in {".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".git"}
                                         for part in relative.parts):
                continue
            if relative.as_posix() == "data/.gitkeep" or (len(relative.parts) == 1 and path.name in allowed) or (
                relative.parts[0] in {"app", "tests", "scripts", "docs"} and path.suffix in {".py", ".md", ".json"}):
                archive.write(path, "personal-ai-agent/" + relative.as_posix())
    print(output)


if __name__ == "__main__":
    main()
