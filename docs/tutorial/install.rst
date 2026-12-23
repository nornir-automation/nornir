Installing Nornir
=================

Use a virtual environment for your project. Nornir 3.7 supports Python 3.10
through 3.15. For a new environment, choose Python 3.11 or later because 3.7.0
is the last release to support Python 3.10.

We recommend `uv <https://docs.astral.sh/uv/>`_ for managing Python
dependencies. From your uv project directory, install Nornir and check
which version Python imports.

.. code-block:: bash

   uv add nornir
   uv run python -c "import nornir; print(nornir.__version__)"

If you use pip, install Nornir from `PyPI <https://pypi.org/project/nornir/>`_
in your activated virtual environment.

.. code-block:: bash

   python -m pip install nornir
   python -c "import nornir; print(nornir.__version__)"

Plugins
-------

Nornir includes ``SimpleInventory`` and the threaded, serial and asyncio runners.
Install the :doc:`plugins <../community/plugin_list>` you use to connect to
devices, run vendor-specific tasks or display results in the same environment.
For example, the tutorials use ``nornir_utils`` to print task results.

Run ``uv add nornir_utils`` in a uv project or ``python -m pip install nornir_utils``
in a pip environment.

See :doc:`../plugins/index` for how Nornir finds installed plugins.
