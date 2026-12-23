Plugins
=======

Nornir includes an inventory plugin and three runners. See the
:doc:`community plugin list <../community/plugin_list>` for additional plugins.

.. toctree::
   :maxdepth: 1

   execution_model

.. image:: ../_images/Nornir3_Plugins_v0.jpg
   
Registering plugins
-------------------

Starting with nornir3 some plugins need to be registered in order to be used. In particular:

* inventory plugins
* transform functions
* connection plugins
* runners

To do so you can use `entry points <https://setuptools.readthedocs.io/en/latest/setuptools.html#dynamic-discovery-of-services-and-plugins>`_ or programmatically.

Using entrypoints in your ``setup.py``::

    setup(
        # ...
        entry_points={
          "PATH": "NAME = path.to:Plugin",
        }
    )

In your pyproject.toml, if using a standards-based build tool like ``uv`` (recommended)::

    [project.entry-points."PATH"]
    NAME = "path.to:Plugin"

Or, if using ``poetry``::

    [tool.poetry.plugins."PATH"]
    "NAME" = "path.to:Plugin"

Where PATH is:

* ``nornir.plugins.inventory`` - for inventory plugins
* ``nornir.plugins.capability_inventory`` - for capability-aware inventory plugins
* ``nornir.plugins.transform_function`` - for transform functions
* ``nornir.plugins.async_transform_function`` - for transform functions defined with
  ``async def``
* ``nornir.plugins.runners`` - for runners
* ``nornir.plugins.connections`` - for legacy synchronous connection plugins
* ``nornir.plugins.capability_connections`` - for capability-aware connection plugins
* ``nornir.plugins.operations`` - for Operation classes
* ``nornir.plugins.operation_tasks`` - for the tasks that implement an Operation

The two Operation groups have their own naming rules, described under `Operations`_.

Where NAME is the way you want to refer to it later on and ``path.to:Plugin`` the import path. For instance::

    [project.entry-points."nornir.plugins.inventory"]
    inventory-name = "path.to:InventoryPlugin"


To do it programmatically import the correct plugin register and use the ``register`` method. For instance::

    from nornir.core.plugins.inventory import InventoryPluginRegister

    from path.to import InventoryPlugin


    InventoryPluginRegister.register("inventory-name", InventoryPlugin)

Connections
-----------

A connection plugin allows Nornir to manage connections with devices. There are two
connection plugin registries:

* ``ConnectionPluginRegister`` and the ``nornir.plugins.connections`` entry-point
  group retain the existing synchronous connection plugin contract. Plugins registered
  here are treated as synchronous, including plugins that happen to expose additional
  asynchronous methods.
* ``CapabilityConnectionPluginRegister`` and the
  ``nornir.plugins.capability_connections`` entry-point group use the
  ``CapabilityConnectionPlugin`` contract. A plugin reports ``sync``, ``asyncio``, or
  both from ``get_capabilities()`` and implements the operations for each declared mode.
  Register a capability-aware plugin once, even when it supports both modes.

Nornir consults both registries when resolving a connection. A connection name must be
unique across them; duplicate names are rejected as ambiguous rather than selected by
execution mode. Existing plugins and their registration remain compatible without
changes. For the complete contract and examples, see
:doc:`../howto/writing_capability_connection_plugins`.

Inventory
---------

An inventory plugin is a nornir plugin that allows nornir to create an Inventory object from an external source

There are two inventory plugin registries. ``InventoryPluginRegister`` and the
``nornir.plugins.inventory`` entry-point group retain the existing synchronous contract.
``CapabilityInventoryPluginRegister`` and the ``nornir.plugins.capability_inventory``
entry-point group are for plugins that declare whether they load synchronously,
asynchronously, or both. See :doc:`../howto/writing_capability_inventory_plugins`.

The legacy inventory, transform function, runner and connection registers share one
dictionary of names. Calling ``deregister_all()`` on one of them gives that register a
new, empty dictionary of its own: the other registers keep their plugins, and that
register no longer shares names with them. The capability-aware registers each have
their own dictionary.

