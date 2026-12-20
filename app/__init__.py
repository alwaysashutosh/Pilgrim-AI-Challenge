"""Pack artwork compliance checker package."""

# Preload onnxruntime before pydantic/httpx/cv2 to prevent Windows DLL init collisions.
try:
    import onnxruntime as _onnxruntime  # noqa: F401
except Exception:
    pass

