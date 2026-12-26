"""Pin the tested virtual environment's dependency graph for Python 3.12."""
from importlib.metadata import distribution
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOTS = ["fastapi", "uvicorn", "httpx", "pydantic", "pydantic-settings", "APScheduler", "beautifulsoup4",
         "psutil", "pypdf", "cryptography", "google-auth", "google-auth-oauthlib", "tzdata", "filelock"]
RESEARCH = ["ddgs"]
DEV = ["pytest", "pytest-asyncio", "ruff"]


def pin(name):
    dist = distribution(name)
    return dist.metadata["Name"] + "==" + dist.version


def dependencies(roots):
    pending, seen, visited = [Requirement(name) for name in roots], set(), set()
    while pending:
        current = pending.pop()
        name = canonicalize_name(current.name)
        key = (name, tuple(sorted(current.extras)))
        if key in visited:
            continue
        visited.add(key)
        seen.add(name)
        for spec in distribution(name).requires or []:
            requirement = Requirement(spec)
            if requirement.marker is None or any(requirement.marker.evaluate({"extra": extra})
                                                  for extra in ("", *current.extras)):
                pending.append(requirement)
    return sorted(pin(name) for name in seen)


def main():
    root = Path(__file__).resolve().parents[1]
    root.joinpath("requirements.txt").write_text("\n".join(pin(name) for name in ROOTS) + "\n")
    root.joinpath("requirements-dev.txt").write_text("-r requirements.txt\n-r requirements-research.txt\n" + "\n".join(pin(name) for name in DEV) + "\n")
    comment = "# Tested on Python 3.12 / Windows. Includes harmless cross-platform dependencies.\n"
    root.joinpath("requirements.lock.txt").write_text(comment + "\n".join(dependencies(ROOTS)) + "\n")
    root.joinpath("requirements-dev.lock.txt").write_text(comment + "\n".join(dependencies(ROOTS+RESEARCH+DEV)) + "\n")
    root.joinpath("requirements-research.txt").write_text("\n".join(pin(name) for name in RESEARCH) + "\n")
    root.joinpath("requirements-research.lock.txt").write_text(comment + "\n".join(dependencies(ROOTS+RESEARCH)) + "\n")
    print("Wrote runtime and development direct pins and transitive locks")


if __name__ == "__main__":
    main()
