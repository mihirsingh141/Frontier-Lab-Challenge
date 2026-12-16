class ConfigError(Exception):
    """The app is set up wrongly (unknown provider, missing key). Message is safe to show."""


class NothingToIndex(Exception):
    """A rebuild produced nothing, so the current index was kept."""
