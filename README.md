# CRUX in a box

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/sage-princeton/crux-in-a-box)

Run autonomous agents on EC2 and inspect what they produce. Use the Agents SDK when a directory of prompts, workspace files and completion checks defines the task. Use the Agent Client Protocol (ACP) scaffold when a shared AgentRQ controller assigns work to Codex or Claude. This repository supports [CRUX evaluations](https://cruxevals.com/).

## Read the wiki

Install Node.js 22.22 or newer. From the root of this checkout, install the pinned reader once:

```sh
npm ci --prefix utilities/openwiki
```

Start OpenWiki whenever you want to read the guides:

```sh
npm run preview --prefix utilities/openwiki
```

Open the local URL printed in the terminal. The reader opens on **Overview**. Choose **Getting Started** for your first local SDK check or **Operational Tasks** to configure, deploy and manage a Run. The checked-in wiki needs no model credentials. Press Ctrl-C in the terminal to stop the reader.

You can also read the [overview](openwiki/quickstart.md) and [Getting Started](openwiki/overview/getting-started.md) directly as Markdown.

## Development

See [Contributing](CONTRIBUTING.md) for development setup, tests, quality checks and pull requests. Monitoring service changes have [additional checks](monitoring/README.md#development).
