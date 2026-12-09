"""Least privilege: remove what Deep Agents adds by default."""

from deepagents import GeneralPurposeSubagentProfile, HarnessProfile, register_harness_profile

# File and shell tools nothing here needs. read_file stays so agents can reopen summarized
# history (and later, skills). It is safe because the default backend only sees files held
# in agent state, not the disk. Revisit if the backend ever changes.
EXCLUDED_TOOLS = frozenset(
    {"ls", "write_file", "edit_file", "delete", "glob", "grep", "execute", "write_todos"}
)


def restrict_default_tools(providers: list[str]) -> None:
    profile = HarnessProfile(
        excluded_tools=EXCLUDED_TOOLS,
        # Otherwise an unplanned catch-all subagent is added automatically
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    )
    for provider in providers:
        register_harness_profile(provider, profile)
