"""Layers: a plugin may sit in a company's tree, under a parent layer and at a site layer (ADR 0040).

Historical import path of `heinzel.services.core._layers`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _layers

DISTRIBUTION_PREFIX = _layers.DISTRIBUTION_PREFIX
Label = _layers.Label
LayerLet = _layers.LayerLet
naming_hint = _layers.naming_hint
Layer = _layers.Layer
LayerProblemKind = _layers.LayerProblemKind
LayerProblem = _layers.LayerProblem
plugin_of = _layers.plugin_of
Declared = _layers.Declared
Layers = _layers.Layers
canonical_key = _layers.canonical_key
LayerRecommendation = _layers.LayerRecommendation
LayerConflict = _layers.LayerConflict
Precedence = _layers.Precedence
team_decides = _layers.team_decides
ORG_SITE_PRECEDENCE = _layers.ORG_SITE_PRECEDENCE
LayerStack = _layers.LayerStack

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _layers
