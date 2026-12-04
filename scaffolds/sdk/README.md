# Agents SDK scaffold

A Run uses a [drop-in](../../openwiki/configuration/drop-in.md) to select its agents, tools, phases and gates. Begin with the [local smoke check](../../openwiki/overview/getting-started.md). To change the scaffold, see [Add a gate](../../openwiki/configuration/extend.md).

## Development

From this directory, using Python 3.12:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r ../../requirements-dev.txt
.venv/bin/python -m pytest -q tests
```
