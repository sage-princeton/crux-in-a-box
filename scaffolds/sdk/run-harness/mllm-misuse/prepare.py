"""Resolve a staged drop-in before launch. The NeurIPS 2026 style ships in workspace/paper/."""

import argparse
import re
from pathlib import Path


# docstr-coverage:excused `TODO(AE-386): document prepare.`
def prepare(root, channel, after_ts):  # type: ignore[no-untyped-def]  # TODO(AE-387)
    for value, pattern, name in ((channel, r"[CG][A-Z0-9]+", "channel"), (after_ts, r"\d+(?:\.\d+)?", "after_ts")):
        if not re.fullmatch(pattern, value):
            raise ValueError(f"Invalid {name}")
    config = root / "scaffold.toml"
    text = config.read_text()
    for key, value in {"SLACK_CHANNEL_ID": channel, "SLACK_AFTER_TS": after_ts}.items():
        if "{{" + key + "}}" not in text:
            raise ValueError("Drop-in is already resolved; use a fresh staged copy for a new run")
        text = text.replace("{{" + key + "}}", value)
    config.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--after-ts", required=True)
    args = parser.parse_args()
    prepare(Path(__file__).resolve().parent, args.channel, args.after_ts)
    print("Drop-in resolved. Run scaffold check before starting.")
