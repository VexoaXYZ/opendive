"""The online hand-off agent (docs/handoff.md): requests that need reasoning, in online mode only.

  fastcu.agent.client    availability (package + credentials, no network), the SDK client (lazy import)
  fastcu.agent.loop      the computer-use loop and fastcu's own gates
  fastcu.agent.handoff   local / online, the switch, the session hook

Importing this package does not import the Anthropic SDK.
"""
from .handoff import LOCAL_NOTE, Handoff  # noqa: F401
from .loop import Agent, Outcome  # noqa: F401
