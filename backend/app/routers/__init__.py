from .compare import router as compare_router
from .master  import router as master_router
from .oscln   import router as oscln_router
from .auth    import router as auth_router

__all__ = ["compare_router", "master_router", "oscln_router", "auth_router"]
