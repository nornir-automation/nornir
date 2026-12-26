How to contribute to Nornir
============================

First of all, thank you for considering to contribute to this project!

Several ways to contribute
--------------------------

There are several things you can do to help the project.

- Spread the word about Nornir
- Suggest great features
- Report bugs
- Fix typos
- Write documentation
- Contribute your plugins
- Improve the Nornir core

Spread the word about Nornir
-----------------------------

Even if you aren't in the position that you can contribute your time to this project, it still helps us if you spread the word about the project. It could be just a short notice in social media or a discussion you have with your friends. As more people become aware of the project there's a better chance that we reach people who are able to contribute. So, even if you can't directly contribute yourself, someone you refer to us might.

Suggesting new features
-----------------------

It could be that you are aware of something that would be great to have in Nornir and we are always welcoming feature requests. Make sure you explain in what scenario your suggested feature would be useful.

Reporting bugs
--------------

When you are `reporting bugs <https://github.com/nornir-automation/nornir/issues>`_, make sure that you give a explanation about the outcome that you expect and what you are seeing. The bugs which are hardest to fix are the ones which we are unable to reproduce. For this reason it's important that you describe what you did and show us how we can reproduce the bug in another environment.

Fix typos
---------

While we try to take care, getting all the works correct can be.. differcult. Typos are the easiest things to fix and if you find any you can help us from looking silly. You can find more typos to fix by looking in the `Nornir source code <https://github.com/nornir-automation/nornir/tree/develop/nornir>`_ or by visiting the `Nornir documentation <https://nornir.readthedocs.io>`_.

Writing documentation
---------------------

Documentation is another great way to help if you don't want to contribute actual code. The documentation of Nornir is divided into different sections.

- Tutorials: Aims to help people learn Nornir with a lot of handholding, the user might not end up with something useful after following the tutorial. The goal is for people to learn how to use Nornir.
- How-to guides: This sections goal is to help people solve a specific task with Nornir
- Reference guides: This section describe the Nornir API and plugins. Most of the content in this area is generated from the source code itself.
- Agent skills: The skills in ``nornir/.agents/skills/`` give coding agents guidance on how to write code with Nornir. They ship inside the ``nornir`` package, so each release carries the skills for its own version.

Contributions to the documentation can be small fixes such as changing sentences to make the text more clear, or it could be new guides.

When a pull request changes behaviour or public API that a skill describes, update that skill in the same pull request. A skill describes only the APIs of the release it ships with. When an API is removed, remove it from every skill that mentions it, and do not recommend a deprecated API in a skill. ``make wheel`` builds the package and fails if a skill is missing from the wheel.

Contributing plugins
--------------------

If you have written your custom plugin for Nornir there's a good chance that it can be useful for others as well. General guidelines when writing plugins are:

- Make them as generic as possible, it doesn't help others if they only work in your environment
- Make sure that it's possible to have unit tests which automatically test that the plugins are working


Contributing to the Nornir core
--------------------------------

When you are contributing code to the core of Nornir make sure that the existing tests are passing, and add tests for the code you wrote. Having your tests in place ensures that other won't accidentally break the contributed code in the future.

Before you make any significant code changes to the core, it's recommended that you open a GitHub issue to discuss your ideas.

Setting up your environment
---------------------------

Nornir uses `uv <https://docs.astral.sh/uv/>`_ to manage dependencies and virtual environments. Install it either the recommended way: ``curl -LsSf https://astral.sh/uv/install.sh | sh`` or with ``pipx install uv``.

Then install the project dependencies:

.. code-block:: bash

   uv sync --locked

Optionally, you can install `Docker <https://docs.docker.com/get-started/get-docker/>`_ to run the whole test suite in a container (see the Tests section below).

Updating dependencies
---------------------

Nornir dependencies are managed by `uv <https://docs.astral.sh/uv/>`_ (see `Setting up your environment`_ above).

The guidelines to pin dependencies are:

1. Application (runtime) dependencies are kept as loose as possible so Nornir installs into the broadest range of environments:
    a. if semver is supported we pin to major release
    b. if semver is not supported we pin to specific version
2. Development dependencies may be pinned or constrained to ranges; ``pyproject.toml`` and ``uv.lock`` are the reference for the actual versions in use.

Then, to update them:

1. Adding, removing or changing a dependency requires **maintainer approval**, recorded in the pull request that makes the change. Approval is the gate: no dedicated issue and no dependency-only pull request is required, and your work does not need to wait for one. A feature or fix PR may carry the dependency change its own code needs, provided the change is limited to what that code actually requires, includes the resulting ``uv.lock`` update, and is called out explicitly for review.
2. Prior to a release we will update dependencies. A bulk refresh unrelated to any feature should still land on its own, so that lockfile churn is never mixed into a behavioural change.

These guidelines are not set in stone and can be changed or broken if there is a compelling reason.

Coding style
------------

Nornir uses `Ruff <https://docs.astral.sh/ruff/>`_. Ruff makes it easy for you to format your code as you can do so automatically after installing it.

.. code-block:: bash

   uv run ruff format --check .

The Ruff GitHub repo has information about how you can integrate Ruff in your editor.

Tests
-------------
As part of the automatic CI on every pull request, besides coding style checks and linting with ``ruff``, static type checking with ``mypy``, unit tests with ``pytest``, docs generation with ``sphinx`` and ``nbsphinx`` (for Jupyter notebooks) and verification of outputs in Jupyter notebook tutorials with pytest plugin ``nbval``.

Pull requests, pushes to ``main`` or ``develop``, and tags run the tests on every supported Python version on Linux and Windows. While GitHub-hosted macOS runner capacity is limited, macOS tests run weekly on Saturdays at 10:17 UTC, using Python 3.10 and 3.15 on both ``main`` and ``develop``.

After modifying any code in the core, at first, we recommend running unit tests locally before running the whole test suite (which takes longer time):

.. code-block:: bash

   uv run pytest

To run all CI tests, execute:

.. code-block:: bash

   make tests

To run only verification of Jupyter notebook tutorials outputs with ``nbval`` execute:

.. code-block:: bash

   make nbval

To run a specific unit test:

.. code-block:: bash

   make pytest ARGS="tests/core/test_tasks.py"

Alternatively, you can run the whole test suite inside a Docker container matching the CI Linux environment:

.. code-block:: bash

   make docker-tests

You can find commands to run other groups of tests in the ``Makefile``

Releasing
---------

Publishing a GitHub release publishes the package to `PyPI <https://pypi.org/project/nornir/>`_. Maintainers no longer build or upload the package by hand.

1. Open a pull request that sets ``version`` in ``pyproject.toml``, refreshes ``uv.lock`` with ``uv lock`` and dates the release section of ``CHANGELOG.rst``. Merge it into ``main``.
2. Create a GitHub release with a tag named ``v`` followed by that version, for example ``v3.7.0``. Mark alpha, beta and release-candidate versions as pre-releases.
3. Publishing the release starts the ``release nornir`` workflow (``.github/workflows/release.yaml``). The workflow:

   - stops with an error if the tag, without its ``v``, differs from the version in ``pyproject.toml``
   - builds the sdist and the wheel, and imports the wheel in a clean environment
   - uploads both files to PyPI through the ``pypi`` GitHub environment, using PyPI trusted publishing, so no PyPI token is stored in GitHub

If the workflow fails before the upload because of a temporary problem, re-run it from the Actions tab. If the fix needs a change to the repository, merge the fix, then delete the release and its tag and create them again, so the tag points at the fixed commit. PyPI never accepts the same version twice, so a fix after a successful upload needs a new version.
