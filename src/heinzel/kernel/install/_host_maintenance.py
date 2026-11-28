"""Historical path of the host integration inventory and maintenance fencing (ADR 0133), sharing the service module.

HostServiceManager and HostMaintenanceIntegration stay service contracts (ports) that providers register by type.
"""

import sys

from heinzel.services.install import _host_maintenance

HostIntegration = _host_maintenance.HostIntegration
HostIntegrationRemoval = _host_maintenance.HostIntegrationRemoval
HostIntegrationScope = _host_maintenance.HostIntegrationScope
HostMaintenanceIntegration = _host_maintenance.HostMaintenanceIntegration
HostServiceManager = _host_maintenance.HostServiceManager
MaintenanceLocks = _host_maintenance.MaintenanceLocks
MANAGER_COLUMNS = _host_maintenance.MANAGER_COLUMNS
MAX_MANAGER_BYTES = _host_maintenance.MAX_MANAGER_BYTES
STOP_POLL_SECONDS = _host_maintenance.STOP_POLL_SECONDS
STOP_SECONDS = _host_maintenance.STOP_SECONDS
host_maintenance_directory = _host_maintenance.host_maintenance_directory
host_maintenance_gate = _host_maintenance.host_maintenance_gate
host_maintenance_lock = _host_maintenance.host_maintenance_lock
manager_quiescent = _host_maintenance.manager_quiescent

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _host_maintenance
