"""The program that runs a trial start beside the updater and never outlives it (ADR 0116)."""

GUARD = """
import os, shutil, signal, subprocess, sys, time
parent, scratch, command = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
os.dup2(1, 2)
asked, children = [], []
def forward(number, _frame):
    asked.append(number)
    for child in children:
        child.send_signal(number)
for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
    signal.signal(number, forward)
child, end = subprocess.Popen(command), None
children.append(child)
if asked:
    child.send_signal(asked[-1])
while child.poll() is None:
    if end is None and os.getppid() != parent:
        child.send_signal(signal.SIGINT)
        end = time.monotonic() + 15
    elif end is not None and time.monotonic() >= end:
        child.kill()
    time.sleep(0.25)
if end is not None:
    shutil.rmtree(scratch, ignore_errors=True)
code = child.returncode
if -code in (signal.SIGHUP, signal.SIGINT, signal.SIGKILL, signal.SIGTERM):
    if -code != signal.SIGKILL:
        signal.signal(-code, signal.SIG_DFL)
    os.kill(os.getpid(), -code)
sys.exit(code if code >= 0 else 128 - code)
"""
"""Runs a trial's command beside this process and ends as it did, but never outlives this process.

- **The updater is gone** (`kill -9`, a crash): it stops the trial and deletes its folders, which hold a copy of the
  configuration. Nobody else would: a trial may run for ten minutes.
- **SIGINT** stops the trial whatever this process inherited for that signal. One started by a background shell job or
  under `nohup` ignores it, and so would every child; the command gets the default back because this handles it.
- **One pipe** carries both outputs, so nothing the trial writes is ever in a file.
"""
