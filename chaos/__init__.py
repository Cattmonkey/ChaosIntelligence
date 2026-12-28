"""Chaos public SDK: functional agents, composable workflows and runtime APIs."""
from importlib import import_module as _import_module

from .version import __version__


# One public API for the full SDK and minimal, standard-library launchers.
# Resolving a symbol returns the original object, never a proxy or subclass.
_EXPORTS = (
    ('client', ('Client',)),
    ('framework', ('Framework',)),
    ('workflow', ('Workflow',)),
    ('extensions', ('Registry', 'ToolSpec', 'ProviderSpec', 'AgentRequest', 'ExtensionContext', 'Final', 'ToolCall')),
    ('framework', ('RunHandle', 'RunFailed')),
    ('client', ('APIError', 'ValidationError', 'NotFoundError', 'ConflictError', 'TransportError')),
    ('compilation_artifact', ('compile_artifact', 'load_artifact')),
    ('program_linking', ('link_program',)),
    ('compiler', ('compile_program', 'compile_bundle')),
    ('language', ('Evaluator', 'LanguageError', 'ResourceLimit')),
    ('modules', ('ProgramBundle',)),
    ('session', ('Session',)),
    ('program', ('parse_program', 'format_program', 'validate_program', 'patch_program', 'project_program', 'workflow_source')),
    ('executable_image', ('compile_objects', 'link_objects', 'compile_executable', 'load_executable', 'mount_objects')),
    ('workspace', ('Workspace', 'WorkspaceConflict')),
    ('settings', ('Settings',)),
    ('plugins', ('PluginHost', 'PluginSpec')),
    ('portable', ('PackageError', 'build_portable', 'extract_portable', 'verify_portable')),
    ('devices', ('DeviceSpec',)),
    ('device_serial', ('SerialHID', 'DeviceTransportError', 'serial_device', 'load_device_registry')),
    ('device_linux', ('LinuxHID', 'linux_hid_device')),
    ('robots', ('RobotSpec',)),
    ('robot_openbot', ('SerialOpenBot', 'RobotTransportError', 'openbot_robot')),
    ('robot_config', ('load_robot_registry',)),
    ('computer_adapters', ('ComputerSpec',)),
    ('mobile_mcp', ('MobileMCP', 'mobile_mcp_computer')),
    ('noca', ('noca_computer',)),
    ('computer_config', ('load_computer_registry',)),
    ('service', ('ServiceSpec', 'ServiceManager', 'ServiceError')),
    ('native_code_cache', ('NativeCodeCache',)),
    ('native_objects', ('NativeObjectCache',)),
)
_OWNER = {name: module for module, names in _EXPORTS for name in names}
__all__ = ['__version__', *_OWNER]


def __getattr__(name):
    module = _OWNER.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(_import_module('.' + module, __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
