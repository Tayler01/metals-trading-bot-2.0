"""Helpers for loading broker execution modules from the sibling execution dir."""

import importlib
import sys
from pathlib import Path
from types import ModuleType
from typing import Optional, Sequence, Tuple


EXECUTION_DIR = Path(__file__).resolve().parents[1] / "execution"


def ensure_execution_path() -> Path:
    """Make the sibling execution directory importable for direct script runs."""
    execution_dir = str(EXECUTION_DIR)
    if execution_dir not in sys.path:
        sys.path.insert(0, execution_dir)
    return EXECUTION_DIR


def load_execution_module(
    module_name: str, required_attrs: Sequence[str] = ()
) -> Tuple[Optional[ModuleType], Optional[ImportError]]:
    """Import an execution module and optionally verify it exposes required attrs."""
    ensure_execution_path()
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        return None, exc

    missing_attrs = [attr for attr in required_attrs if not hasattr(module, attr)]
    if missing_attrs:
        missing = ", ".join(missing_attrs)
        return None, ImportError(
            f"Module '{module_name}' is missing required attribute(s): {missing}"
        )

    return module, None


def require_live_execution(
    broker_name: str, module_name: str, import_error: Optional[ImportError]
) -> None:
    """Raise a clear error when a live broker module is unavailable."""
    if import_error is None:
        return

    execution_dir = ensure_execution_path()
    raise RuntimeError(
        f"{broker_name} execution is unavailable because '{module_name}' could not "
        f"be imported from {execution_dir}. Run with --paper-only to bypass live "
        f"execution. Original error: {import_error}"
    ) from import_error
