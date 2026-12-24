"""
What a user is told when something goes wrong.

Exceptions marked `user_facing` carry a message written for the user. The text
of any other exception (a Python error, a library's internals) goes to the
server log only, and the user gets a plain sentence instead.
"""
import logging

log = logging.getLogger("astro.errors")

SEE_LOG = "The technical details are in the server window."


class UserError(ValueError):
    """The request cannot be carried out as given; the message says why, in plain words."""
    user_facing = True


def describe(exc, fallback):
    """The exception's own message if it was written for users, else `fallback`, with the details logged."""
    if getattr(exc, "user_facing", False):
        return str(exc)
    log.error("%s", fallback, exc_info=exc)
    return f"{fallback} {SEE_LOG}"


def shorten(value, limit=40):
    """repr() of a value from outside, short enough to repeat in a message."""
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"
