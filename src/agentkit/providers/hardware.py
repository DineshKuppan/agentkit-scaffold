import os


def ram_gb() -> float:
    """Physical RAM. Inside Docker Desktop this is the VM's RAM."""
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3


def pick_local_model(ram: float | None = None) -> str:
    """Models under 4B parameters. Re-check the list as new ones ship."""
    ram = ram_gb() if ram is None else ram
    # An "8 GB" machine reports a little under 8.
    return "qwen3.5:2b" if ram >= 7.5 else "qwen3.5:0.8b"
