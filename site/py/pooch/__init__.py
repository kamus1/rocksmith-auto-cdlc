"""Stand-in for pooch, which librosa imports to download its example recordings (not used here)."""


class _Downloads:
    def __init__(self):
        self.registry = {}
        self.base_url = ""

    def load_registry(self, path):
        pass


def os_cache(name):
    return f"/tmp/{name}"


def create(*args, **kwargs):
    return _Downloads()
