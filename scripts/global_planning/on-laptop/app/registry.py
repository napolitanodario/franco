"""Tiny plugin registries.

To add a selection method or a feature: create a file in app/selection/ or app/features/,
decorate the class with @selections.register / @features.register. No other change needed:
the packages auto-import every module they contain.
"""
import importlib
import pkgutil


class Registry:
    def __init__(self):
        self._items = []

    def register(self, cls):
        self._items.append(cls)
        return cls

    def all(self):
        """Registered classes sorted by their `order` attribute."""
        return sorted(self._items, key=lambda c: c.order)


selections = Registry()
features = Registry()


def autoload(package_name: str, package_path) -> None:
    for mod in pkgutil.iter_modules(package_path):
        if not mod.name.startswith("_") and mod.name != "base":
            importlib.import_module(f"{package_name}.{mod.name}")
