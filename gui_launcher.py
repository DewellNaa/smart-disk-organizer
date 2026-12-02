"""Standalone PyInstaller entry point for SmartDiskOrganizer.exe (GUI mode)."""

from sdo.gui import launch_gui

if __name__ == "__main__":
    raise SystemExit(launch_gui(port=0, open_window=True, auto_shutdown=True))
