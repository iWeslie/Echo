import os

# MLX's process-local macOS residency renewal; no system sysctl changes or
# GPU warmup kernels. The finite speech budget is still restored when idle.
os.environ.setdefault("MLX_METAL_RESIDENCY_REFRESH_INTERVAL_MS", "1000")

__version__ = "0.1.0"
