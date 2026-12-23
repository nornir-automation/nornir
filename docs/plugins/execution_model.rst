Execution Model
===============

Nornir delegates host concurrency to its configured runner. It includes three execution
modes:

* ``ThreadedRunner`` is the default. :obj:`nornir.core.Nornir.run` executes synchronous
  tasks in a thread pool, with at most ``num_workers`` hosts in flight. The default is
  20 workers; setting it to 1 serializes host execution while retaining the thread-pool
  runner.
* ``SerialRunner`` executes synchronous tasks for one host at a time in the caller's
  thread. This is useful for troubleshooting, stepping through tasks, or accessing a
  resource that must not be used concurrently.
* ``AsyncioRunner`` is opt-in. :obj:`nornir.core.Nornir.arun` executes native
  ``async def`` tasks on the caller's event loop, with at most ``num_workers`` hosts in
  flight. It does not create a thread per host. See the executed
  :doc:`../howto/asyncio_runner` notebook for a complete example.

Execution entry points are explicit. ``run()`` accepts synchronous tasks and ``arun()``
accepts coroutine tasks. Passing a coroutine task to ``run()`` is rejected with
``AsyncTaskOnSyncRunError`` instead of storing an un-awaited coroutine as a successful
result. Conversely, ``arun()`` rejects synchronous tasks, and requires a runner with an
asynchronous ``arun`` capability. Select the asyncio runner before using asynchronous
entry points.

Below you can see a simple diagram illustrating how this works:

.. image:: _static/execution_model_1.png

Tasks can run other tasks. Nested tasks execute in order for that host while other hosts
continue concurrently. A synchronous parent uses ``Task.run`` for synchronous subtasks.
An asynchronous parent uses ``await Task.arun`` for coroutine subtasks, but may still use
``Task.run`` for short synchronous subtasks. Synchronous subtasks run inline and block the
event loop until they return.

.. image:: _static/execution_model_2.png

This lets a workflow enforce dependencies without giving up concurrency between hosts.
For instance, it could:

1. Configure everything in parallel
2. Run some verification tests
3. Enable services

Processors receive the same lifecycle events in synchronous and asynchronous runs, but
processor hooks are synchronous. In an asyncio run they execute on the caller's event
loop and block all other tasks until the hook returns. Native asynchronous processor
hooks are outside the current execution contract and are tracked in `issue #1090
<https://github.com/nornir-automation/nornir/issues/1090>`_.

Errors and cancellation behave the same way in both runners. An exception raised by
the task itself is recorded as that host's failed result. An exception that escapes a
host outside the task, for example from a processor hook, lets every other host finish
and is then raised to the caller; neither runner interrupts a host partway through its
work because of another host's error. Two things interrupt the hosts still running: a
deadline set on the runner, described below, and a cancellation of ``arun()`` by the
caller. When the caller cancels ``arun()``, the asyncio runner cancels the hosts, waits
for their cleanup, and then propagates the cancellation without recording any result. A
``CancelledError`` that a task raises itself, for instance after cancelling a helper it
started, fails only that host; on Python 3.10 this distinction is made per host rather
than per subtask.

Connection execution capabilities are independent of runner selection. Legacy plugins
registered in ``ConnectionPluginRegister`` are synchronous only. Plugins registered in
``CapabilityConnectionPluginRegister`` declare ``sync``, ``asyncio``, or both and use
the matching host connection entry points. See
:doc:`../howto/writing_capability_connection_plugins` for registration and lifecycle
details.

Streaming, cancellation and deadlines
-------------------------------------

Besides ``run()`` and ``arun()``, a run can be started in the background or consumed
live, cancelled, and given deadlines. See the executed
:doc:`../howto/long_running_tasks` notebook for examples.

* :obj:`nornir.core.Nornir.submit` (``asubmit`` on ``AsyncioRunner``) starts the run in
  the background and returns a handle. The handle yields each host's final result in
  completion order (``results()``), every event as it happens (``events()``), the
  latest progress of each host (``progress()``), cancels the run (``cancel()``), and
  returns the usual ``AggregatedResult`` (``result()``).
* :obj:`nornir.core.Nornir.stream` (``astream``) yields the events of the run as they
  happen. Leaving the loop early cancels the run; a ``with`` (``async with``) block makes
  that guarantee on every Python implementation.
* A task reports progress by yielding :obj:`nornir.core.task.PartialResult` objects. Its
  ``return`` value is its final result; it may also end by yielding its final ``Result``.
  An async generator cannot return a value, so an ``async def`` progress task always
  ends by yielding its final ``Result``. Nornir recognizes a progress task by the
  generator that the call returns, so a task that returns a generator made by another
  function also runs as a progress task. To return a generator as data, wrap it in a
  ``Result``. Annotate the task
  with :obj:`~nornir.core.task.ResultWithProgress` ``[T]``, or
  :obj:`~nornir.core.task.AsyncResultWithProgress` ``[T]`` for an ``async def`` task, so
  that type checkers type its results as ``T``.
