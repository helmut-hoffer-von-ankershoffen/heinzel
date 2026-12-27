"""What draws and writes files for a Heinzel, in a process behind a fence (ADR 0236).

hz itself loads nothing in here: `_make_fence` starts `start.py`, which sees nothing of hz except this folder and
`_thing_reader`. So these files import only each other, that one, and what Python brings.
"""
