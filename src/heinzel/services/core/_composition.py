"""Construct per-kernel service sets from factories supplied by the runtime root."""

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import cast


def _published[T](contract: type[T]) -> type[T]:
    """Retain the published class when an old composition root is already resident."""
    contract.__module__ = "heinzel.kernel._compose"
    owner = sys.modules.get(contract.__module__)
    if owner is None:
        return contract
    return cast("type[T]", vars(owner).get(contract.__name__, contract))


@_published
@dataclass(frozen=True, slots=True)
class ServiceSet:
    """Services supplied by the host, with injectable types as keys.

    Instances take precedence over factories. Factories use the kernel's normal
    dependency injection and caching. Each kernel copies the supplied mappings.
    """

    instances: Mapping[type[object], object] = field(default_factory=dict[type[object], object])
    factories: Mapping[type[object], Callable[..., object]] = field(
        default_factory=dict[type[object], Callable[..., object]]
    )


def build_service_set(
    overrides: ServiceSet,
    *,
    eager: Mapping[type[object], Callable[[], object]],
    lazy: Mapping[type[object], Callable[..., object]],
) -> ServiceSet:
    """Build fresh defaults in declaration order, without invoking overridden factories.

    Runtime types and factories are ports supplied by the composition root so an
    existing process keeps its resident types across an installed-wheel update.
    Lazy factories remain untouched for the kernel's typed resolver and cache.
    Factory exceptions propagate unchanged to the caller.
    """
    supplied = overrides.instances.keys() | overrides.factories.keys()
    instances = {kind: create() for kind, create in eager.items() if kind not in supplied}
    return ServiceSet(instances, dict(lazy))
