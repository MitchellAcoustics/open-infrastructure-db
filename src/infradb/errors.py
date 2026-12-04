"""The base for every failure the tool reports to the analyst."""


class InfradbError(Exception):
    """A failure with a message meant to be read by the person running the command."""
