"""A REST service that runs page jobs on one shared Camoufox browser."""

from .rest import RestService, serve

__all__ = ["RestService", "serve"]
