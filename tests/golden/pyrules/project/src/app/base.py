class BaseCommand:
    name: str = ""


def register_handler(event: str):
    def wrap(fn):
        return fn
    return wrap
