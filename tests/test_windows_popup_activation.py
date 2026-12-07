"""Verify the popup asks for foreground ownership only during explicit launch."""

from unittest.mock import Mock, call

from espansr.ui.windows_activation import PopupActivation


def _handoff(monkeypatch):
    monkeypatch.setattr("espansr.ui.windows_activation.monotonic", lambda: 0)
    handoff = PopupActivation.__new__(PopupActivation)
    handoff._caller = 10
    handoff._caller_thread = 20
    handoff._deadline = 2
    handoff._current_thread = Mock(return_value=30)
    handoff._foreground = Mock(return_value=10)
    handoff._thread = Mock(return_value=20)
    handoff._activate = Mock(side_effect=[False, True])
    handoff._attach = Mock(return_value=True)
    handoff._ping = Mock(return_value=True)
    return handoff


def test_retry_once_with_original_caller_then_detach(monkeypatch):
    handoff = _handoff(monkeypatch)
    handoff.activate(40)
    assert handoff._activate.call_args_list == [call(40), call(40)]
    assert handoff._attach.call_args_list == [call(30, 20, True), call(30, 20, False)]


def test_normal_activation_does_not_attach(monkeypatch):
    handoff = _handoff(monkeypatch)
    handoff._activate.side_effect = None
    handoff._activate.return_value = True
    handoff.activate(40)
    handoff._activate.assert_called_once_with(40)
    handoff._attach.assert_not_called()


def test_switch_during_start_has_no_activation_attempt(monkeypatch):
    handoff = _handoff(monkeypatch)
    handoff._foreground.return_value = 11
    handoff.activate(40)
    handoff._activate.assert_not_called()
    handoff._attach.assert_not_called()


def test_slow_start_has_no_activation_attempt(monkeypatch):
    handoff = _handoff(monkeypatch)
    handoff._deadline = 0
    handoff.activate(40)
    handoff._activate.assert_not_called()
    handoff._attach.assert_not_called()


def test_switch_after_attach_detaches_without_activating(monkeypatch):
    handoff = _handoff(monkeypatch)
    handoff._foreground.side_effect = [10, 10, 11]
    handoff.activate(40)
    handoff._activate.assert_called_once_with(40)
    assert handoff._attach.call_args_list == [call(30, 20, True), call(30, 20, False)]


def test_unresponsive_caller_does_not_link_queues(monkeypatch):
    handoff = _handoff(monkeypatch)
    handoff._ping.return_value = False
    handoff.activate(40)
    handoff._activate.assert_called_once_with(40)
    handoff._attach.assert_not_called()


def test_triggered_popup_routes_typing_after_activation(qtbot, qapp, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QPlainTextEdit

    from espansr.core.config import Config
    from espansr.ui import commands_popup

    config = Config()
    config.discovery.stay_on_top = False
    monkeypatch.setattr(commands_popup, "get_config", lambda: config)
    monkeypatch.setattr(commands_popup, "save_config", Mock(return_value=True))
    editor = QPlainTextEdit()
    qtbot.addWidget(editor)
    editor.setPlainText("sentinel")
    editor.show()
    qapp.setActiveWindow(editor)
    requests = []

    def handoff(hwnd):
        popup = next(
            widget
            for widget in qapp.topLevelWidgets()
            if isinstance(widget, commands_popup.CommandsPopupDialog)
            and int(widget.winId()) == hwnd
        )
        assert not popup.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        requests.append(hwnd)
        qapp.setActiveWindow(popup)

    commands_popup.launch_commands_popup(entries=[], activation=handoff)
    popup = qapp.activeWindow()
    try:
        qtbot.waitUntil(lambda: qapp.focusWidget() is popup._search_edit)
        qtbot.keyClicks(qapp.focusWidget(), "gaps")
        assert popup._search_edit.text() == "gaps"
        assert editor.toPlainText() == "sentinel"
        qapp.setActiveWindow(editor)
        qtbot.waitUntil(lambda: qapp.focusWidget() is editor)
        assert requests == [int(popup.winId())]
    finally:
        popup.close()
