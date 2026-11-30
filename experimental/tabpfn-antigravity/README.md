# TabPFN with Antigravity CLI

This experimental scaffold uses Antigravity CLI and a persistent research workspace. Inspect [the deployment entry point](deploy.py) for Box setup and [the loop](loop.py) for phase transitions. The operator exchanges messages with the coordinator through the [workspace inbox](workspace/OPERATOR_INBOX.md).

Run the component checks from this directory with `python3 -m unittest discover -s tests`.
