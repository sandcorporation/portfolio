"""How a service failure becomes a tool failure on the kit's MCP protocol (issue 85).

The kit turns a `KitError` raised by a tool into an `isError` result whose text is `str(error)`
and answers any other exception with `internal_error`. So a refusal has to be a `KitError`:
`to_kit_error` maps the service errors, and `ToolError` is the kit `Rejected` for a failure a
tool raises itself. The messages are the ones this server always sent."""

from sandcorp_kit.core.errors import Conflict, KitError, NotFound, Rejected, Transient

from services import errors as service


class ToolError(Rejected):
    """A tool-level failure; the message is shown to the MCP client."""


def to_kit_error(exc: service.ServiceError) -> KitError:
    """A refused write names where, one block path per line; the rest keep their message."""
    if isinstance(exc, service.Rejected):
        return ToolError(
            "저장하지 않았습니다. 고칠 곳:\n" + "\n".join(f"- {line}" for line in exc.lines())
        )
    if isinstance(exc, service.NotFound):
        return NotFound(str(exc))
    if isinstance(exc, service.Conflict):
        return Conflict(str(exc))
    if isinstance(exc, service.RateLimited):
        return Transient(str(exc))
    return ToolError(f"{type(exc).__name__}: {exc}")
