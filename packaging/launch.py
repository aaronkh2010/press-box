"""Entry point for the packaged app (PyInstaller)."""
import multiprocessing
import os
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # a windowed app has no console: give print() somewhere harmless to go until the app opens its log file
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    from pressbox.__main__ import main
    main()
