"""Keep a moved module's historical home: serialization identity and one namespace with a resident generation."""

from heinzel.spec._published import publish_namespace

publish = publish_namespace
"""Give the module's own classes and functions their historical `__module__`; adopt a complete resident module."""

__all__ = ["publish"]
