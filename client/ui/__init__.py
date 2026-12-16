# client/ui/__init__.py
# UI package exports

try:
    from client.ui.device_picker import DevicePicker
    from client.ui.video_widget import VideoWidget
    from client.ui.main_window import MainWindow, VideoThread
    from client.ui.settings_dialog import SettingsDialog
    from client.ui.help_dialog import HelpDialog
    __all__ = ["DevicePicker", "VideoWidget", "MainWindow", "VideoThread", "SettingsDialog", "HelpDialog"]
except ImportError:
    __all__ = []
