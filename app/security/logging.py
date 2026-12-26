import json
import logging
import re


class SafeFormatter(logging.Formatter):
    def format(self, record):
        message = record.getMessage()
        message = re.sub(r"(?i)(bearer\s+|token[=: ]+|api[_-]?key[=: ]+)\S+", r"\1[REDACTED]", message)
        message = re.sub(r"bot\d+:[A-Za-z0-9_-]+", "bot[REDACTED]", message)
        return json.dumps({"level": record.levelname, "logger": record.name, "message": message})


def setup_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in ("httpx", "httpcore", "apscheduler"):
        logging.getLogger(name).setLevel(logging.WARNING)
