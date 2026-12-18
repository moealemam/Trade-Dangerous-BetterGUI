"""GUI tools: the registry of pages plus their workspace factories."""

from .registry import (
    COMMON_CLI_SWITCHES,
    TOOL_GROUPS,
    TOOLS,
    UNMAPPED_CLI_COMMANDS,
    CliMapping,
    ToolGroup,
    ToolSpec,
    get_tool,
    is_input_only,
    tool_label,
    tool_options,
    tools_in_group,
)

__all__ = [
    'COMMON_CLI_SWITCHES',
    'TOOL_GROUPS',
    'TOOLS',
    'UNMAPPED_CLI_COMMANDS',
    'CliMapping',
    'ToolGroup',
    'ToolSpec',
    'get_tool',
    'is_input_only',
    'tool_label',
    'tool_options',
    'tools_in_group',
]
