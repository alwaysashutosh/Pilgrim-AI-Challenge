"""Ensure onnxruntime loads cleanly before other native extensions under pytest on Windows."""

try:
    import onnxruntime as _onnxruntime  # noqa: F401
except Exception:
    pass