* Deadlines are set on the runner, with ``per_host_timeout`` and ``timeout`` (also under
  ``runner.options`` in the configuration file), or for one run with the ``run_options``
  argument of ``submit``, ``stream``, ``asubmit`` and ``astream``. ``run()`` and
  ``arun()`` keep their signatures, so these names never collide with task arguments.

Every selected host ends with exactly one final result. A host that was cancelled or
passed a deadline carries ``TaskCancelledError`` or ``TaskTimeoutError``, which subclass
``BaseException`` so that ``except Exception`` in a task does not stop them. Their
``started`` field is ``False`` for a host that never started. Processors receive
``task_instance_started`` and ``task_instance_completed`` for every host, including hosts
that never started, and those hosts are added to ``failed_hosts`` like any failed host.

An interruption that reaches a subtask is recorded in the results of the subtask, and
``subtask_instance_completed`` fires for it unless the run has already recorded the host.
On ``ThreadedRunner`` and ``AsyncioRunner``, a deadline records the host before the
interruption reaches the subtask, so a processor can receive ``subtask_instance_started``
with no matching ``subtask_instance_completed``. The error is then raised in the parent task
as ``TaskCancelledError`` or ``TaskTimeoutError``, not wrapped in ``NornirSubTaskError``.
A parent task that catches the error continues, and the host is still recorded as
interrupted.

A stream, or a loop over ``results()`` or ``events()``, ends only after the run is
finalized: ``failed_hosts`` is updated, ``task_completed`` has fired (unless
``raise_on_error`` applies, see below) and the handle's ``done`` is ``True``. A run
started with ``submit`` or ``asubmit`` is finalized in the same way when its handle is
never read. ``astream`` starts the run when it is called, not at the first iteration, so
a stream that is never iterated still runs.

Each call to ``events()`` gets its own queue, with no size limit. A consumer that stops
reading without leaving the loop makes that queue grow for as long as the run produces
events. The handle keeps only the latest partial result of each host for ``progress()``.

What each runner supports:

.. list-table::
   :header-rows: 1

   * - Runner
     - Cancellation depth
     - ``submit``
     - ``stream``
     - ``asubmit`` / ``astream``
   * - ``SerialRunner``
     - ``checkpoint``
     - not supported
     - on the caller's thread
     - not supported
   * - ``ThreadedRunner``
     - ``checkpoint``
     - background thread
     - background thread
     - not supported
   * - ``AsyncioRunner``
     - ``immediate``
     - not supported
     - not supported
     - on the event loop

``checkpoint`` depth means that cancellation and deadlines are delivered at the task's
next checkpoint: a call to ``task.checkpoint()``, a ``yield`` of a progress task, the
start of a subtask, or the return of a subtask. ``immediate`` depth means that the host
is interrupted at the call it is awaiting. On ``ThreadedRunner``, a thread blocked inside
one long call cannot be interrupted from outside: when its deadline passes, the run
records the host as timed out and returns on time, but the thread keeps its worker slot
until the call returns. After a ``cancel()`` with no deadline set, such a host is
recorded only when its call returns and the task reaches a checkpoint. A task that
returns without reaching a checkpoint keeps its own result. Tasks built on blocking
libraries should call ``task.checkpoint()`` between commands.

``ThreadedRunner`` starts ``submit`` and ``stream`` runs on a thread named
``nornir-run-<id>``. It is not a daemon thread, so the Python process waits for the run
to finish before it exits. Cancel the run to end it early.

A ``KeyboardInterrupt`` (Ctrl-C) during ``run()`` on ``ThreadedRunner`` is raised in the
caller and no result is returned. The hosts already running continue, and the queued
hosts still run on the worker threads. To stop a run from the keyboard, use ``stream``
or ``submit`` and cancel the run.

``SerialRunner`` runs every task on the caller's thread, so a debugger breakpoint in a
task works. It differs from ``ThreadedRunner`` in four ways:

* ``submit`` raises ``RunnerCapabilityError``: there is no background thread. Use
  ``stream`` instead; the same loop works on both runners.
* A host blocked in a call delays the caller until the call returns, even past its
  deadline. The host is recorded as timed out only if its task reaches a checkpoint
  after the deadline. A task that returns without reaching one keeps its own result.
* The next host starts only when the loop asks for the next event, so a ``break`` stops
  the run before another host starts.
* Progress reported by a subtask reaches the stream at the task's next ``yield`` or when
  the host finishes. Processors receive it at once.

