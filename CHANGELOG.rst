Changelog
==========

Unreleased
----------

- Operations can register one synchronous and one asynchronous task for the same
  platform and connection. Runs select the task by execution mode. Package entry
  points can declare the mode with a ``.sync`` or ``.async`` suffix.
  ``Registration.kind`` is now an ``OperationKind`` enum member. Registry lookup and
  removal accept a ``kind`` filter. Lookup without a filter raises
  ``OperationAmbiguousRegistrationError`` when both kinds are registered.
  ``OperationNotRegisteredError`` and ``OperationAlreadyRegisteredError`` name the kind
  in their message and in a new ``kind`` attribute (#1089)

- ``OperationRegistry.register(..., replace=True)`` clears import failures from
  three-part Operation task entry points for the same Operation, platform and connection
  when discovery could not determine the kind (#1143).
- ``OperationRegistry.get()`` without a kind returns the sole registration when it has
  no recorded failure, even if discovery failed for the other kind (#1143).
- ``OperationRegistry.load()`` and ``OperationRegistry.operations()`` report failures
  for an Operation name before failures for individual tasks (#1143).
- ``OperationNotRegisteredError`` labels each available task with its execution kind
  (#1143).

- Fixed, relative to 3.7.0b1 (#1142):

  - ``OperationOutputError.task_name`` holds the module and the qualified name of the
    task, as on every other ``OperationError``. It held the name of the task without
    the module. The message of the error is unchanged.
  - The message of ``TaskTimeoutError`` names the per-host timeout for a host whose
    per-host deadline passed before its task began. It named the run timeout.
  - The ``OperationInputError`` raised by ``Task.run_operation`` and
    ``Task.arun_operation`` for an input of the wrong type no longer offers a callable,
    which these methods do not accept. The same applies when a ``params`` callable
    returns a value of the wrong type.
  - ``Host.aget_connection`` no longer makes Python 3.14 log "exception in shielded
    future" when a call that waits for a connection to open is cancelled and the open
    then fails.
- Changed how asynchronous cleanup closes connections, relative to 3.7.0b1 (#1140):

  - ``Host.aclose_connection`` removes a connection from the host before it closes it,
    as ``Host.close_connection`` does. A connection whose close fails or is cancelled
    is no longer kept for a retry: the next ``get_connection`` or ``aget_connection``
    opens a new connection.
  - A synchronous ``close``, for a legacy plugin or a connection opened in sync mode,
    runs in a worker thread during asynchronous cleanup and no longer blocks the event
    loop. That thread is usually not the one that ran ``open``.
  - ``Host.aopen_connection`` checks the synchronous methods of a plugin that declares
    both modes before it calls ``aopen``, not after.
- Operations, after the first catalog of Operations was written outside the core (#1137):

  - ``Operation.register(platform=..., connection=..., task=...)`` registers a task from
    the Operation class, for example ``GetConfig.register(...)``. A type checker compares
    the task with the models of the Operation: the task must accept the input model as
    ``params`` and return the output model or a ``Result`` that holds it.
    ``OperationRegistry.register`` is unchanged.
  - ``Task.run_operation`` and ``Task.arun_operation`` run an Operation from within a
    task, for the host of the task. The connection defaults to the one of the Operation
    that runs, then to ``core.operation_connection``. One task can then implement an
    Operation for every platform from the Operations of its steps.
  - Added ``OperationUnsupportedInputError(field, reason)`` and
    ``OperationDeviceRejectedError(device_output)`` to ``nornir.core.exceptions``, for a
    task that cannot do what an input field asks, and for a device that rejects the
    action.
  - A task can raise an ``OperationError`` with ``None`` as the name of the Operation:
    Nornir sets the name of the Operation that runs. ``OperationError.operation`` is
    therefore typed ``str | None``, which a type checker can report in code that passed
    with 3.7.0b1.
  - Nornir adds context to exceptions raised by an Operation task or returned in its
    failed result. It copies the exception so each host gets its own context. If a
    custom exception cannot be copied or annotated, its original failure is recorded.
    An ``OperationError`` has the attributes ``host_name``, ``platform``,
    ``connection`` and ``task_name``; ``task_name`` is the module and the qualified name
    of the task selected for the host. Each one is ``None`` when it is not known. The
    message of ``OperationUnsupportedInputError`` and of ``OperationDeviceRejectedError``
    contains the host, the platform and the task. An error of another class gets a note
    with the same information, printed below its traceback by Python 3.11 and later.
  - Copy and pickle restore the instance dictionary and slots of an
    ``OperationError`` without calling its subclass constructor. The stored values
    must support the requested operation.
- Python 3.10 reached end of life in October 2026. This is the last release of Nornir that
  supports Python 3.10; the next release requires Python 3.11 or later (#1136)
- Added ``ResultWithProgress[T]`` and ``AsyncResultWithProgress[T]`` to
  ``nornir.core.task``: return annotations for tasks that report progress. They stand for
  ``Generator[PartialResult, None, Result[T]]`` and
  ``AsyncGenerator[PartialResult | Result[T], None]``. ``Nornir.run``, ``arun``,
  ``stream``, ``submit``, ``astream``, ``asubmit``, ``Task.run`` and ``Task.arun`` type
  the result of such a task as ``T``, for type checkers only. This also applies to a task
  annotated with the ``Generator`` type that ``ResultWithProgress[T]`` stands for, which
  was typed as ``Any`` in 3.7.0b1, so type checkers can report errors in code that passed
  before. Other generator tasks keep ``Any``, because they can end by yielding a
  ``Result`` of any type. Type checkers do not check that an ``async def`` task yields its
  final ``Result``: a task that ends without one records ``None`` as its result (#1135)
- The ``nornir`` package now includes agent skills for coding agents, in
  ``nornir/.agents/skills/``: ``nornir-writing-tasks``, ``nornir-sync-and-async`` and
  ``nornir-choosing-connection-plugins``. Install them with ``uvx library-skills``. See
  "Installing the Nornir agent skills" in the how-to guides (#1139).

3.7.0b1 - November 25, 2026
---------------------------

- Added Operations: an action defined once with a typed input and a typed output, and
  implemented by plain tasks for each platform and connection. Define one by subclassing
  ``Operation[In, Out]`` and setting ``name``; register implementations with
  ``OperationRegistry.register`` or through the ``nornir.plugins.operations`` and
  ``nornir.plugins.operation_tasks`` entry-point groups, which are loaded the first time
  an Operation is run or listed. A package that cannot be loaded affects only the hosts
  of the platforms it implements, and two classes with the same name affect only that
  Operation; the error is raised when it is run. ``Nornir.run_operation``, ``submit_operation``, ``arun_operation`` and
  ``asubmit_operation`` run an Operation across the inventory: each host runs the task
  registered for the platform of the connection (the ``platform`` of the connection in
  ``connection_options``, or the host's platform), its result holds an instance of the
  output model, and a host with no registered task or an output of the wrong type fails
  on its own. ``params`` accepts an input, a mapping of its fields, or a function that
  builds the input of each host, which may be an ``async def`` on the asynchronous entry
  points. The new ``core.operation_connection`` setting gives the default connection.
  ``OperationRegistry.operations()`` lists the known Operations, their implementations and
  where each was registered from (#1089)
- ``Result``, ``RunStream``, ``RunHandle``, ``AsyncRunStream`` and ``AsyncRunHandle``
  are now generic in the type of ``result``, for type checkers only. A bare ``Result``
  still means ``Result[Any]``, so existing annotations keep passing strict type checks
  with a type checker that supports type variable defaults (PEP 696). Older type checkers
  in strict mode report a bare ``Result`` as missing its type parameter.
  ``RunStream`` and ``AsyncRunStream`` gained ``results()``, which yields only the final
  result of each host (#1089)
- The result of a plain task is now typed from the task's return annotation, for type
  checkers only. ``Nornir.run``, ``arun``, ``stream``, ``submit``, ``astream``,
  ``asubmit``, ``Task.run`` and ``Task.arun`` return ``AggregatedResult[T]``,
  ``MultiResult[T]`` or a run object typed with ``T``, where ``T`` is the type in
  ``Result[T]`` or the plain type the task returns. ``AggregatedResult`` and
  ``MultiResult`` are now generic, and ``MultiResult.result`` is typed. A task annotated
  ``Result[T] | None`` gives ``T | None``. Tasks annotated with a bare ``Result`` and
  generator tasks, annotated with ``Generator`` or ``Iterator`` or their asynchronous
  versions, keep ``Any``. mypy and ty also keep ``Any`` for a task without a return
  annotation, while Pyright types its result from the return type it works out from the
  body of the task. Nothing changes at runtime, but type checkers can report errors in code
  that passed before: a variable that holds runs of tasks with different return types
  needs the annotation ``AggregatedResult``, and the result of a failed host, which holds
  the error text, is typed as if the task succeeded. mypy 2.x is recommended (#1129)
- Added opt-in entry points for long-running work: ``Nornir.submit`` and
  ``Nornir.asubmit`` start a run in the background and return a handle that yields each
  host's final result as it finishes, reports progress, cancels the run and returns the
  usual ``AggregatedResult``; ``Nornir.stream`` and ``Nornir.astream`` yield the
  events of a run as they happen. Runs can be cancelled, and runners accept a per-host
  deadline (``per_host_timeout``) and a run deadline (``timeout``), also under
  ``runner.options`` or per run with ``run_options``. Every host ends with one final
  result; cancelled and timed-out hosts carry ``TaskCancelledError`` or
  ``TaskTimeoutError``, which subclass ``BaseException``. Cancellation is delivered at
  ``Task.checkpoint()``, at each ``yield`` and at the start of each subtask on
  ``SerialRunner`` and ``ThreadedRunner``, and at the awaited call on ``AsyncioRunner``.
  Tasks report progress by yielding ``PartialResult`` objects, which processors receive
  through the optional ``task_instance_progress`` hook. New optional protocols
  ``StreamingRunner``, ``AsyncStreamingRunner`` and ``ProgressProcessor`` sit next to
  the existing contracts, which are unchanged (#1086)
- A task that contains ``yield`` now runs as a progress-reporting task. Previously its
  body never ran: its generator object was stored as the result and the host was
  reported as successful (#1086)
- Added ``AInitNornir``, the asynchronous counterpart of ``InitNornir``, for applications
  that already run an event loop: ``nr = await AInitNornir(...)`` takes the same
  arguments and returns the same ``Nornir`` object without blocking the loop. Existing
  inventory plugins and synchronous transform functions run in a worker thread. Added a
  capability-aware inventory plugin contract and registry
  (``nornir.plugins.capability_inventory``) for plugins that load synchronously,
  asynchronously, or both, and async transform functions
  (``nornir.plugins.async_transform_function``), which ``AInitNornir`` awaits once per
  host in inventory order. A plugin can keep its ``nornir.plugins.inventory`` entry
  point under the same name and class for older Nornir releases. Only the entry points
  named in the configuration are loaded from the two new groups (#1087, #1123)
- ``InitNornir`` now raises ``TransformFunctionNotSyncError`` for a transform function
  defined with ``async def``, before the inventory is loaded. Previously the transform
  was never run and the hosts were left unchanged, with only a "coroutine was never
  awaited" warning (#1087)
- Added opt-in native asyncio task dispatch through ``AsyncioRunner`` and ``Nornir.arun``,
  a capability-aware connection plugin contract and registry for synchronous, asyncio,
  and dual-mode plugins, and asynchronous connection cleanup. A connection is bound to
  the mode that opened it, reported by ``Host.connection_mode``; using it from the other
  mode raises ``ConnectionModeMismatchError``. Existing synchronous
  runners and legacy connection plugins remain compatible, with ``ThreadedRunner`` still
  the default. The synchronous ``Nornir.run`` and ``Task.run`` entry points now reject
  coroutine tasks with ``AsyncTaskOnSyncRunError`` instead of treating an un-awaited
  coroutine as a successful result. An error escaping one host, such as a processor
  raising, lets the other hosts finish before it is raised, as with ``ThreadedRunner``,
  and a ``CancelledError`` raised inside a task fails only that host. Concurrent
  ``aget_connection`` calls for a name that is still opening share that open. The
  connection errors also derive from ``ConnectionException`` (#1085, #1111, #1119)
- ``Host.close_connections`` now attempts every connection and raises the first error
  after the last attempt, instead of stopping at the first connection it cannot close.
  ``Host.close_connections`` and ``Host.aclose_connections`` log every later error at
  ``ERROR`` level, so no failure is lost (#1111)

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
