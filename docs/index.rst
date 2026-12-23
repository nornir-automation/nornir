Nornir documentation
====================

.. image:: _static/logo/nornir_logo_02.jpg
   :height: 500px
   :width: 500px

Nornir is a Python framework for network automation. You define tasks as Python
functions, select hosts from your inventory and run the tasks across those hosts.
You can use your usual Python tools to test and debug each task.

**Coming back to Nornir?** See :doc:`upgrading/3_7` for what changed, what to
check in your scripts and how to follow a run as each host finishes.

Find a guide
============

- Start with the :doc:`tutorial <tutorial/index>` to load an inventory and run your first task.
- Follow the :doc:`how-to guides <howto/index>` for examples of specific workflows.
- Look up :doc:`Python classes and functions <api/index>` or :doc:`configuration settings <configuration/index>`.
- Find :doc:`community plugins <community/plugin_list>` for the devices and services you use.

Read device facts and interfaces
=================================

This example uses the ``nornir_napalm`` and ``nornir_utils`` plugins and an
existing inventory configured in ``nornir.yaml``.

.. code-block:: python

    from nornir import InitNornir
    from nornir_napalm.plugins.tasks import napalm_get
    from nornir_utils.plugins.functions import print_result

    with InitNornir(config_file="nornir.yaml", dry_run=True) as nr:
        results = nr.run(task=napalm_get, getters=["facts", "interfaces"])
        print_result(results)


Contents
========

.. toctree::
   :maxdepth: 1

   Home <self>
   tutorial/index
   Howto <howto/index>
   configuration/index
   plugins/index
   Upgrading <upgrading/index>
   Contribute <contributing/index>
   Changelog <changelog/index>
   api/index
   community/plugin_list

Indices and tables

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
