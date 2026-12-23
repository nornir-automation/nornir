![Build Status](https://github.com/nornir-automation/nornir/workflows/test%20nornir/badge.svg) [![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff) [![Coverage Status](https://coveralls.io/repos/github/nornir-automation/nornir/badge.svg?branch=main)](https://coveralls.io/github/nornir-automation/nornir?branch=main)

# Nornir

![logo][logo]

Nornir is a Python framework for network automation. Write a task as a Python function, select hosts from your inventory and run the task across those hosts. You can step through the task with your usual Python debugger.

**Returning to Nornir?** The [3.7 upgrade guide](https://nornir.readthedocs.io/en/stable/upgrading/3_7.html) covers what to check in your scripts and how to see results as each host finishes. The threaded runner is still the default.

## Install

Nornir 3.7.0 supports Python 3.10 through 3.15. This is the last release to support Python 3.10.

We recommend [uv](https://docs.astral.sh/uv/) for managing Python dependencies. In a uv project, run `uv add nornir`. If you use pip, run `python -m pip install nornir` in your virtual environment.

## Plugins

Nornir includes `SimpleInventory` and the threaded, serial and asyncio runners. Install [community plugins](https://nornir.readthedocs.io/en/stable/community/plugin_list.html) separately for device connections, vendor-specific tasks and integrations.

If you wrote a plugin and want to add it to the list don't hesitate to [add it yourself](https://github.com/nornir-automation/nornir/blob/main/docs/community/plugin_list.rst)

## Development version

If you want to clone the repo and install it from there you will need to use [uv](https://github.com/astral-sh/uv).

## Documentation

Read the [Nornir documentation](https://nornir.readthedocs.io/) online or review its [code here](https://github.com/nornir-automation/nornir/tree/develop/docs)

## External Resources

Below you can find links to talks, blog posts, podcasts and other resources:

* June 2026 - [OpsMill as new steward of Nornir](https://opsmill.com/nornir-joins-opsmill/)
* April 2019 - Packet Pushers podcast - [Heavy Networking 445: An Introduction To The Nornir Automation Framework](https://packetpushers.net/podcast/heavy-networking-445-an-introduction-to-the-nornir-automation-framework/)
* May 2018 - Software Gone Wild podcast - [IPSpace podcast about nornir](http://blog.ipspace.net/2018/05/network-automation-with-brigade-on.html)
* Sep 2018 - IPSpace network automation solutions - [Nornir workshop](https://my.ipspace.net/bin/list?id=NetAutSol&module=9#NORNIR) ([slides](https://github.com/dravetech/nornir-workshop/blob/master/nornir-workshop.pdf))
* May 2018 - Networklore - [Introducing Nornir - The Python automation framework](https://networklore.com/introducing-brigade/)
* May 2018 - Cisco blogs - [Exploring Nornir, the Python Automation Framework](https://blogs.cisco.com/developer/nornir-python-automation-framework)

## Bugs & New features

If you think you have bug or would like to request a new feature, please register a GitHub account and [open an issue](https://github.com/nornir-automation/nornir/issues).

## Contact & Support

Official channel for communicating issues is via [GitHub issues](https://github.com/nornir-automation/nornir/issues) and you can use [GitHub discussions](https://github.com/nornir-automation/nornir/discussions) for general discussions around nornir.

In addition, you can join the community in our `#nornir` channel in the [OpsMill Discord server](https://discord.gg/opsmill).

There's also a Slack channel in the [networktoCode Slack team](https://networktocode.herokuapp.com/) that's being monitored.

## Contributing to Nornir

If you want to help the project, the [Contribution Guidelines](https://nornir.readthedocs.io/en/develop/contributing/index.html) is the best place to start.

[logo]: https://raw.githubusercontent.com/nornir-automation/nornir/main/docs/_static/logo/nornir_logo_02.jpg "nornir logo"
