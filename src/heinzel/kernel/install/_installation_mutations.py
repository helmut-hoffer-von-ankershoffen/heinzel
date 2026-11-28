"""Historical path of the durable mutation gates (ADR 0117), sharing the host service module's globals."""

import sys

from heinzel.services.install import _host_maintenance, _mutation_gates

host_maintenance_gate = _host_maintenance.host_maintenance_gate
installation_mutation_paths = _mutation_gates.installation_mutation_paths
installation_mutation_pending = _mutation_gates.installation_mutation_pending

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _mutation_gates
