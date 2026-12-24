"""One look at a time: whoever asks while the doctor is at work shares the answer of the look that comes next."""

import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future


class Looks[T]:
    """Runs one look at a time and gives its answer to everyone who asked before it began.

    Every open page asks the doctor, and a page that closes does not end its question. Looks that ran side by side
    read the same thousands of files at once and held up every other answer. An asker never gets the answer of a look
    that had already begun: it may have read a file before the asker changed it.
    """

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._working = threading.Lock()
        self._next: dict[Hashable, Future[T]] = {}

    def share(self, reader: Hashable, look: Callable[[], T]) -> T:
        """The answer of a look that begins now or after the one at work; askers with one `reader` share it."""
        with self._guard:
            coming = self._next.get(reader)
            if coming is None:
                answer = self._next[reader] = Future[T]()
        if coming is not None:
            return coming.result()
        try:
            with self._working:
                self._begin(reader)
                answer.set_result(look())
        except BaseException as exc:
            self._begin(reader, answer)
            answer.set_exception(exc)
            raise
        return answer.result()

    def _begin(self, reader: Hashable, only: Future[T] | None = None) -> None:
        """From here on a new asker needs a new look."""
        with self._guard:
            if only is None or self._next.get(reader) is only:
                self._next.pop(reader, None)
