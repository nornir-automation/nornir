Installing the Nornir agent skills
==================================

The ``nornir`` package includes agent skills: instructions that a coding agent, such as Claude
Code, Codex, Cursor or GitHub Copilot, reads before it writes code with Nornir. The skills ship
in the package, so the skills you install describe the Nornir version installed in your project.

The package includes these skills:

``nornir-writing-tasks``
   Write tasks with :doc:`typed results <../tutorial/task_results>`, report progress,
   handle failed hosts and run :doc:`Operations <operations>` across platforms.

``nornir-sync-and-async``
   Choose a :doc:`runner <../plugins/execution_model>`, write ``async def`` tasks,
   load inventory with ``AInitNornir`` and :doc:`monitor or cancel runs <long_running_tasks>`.

``nornir-choosing-connection-plugins``
   Choose between ``nornir_netmiko``, ``nornir_napalm`` and ``nornir_scrapli``, check
   the modes your installed plugins support and :doc:`manage connections <handling_connections>` in
   synchronous or asynchronous tasks.

The skills follow the `Agent Skills <https://agentskills.io>`_ format. They are in the
``.agents/skills/`` directory of the installed ``nornir`` package.

Install the skills in your project
----------------------------------

Use `Library Skills <https://library-skills.io/>`_. It finds the skills of the libraries
installed in your project and links them into the directory that your agent reads.

#. Add ``nornir`` to the dependencies in your project's ``pyproject.toml`` and install it, for
   example with ``uv add nornir``. By default, Library Skills only looks at the direct
   dependencies of your project.
#. From the project directory, run:

   .. code-block:: bash

      uvx library-skills

#. Select the Nornir skills, then select ``.agents/skills`` for Codex and most other agents,
   or ``.claude/skills`` for Claude Code. You can select both.

To install one skill without prompts, for example from a script:

.. code-block:: bash

   uvx library-skills install --skill nornir-writing-tasks --yes

Add ``--claude`` to install it in ``.claude/skills`` as well.

Library Skills creates relative symbolic links into the installed package by default. When you
upgrade Nornir, your agent reads the skills of the new version without another install. Use
``--copy`` to copy the files instead, for example on a system where symbolic links are not
available.

To check in CI that the installed skills match your dependencies, run
``uvx library-skills --check``. It exits with an error when a skill link is missing or broken.

Install the skills without installing Nornir
--------------------------------------------

To install the skills before you add Nornir to a project, install them from the Nornir
repository with the `skills <https://github.com/vercel-labs/skills>`_ command. Use the tag of
the Nornir version that you use, so that the skills match that version. For example, for
Nornir 3.7.0:

.. code-block:: bash

   npx skills add https://github.com/nornir-automation/nornir/tree/v3.7.0/nornir/.agents/skills

Add ``-g`` to install the skills for your user account, so that every project can use them.

Use the full URL. The short form ``npx skills add nornir-automation/nornir`` finds the skills
that Nornir contributors use to work on the Nornir repository, not the skills for writing code
with Nornir.

A skill installed this way does not change when you upgrade Nornir. Install it again from the
new tag after an upgrade.
