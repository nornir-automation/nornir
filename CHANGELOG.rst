Changelog
==========

Unreleased
----------

- ``Config.from_file()`` now treats empty, comment-only, and null-section YAML
  configuration files as empty dictionaries instead of raising
  ``AttributeError`` or ``TypeError``.

3.7.0 - December 23, 2026
-------------------------

You can keep your existing synchronous tasks, inventory and plugins.
``ThreadedRunner`` remains the default. The entries below cover changes
since 3.6.1, including the alpha and beta releases.

**Python support.** Nornir 3.7.0 supports Python 3.10 through 3.15. This is
the last release to support Python 3.10. The next release requires Python
3.11 or later (#1136).

Follow a run and control how long it takes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Use ``nr.stream()`` to follow a run as it happens. Call ``results()`` on the
  stream to read only the final result of each host. Tasks can report progress
  by yielding ``PartialResult`` objects. Processors can receive them through the
  optional ``task_instance_progress`` hook (#1086, #1113, #1115).
- Start a background run with ``nr.submit()`` on ``ThreadedRunner``. The handle
  lets you read results in completion order, check progress, request cancellation
  and get the usual ``AggregatedResult``. ``SerialRunner`` supports streaming only.
  The asyncio equivalents are ``astream()`` and ``asubmit()`` (#1086, #1113).
- Set ``per_host_timeout`` for each host and ``timeout`` for the whole run, in
  seconds, under ``runner.options`` or on the runner. Override them for one
  stream or background run with ``run_options``. Interrupted hosts report
  ``TaskCancelledError`` or ``TaskTimeoutError``, both subclasses of
  ``BaseException``. Timeout messages identify the applicable deadline even
  when a task has yet to start (#1086, #1142).
- Synchronous tasks respond to cancellation at ``task.checkpoint()``, at a
  ``yield`` or at a subtask boundary. A blocking call can continue past a
  deadline. Async tasks can be interrupted at an awaited call (#1086).

Check task results in your editor
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- A task annotated with ``Result[T]`` or a plain return type ``T`` gives
  ``AggregatedResult[T]`` from ``nr.run()`` and ``MultiResult[T]`` from
  ``task.run()``. This also works for async calls, streams and background runs.
  Check ``multi.failed`` before reading ``multi.result``. The type describes
  success even when the value contains error text (#1089, #1115, #1129).
- Annotate progress tasks with ``ResultWithProgress[T]`` or
  ``AsyncResultWithProgress[T]`` from ``nornir.core.task``. A synchronous
  generator can return the final ``Result``. An async generator must yield it
  or the final value is ``None``. Other generator annotations generally keep
  ``Any`` (#1135).
- Type checkers may flag new errors in existing code. Give a variable that
  holds results of different types the annotation ``AggregatedResult``.
  A bare ``Result`` means ``Result[Any]`` with type checkers that support
  type variable defaults (PEP 696). Older checkers may require the explicit
  type parameter in strict mode (#1129).

Run one action across vendors
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Define an ``Operation`` with a common input and output and register ordinary
  tasks for each platform and connection. ``nr.run_operation()`` selects the
  synchronous task for each host. ``nr.arun_operation()`` selects the async
  task. Both return streams. Use ``submit_operation()`` or
  ``asubmit_operation()`` for background runs. A missing implementation or
  an invalid output fails only the affected host (#1089, #1115).
- Set a default connection with ``core.operation_connection``. A connection's
  platform overrides the host's platform. Pass an input object, a mapping or
  a function that builds the input for each host. Use ``task.run_operation()``
  or ``task.arun_operation()`` to call another Operation on the same host
  (#1089, #1137).
- Register implementations with ``Operation.register()`` for static type
  checking, with ``OperationRegistry.register()`` or through package entry
  points. List available implementations with ``OperationRegistry.operations()``.
  The ``nornir.plugins.operation_tasks`` group accepts optional ``.sync`` and
  ``.async`` suffixes. When both kinds exist, specify ``kind`` on lookup.
  Removing a registration without a kind removes both (#1089, #1137, #1143).
- Operation errors identify the host, platform, connection and selected task
  when known. Use ``OperationUnsupportedInputError`` for an unsupported field
  and ``OperationDeviceRejectedError`` for a device rejection. Other exceptions
  can carry the same context in a traceback note on Python 3.11 and later.
  Input and output errors now name the expected input or the qualified task
  where applicable (#1137, #1142).

Use asyncio for tasks and inventory
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Choose ``AsyncioRunner`` and call ``await nr.arun()`` to run ``async def`` tasks
  on an existing event loop. Connection plugins can support synchronous calls,
  asyncio or both. A connection stays in the mode that opened it. Close it
  before switching modes to avoid ``ConnectionModeMismatchError``
  (#1085, #1111, #1119).
- Load inventory with ``await AInitNornir(...)``. Existing synchronous inventory
  plugins and transforms run in a worker thread. Async transforms run once per
  host in inventory order. Plugins can register through
  ``nornir.plugins.capability_inventory`` and
  ``nornir.plugins.async_transform_function`` (#1087, #1112, #1123).
- Concurrent ``aget_connection()`` calls for the same host and connection name
  share an in-progress open. Cancelling a waiting call no longer produces a
  spurious error log if the open fails (#1119, #1142).
- Async cleanup removes a connection from the host before closing it. A failed
  or cancelled close leaves the next request free to open a new connection.
  Synchronous close methods run in a worker thread during async cleanup (#1140).

For plugin authors
~~~~~~~~~~~~~~~~~~

- Existing synchronous contracts remain valid. To add streaming or progress
  support, implement the optional ``StreamingRunner``, ``AsyncStreamingRunner``
  or ``ProgressProcessor`` protocols (#1086, #1113).
- Register a connection plugin that supports sync, asyncio or both through
  ``nornir.plugins.capability_connections``. Use ``Host.connection_mode()``
  to check the mode of an open connection. Nornir checks both sets of methods
  on a dual-mode plugin before opening it asynchronously (#1085, #1140).
- Publish Operations in ``nornir.plugins.operations`` and their tasks in
  ``nornir.plugins.operation_tasks``. Nornir discovers them on first use
  or listing. An implementation that fails to load affects the hosts that
  need it (#1089, #1115).
- ``Registration.kind`` is an ``OperationKind`` enum member. Looking up a task
  without a kind raises ``OperationAmbiguousRegistrationError`` when both kinds
  are registered and neither has a recorded failure.
  ``OperationNotRegisteredError`` and ``OperationAlreadyRegisteredError``
  include the kind in the message and the ``kind`` attribute (#1143).
- ``OperationRegistry.register(..., replace=True)`` clears import failures from
  three-part Operation task entry points for the same Operation, platform and connection
  when discovery could not determine the kind (#1143).
- ``OperationRegistry.get()`` without a kind returns the sole registration when it has
  no recorded failure, even if discovery failed for the other kind (#1143).
- ``OperationRegistry.load()`` and ``OperationRegistry.operations()`` report failures
  for an Operation name before failures for individual tasks (#1143).
- ``OperationNotRegisteredError`` labels each available task with its execution kind
  (#1143).
- ``OperationError.operation`` accepts ``None`` so a task can leave the Operation
  name for Nornir to supply. Each host gets a copy of the exception with its
  own context when possible. Copying and pickling an ``OperationError`` preserve
  attributes and slots without calling the subclass constructor (#1137).

Other changes
~~~~~~~~~~~~~

- ``Nornir.run()`` and ``Task.run()`` raise ``AsyncTaskOnSyncRunError`` for
  async tasks. ``InitNornir`` raises ``TransformFunctionNotSyncError`` for async
  inventory transforms. Previously those functions could go unexecuted
  (#1085, #1087).
- A task that returns a generator now runs as a progress task. To return the
  generator itself as data, wrap it in a ``Result`` (#1086).
- ``Host.close_connections()`` tries every connection before raising the first
  error. Both synchronous and asynchronous cleanup log subsequent errors
  (#1111).
- The package includes three optional coding agent skills for writing tasks,
  choosing runners and selecting connection plugins. Install them with
  ``uvx library-skills`` (#1139).

3.6.1 - October 30, 2026
------------------------

- Removed unused legacy core helpers and validator methods (#1104).
- Deprecated ``nornir.core.helpers.jinja_helper`` rendering functions in favor of
  ``nornir_jinja2`` (#1077).
- Added Python 3.15 support (#1118).
- ``InitNornir`` now declares its configuration sections as explicit keyword
  arguments instead of ``**kwargs`` (#1083).

3.6.0 - August 2, 2026
----------------------

- Added Python 3.14 support and removed Python 3.9 support (#1010, #1012)
- Fixed pickling of ``Result`` objects (#995)
- Handle empty YAML inventory files gracefully (#1054)
- Removed ``setuptools`` from the runtime dependencies (#1018)
- Migrated project tooling from Poetry to uv
- Upgraded Ruff from 0.4.x to 0.15.x
- Documentation updates: plugin list added to the docs (#998), README converted
  to Markdown headings, ``CONTRIBUTING.rst`` aligned with the uv-based workflow
- Upgraded various dependencies

3.5.0 - January 8, 2025
-----------------------

- Added Python 3.13 support and removed Python 3.8 support
- Enhanced type hints throughout the codebase
- Replaced pkg_resources with importlib.metadata
- Fixed license name reference to correct METADATA issue
- Moved to Ruff for code formatting (replacing Black & isort)
- Documentation updates:
- Upgraded various dependencies:

3.4.1 - September 22, 2023
--------------------------

- Fix missing typing_extensions and mypy_extensions dependencies (#867) @ktbyers and @nemith

3.4.0 - October 31, 2023
------------------------

- Added plugins architecture image to plugins docs (#802) @dmulyalin
- Bump mistune from 0.8.4 to 2.0.3 (#813) @dependabot
- Fix wrongly return True when a comparison returns NotImplemented (#814) @ubaumann
- Bump nbconvert from 5.5.0 to 6.3.0 (#815) @dependabot
- Bump nbconvert from 6.3.0 to 6.5.1 (#817) @dependabot
- DockerFile Poetry Install Update (#820) @h4ndzdatm0ld
- Fix broken "Configuration" link (#828) @dgjustice
- Bump certifi from 2021.10.8 to 2022.12.7 (#831) @dependabot
- Bump jupyter-core from 4.9.2 to 4.11.2 (#832) @dependabot
- log number of hosts to run on correctly (#823) @txSangyj
- Upgrade poetry and readthedocs to use dependency groups (#835) @ktbyers
- Fix pylama breakage (pep8 reference no longer works) (#836) @ktbyers
- Bump requests from 2.28.2 to 2.31.0 (#844) @dependabot
- Bump cryptography from 39.0.1 to 41.0.3 (#853) @dependabot
- Make filter objects F, NOT_F, AND and OR comparable (#854) @ubaumann
- Update dependencies (#855) @ubaumann
- Update tasks.ipynb (#856) @lucasmarcel
- Bump version to 3.4.0 (#858) @ogenstad

3.3.0 - April 9, 2022
---------------------

- Create codeql-analysis.yml (#742) @dbarrosop
- fixed a typo (#767) @giorgiga
- Removing jinja2 leftover from configuration (#768) @ubaumann
- Deprecate py3.6 (#780) @ubaumann
- Bump paramiko from 2.9.2 to 2.10.1 (#792) @dependabot
- Bump notebook from 6.4.8 to 6.4.10 (#794) @dependabot
- bump version to 3.3.0 (#796) @dbarrosop

3.2.0 - November 16, 2021
-------------------------

- update gha snok/install-poetry (#736) @dbarrosop
- Update pygments because of vulnerabilities (#732) @ubaumann
- Replace pkg_resources with importlib (#731) @ubaumann
- Fix GitHub actions MacOS arch failure (#729) @ktbyers
- Minor doc error on NORNIR_RUNNER_OPTIONS environment variable (#725) @ktbyers
- Correct configuration order preference error (#728) @ktbyers
- Update task_results.ipynb (#715) @MajesticFalcon
- fixing domain name typo (#704) @marco-minervino
- update ruamel dependency (#694) @itdependsnetworks
- fixed stubs for mypy 0.900 (#696) @dbarrosop

3.1.1 - April 26, 2021
----------------------

- address UTF-8 error on windows (#654) @dbarrosop
- remove state property from Nornir class (#669) @brandomando
- Evaluate a host's group outside groups evaluation (#677) @bytinbit
- Nornir Filtering Deep Dive How To (#674) @writememe

3.1.0 - February 27, 2021
-------------------------

- F filter now supports `any` for non-list values #608 @dbarrosop
- Corrected spelling in processors.ipynb (#635) @jmcguir
- phase out discourse in favour of discussions (#622) @dbarrosop
- Create py.typed (#636) @Kircheneer
- improvements to data resolution (#623) @dbarrosop
- added method to ParentsGroup to add a group easily (#624) @kpeterson-sf
- For the Result object doc string there is a typo in the host description. (#618) @LongBeachHXC
- fixed window build hangs if using cached dependencies (#614) @dbarrosop
- Severity_level was override when task is flag as failed (#612) @FloLaco
- fix "GitHub Actions: Deprecating set-env and add-path commands" (#613) @dbarrosop
- Fix InitNornir example in docs/configuration/index.rst (#598) @ubaumann
- Docs logging fix and Pin Poetry (#600) @ktbyers
- Fix nornir_nos filter in inventory tutorial (#596) @ubaumann
- Fix linking problems in tutorial Inventory.ipynb (#589) @kimdoanh89
- added information about plugins to the README (#587) @dbarrosop

3.0.0 - September 4, 2020
-------------------------

First nornir 3 release, see `upgrading notes <https://nornir.readthedocs.io/en/3.0.0/upgrading/2_to_3.html>`_ for details
