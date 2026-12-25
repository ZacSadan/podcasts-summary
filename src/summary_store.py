"""Persist finished summaries as one JSON file each under data/summaries/.

One file per episode (rather than a single shared file) is deliberate: the git rebase
handling in main.py and the workflow can only auto-resolve conflicts in data/seen.json,
so nothing else may ever be edited by two runs at once.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

SUMMARIES_DIR = Path(__file__).resolve().parent.parent / "data" / "summaries"
MAX_SUMMARIES = 100


def save_summary(episode, content: dict, directory: Path = SUMMARIES_DIR) -> Path:
    """Write one summary and prune everything beyond the newest MAX_SUMMARIES.
    A reprocessed episode replaces its previous file."""
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    id_hash = hashlib.sha1(episode.id.encode("utf-8")).hexdigest()[:12]
    path = directory / f"{now:%Y%m%dT%H%M%S}_{id_hash}.json"
    record = {
        "id": episode.id,
        "feed_name": episode.feed_name,
        "feed_type": episode.feed_type,
        "title": episode.title,
        "author": episode.author,
        "url": episode.url,
        "published": episode.published.isoformat(),
        "generated": now.isoformat(),
        **content,
    }
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    for old in directory.glob(f"*_{id_hash}.json"):
        if old != path:
            old.unlink()
    # Filenames start with the generation time, so name order is age order.
    for old in sorted(directory.glob("*.json"))[:-MAX_SUMMARIES]:
        old.unlink()
    return path


def load_summaries(directory: Path = SUMMARIES_DIR) -> list[dict]:
    """Return up to MAX_SUMMARIES records, newest first. Unreadable files are skipped."""
    records = []
    for path in sorted(directory.glob("*.json"), reverse=True)[:MAX_SUMMARIES]:
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            logger.warning(f"Skipping unreadable summary {path.name}: {e}")
    return records