Processor hooks run on these threads in a run started with ``submit`` or ``stream``:

.. list-table::
   :header-rows: 1

   * - Hook
     - ``ThreadedRunner``
     - ``SerialRunner``
     - ``AsyncioRunner``
   * - ``task_started``
     - the caller of the entry point
     - the caller
     - the event loop
   * - per-host hooks and ``task_instance_progress``
     - the worker thread running the host
     - the caller
     - the event loop
   * - per-host hooks of a host recorded without running
     - the thread that recorded it: the run's coordinator, or the caller of ``cancel()``
     - the caller
     - the event loop, or the caller of ``cancel()``
   * - ``task_completed``
     - the run's background thread
     - the caller
     - the event loop

A run's events reach the stream only after the processors have handled them. With
``raise_on_error``, the error is raised by ``result()`` and, as with ``run()``,
``task_completed`` does not fire for that run.

Writing a runner that supports these entry points
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A runner supports ``submit`` and ``stream`` by also implementing
:obj:`nornir.core.plugins.runners.StreamingRunner`, and ``asubmit`` and ``astream`` by
implementing :obj:`nornir.core.plugins.runners.AsyncStreamingRunner`. Both are optional
protocols next to ``RunnerPlugin`` and ``AsyncRunnerPlugin``, which do not change; a
runner that implements neither keeps working with ``run()`` and raises
``RunnerCapabilityError`` on the new entry points.

Nornir checks the protocols by structure. A runner supports ``submit`` and ``stream``
only if it has all of these attributes, and otherwise raises ``RunnerCapabilityError``:

* a callable ``execute``;
* ``cancellation_depth`` set to ``"checkpoint"`` or ``"immediate"``;
* a boolean ``supports_background``;
* ``run_options`` holding a :obj:`nornir.core.run.RunOptions` instance.

For ``asubmit`` and ``astream``, ``aexecute`` must be defined with ``async def``, and
``cancellation_depth`` and ``run_options`` follow the same rules.

The core passes a :obj:`nornir.core.run.RunContext` to ``execute`` or ``aexecute``. The
run context records each host exactly once, fires the processor events of hosts that are
recorded without running, applies the deadlines and delivers the events. The runner
decides when each host starts:

* call ``run.start_host(task.copy(), host)`` (or ``await run.astart_host(...)``) for each
  host; it returns at once if the host was already recorded;
* register ``run.add_cancel_callback`` to stop scheduling hosts, and, for an
  ``immediate`` runner, to interrupt the running ones (``run.running_hosts()``);
* when ``run.options.has_deadlines``, call ``run.expire()`` when
  ``run.seconds_to_next_deadline()`` has elapsed; ``run.add_change_callback`` wakes a
  coordinator when a host starts or is recorded;
* return when ``run.finished`` is true.

The run context applies these rules, so a runner does not implement them:

* The first record of a host wins. A result that arrives for a host already recorded,
  for example from a thread that was blocked past its deadline, is dropped and logged
  at debug level.
* A host already recorded produces no further subtask event or partial result.
* An error that the runner raises ends every stream and ``results()`` loop, and
  ``result()`` raises it.
* A call to ``submit``, ``stream``, ``asubmit`` or ``astream`` that is rejected, with
  ``RunnerCapabilityError`` or a sync/async mismatch error, fires no processor event.

Both protocols include ``run_options``, a :obj:`nornir.core.run.RunOptions` holding the
runner's default deadlines (empty if it has none); per-run options override it field by
field. ``run.options.has_deadlines`` and ``run.seconds_to_next_deadline()`` tell a
coordinator whether, and how long, to wait before calling ``run.expire()``.

Operations
----------

:obj:`nornir.core.Nornir.run_operation` and the other Operation entry points follow the
rules of ``stream``, ``submit``, ``astream`` and ``asubmit`` above. See the executed
:doc:`../howto/operations` notebook for examples. Two rules are specific to Operations:

* Nornir selects the task of each host when the host starts, by the kind of the entry
  point: the synchronous task for ``run_operation`` and ``submit_operation``, the
  ``async def`` task for ``arun_operation`` and ``asubmit_operation``. When only a task
  of the other kind is registered, that host alone fails, with
  ``AsyncTaskOnSyncRunError`` or ``SyncTaskOnAsyncRunError``. Nornir does not adapt a
  task to the runner.
* The task is selected before ``task_instance_started`` fires. In every processor hook
  of the host, ``task.name`` is the name of the Operation unless the call gave another
  name. For a host whose task was selected, ``task.task`` is the selected task and
  ``task.params`` is ``{"params": input}``, where ``input`` is the input of the host. A
  host that never starts, or whose selection fails, has no selected task: its hooks
  receive a placeholder as ``task.task`` and an empty ``task.params``.
