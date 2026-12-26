"""Parameter signatures: what a call injects or a head asks for, without reading the return annotation (ADR 0174).

A head that starts asks every operation and service factory for its parameters: the kernel to know whether it can
inject them, the CLI to build options. `inspect.signature(func, eval_str=True)` evaluates every annotation, the result
type too, so a start built every result model of every operation. Here a plain function's lazy annotations
(PEP 649) are first read as source text without touching its namespace, and only the parameters' are evaluated, in
the function's own namespace, the same expressions Python evaluates. Anything else (classes, bound methods,
partials, an annotation that cannot be read so) is read from its whole signature, exactly as before.
"""

import inspect
import types
import weakref
from collections.abc import Callable
from typing import Any, cast

import annotationlib

_READ: "weakref.WeakKeyDictionary[types.FunctionType, inspect.Signature]" = weakref.WeakKeyDictionary()
"""Plain functions already read: Python keeps a function's evaluated annotations too, once read."""
_WHOLE: "weakref.WeakKeyDictionary[types.FunctionType, inspect.Signature]" = weakref.WeakKeyDictionary()
"""The same with their return annotation, for whom it was asked."""


def whole_signature(func: Callable[..., Any]) -> inspect.Signature:
    """The signature of `func` with every annotation evaluated, the return annotation too."""
    if not isinstance(func, types.FunctionType) or hasattr(func, "__signature__") or hasattr(func, "__wrapped__"):
        return inspect.signature(func, eval_str=True)
    if (known := _WHOLE.get(func)) is None:
        known = _WHOLE[func] = inspect.signature(func, eval_str=True)
    return known


def parameter_signature(func: Callable[..., Any]) -> inspect.Signature:
    """The signature of `func` with its parameters' annotations evaluated and no return annotation."""
    if isinstance(func, types.FunctionType) and (known := _READ.get(func)) is not None:
        return known
    plain = inspect.isfunction(func) and not hasattr(func, "__signature__") and not hasattr(func, "__wrapped__")
    texts = annotation_texts(func) if plain else None
    if texts is None:
        return _without_return(inspect.signature(func, eval_str=True))
    target = cast("types.FunctionType", func)
    annotate = cast("types.FunctionType", target.__annotate__)
    scope = {
        name: cell.cell_contents
        for name, cell in zip(annotate.__code__.co_freevars, annotate.__closure__ or (), strict=False)
    }
    namespace: dict[str, Any] = dict(target.__globals__)
    try:
        parameters = [
            parameter.replace(
                annotation=annotationlib.ForwardRef(texts[parameter.name]).evaluate(globals=namespace, locals=scope)
            )
            if parameter.name in texts
            else parameter
            for parameter in _unannotated(target).parameters.values()
        ]
    except Exception:  # noqa: BLE001 - an unusual annotation is read with the whole signature, as before
        return _without_return(inspect.signature(func, eval_str=True))
    signature = inspect.Signature(parameters)
    _READ[target] = signature
    return signature


def annotation_texts(func: object) -> dict[str, str] | None:
    """A plain function's annotations as source text, computed without evaluating any name; None if not possible.

    `annotationlib.get_annotations(format=STRING)` first probes the annotate function against the real globals, which
    resolves every lazy import an annotation names; this runs only its stringifying pass.
    """
    annotate = getattr(func, "__annotate__", None)
    stringifier = getattr(annotationlib, "_StringifierDict", None)
    build_closure = getattr(annotationlib, "_build_closure", None)
    if annotate is None or stringifier is None or build_closure is None:
        return None
    try:
        names = stringifier({}, format=annotationlib.Format.STRING)
        closure, _ = build_closure(annotate, None, False, names, allow_evaluation=False)  # noqa: FBT003 - its API
        fake = types.FunctionType(
            annotate.__code__, names, closure=closure, argdefs=annotate.__defaults__, kwdefaults=annotate.__kwdefaults__
        )
        texts = annotationlib.annotations_to_string(fake(annotationlib.Format.VALUE_WITH_FAKE_GLOBALS))
    except Exception:  # noqa: BLE001 - the caller reads the whole signature instead
        return None
    found: dict[str, object] = {**texts}  # typed as text, but a stringifier may still hand back other values
    return texts if all(isinstance(text, str) for text in found.values()) else None


def _unannotated(func: types.FunctionType) -> inspect.Signature:
    """The parameters of a plain function, read from its code without reading any annotation."""
    clone = types.FunctionType(func.__code__, func.__globals__, func.__name__, func.__defaults__, func.__closure__)
    clone.__kwdefaults__ = func.__kwdefaults__
    clone.__annotate__ = None
    return inspect.signature(clone)


def _without_return(signature: inspect.Signature) -> inspect.Signature:
    return signature.replace(return_annotation=inspect.Signature.empty)