The built-in :doc:`SimpleInventory plugin <../api/nornir/plugins/inventory/simple>`
reads hosts, groups and defaults from YAML files.

Transform functions
-------------------

A transform function is a plugin that manipulates the inventory independently from the inventory plugin used. Useful to extend data using the environment, a secret store or similar.

During inventory initialization, the transform function will be called in a for loop for each host. The transform function takes a host object as the first parameter and additional keyword arguments as specified in the `config.inventory.transform_function_options` dictionary.

A transform function defined with ``async def`` is registered in
``AsyncTransformFunctionRegister`` or the ``nornir.plugins.async_transform_function``
entry-point group, and runs with ``await AInitNornir(...)``. See
:doc:`../howto/writing_capability_inventory_plugins`.

Runners
-------

A runner is a plugin that dictates how to execute tasks over hosts. Nornir includes
serial, threaded, and asyncio execution. The threaded runner remains the default;
selecting the asyncio runner is explicit. See :doc:`execution_model` and the executed
:doc:`../howto/asyncio_runner` notebook for usage.

See the :doc:`runner API reference <../api/nornir/plugins/runners/__init__>`
for constructor options and methods.

Operations
----------

An Operation is an action defined once, with a typed input and a typed output, and
implemented, for each platform and connection, by a synchronous task, an asynchronous
task, or one of each. See the executed
:doc:`../howto/operations` notebook for usage. A package publishes Operations and their
tasks through two entry-point groups:

* ``nornir.plugins.operations`` publishes Operation classes. The entry-point name is the
  name of the Operation, and the value is the class. The ``name`` attribute of the class
  must be equal to the entry-point name.
* ``nornir.plugins.operation_tasks`` publishes tasks. The entry-point name is
  ``<operation>.<platform>.<connection>`` or
  ``<operation>.<platform>.<connection>.<kind>``, where the kind is ``sync`` or
  ``async``. No part can be empty, so the name of an Operation, a platform or a
  connection cannot contain a dot. Without a kind, Nornir infers it from the task. With a
  kind, the task must be of that kind.

For instance::

    [project.entry-points."nornir.plugins.operations"]
    get_config = "my_package.operations:GetConfig"

    [project.entry-points."nornir.plugins.operation_tasks"]
    "get_config.ios.napalm" = "my_package.operations:ios_get_config"
    "get_config.eos.napalm.sync" = "my_package.operations:eos_get_config"
    "get_config.eos.napalm.async" = "my_package.operations:aeos_get_config"

When wrapping an asynchronous task, define the wrapper with ``async def`` so Nornir
can detect its kind. A wrapper around a coroutine task awaits the original callable.

.. code-block:: python

    async def aeos_get_config(task: Task, params: GetConfigInput) -> GetConfigOutput:
        return await fetch_eos_config(task, params)

Nornir loads both groups the first time an Operation is run or listed. An entry point
cannot replace a task that is already registered for the same Operation, platform,
connection and kind: the conflict is reported as ``OperationAlreadyRegisteredError`` on
the hosts that select a task of that kind. An entry point that breaks one of the naming rules is
reported as ``OperationEntryPointError`` when the Operation it names is run. Call
``OperationRegistry.register(..., replace=True)`` to replace the task of the same kind.
This also clears an import failure from a three-part declaration for the same Operation,
platform and connection if discovery could not determine the kind. A three-part
declaration can still supply a task of the other kind if it loads successfully.

``OperationRegistry.get()`` without a kind returns the sole registration if it has no
recorded failure, even if discovery failed for the other kind. To inspect that failure,
look up the failed kind explicitly or call ``OperationRegistry.load()`` to check the
entire registry.

Processors
----------

A processor is a plugin that taps into certain events and allows the user to execute arbitrary code on those events.

Processor hooks are synchronous in every execution mode. During an asyncio run, a
processor hook executes on the caller's event-loop thread and blocks other work until it
returns. Asynchronous processor support is tracked in `issue #1090
<https://github.com/nornir-automation/nornir/issues/1090>`_.
