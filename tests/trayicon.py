# Copyright 2026 Self-Perfection <alexander.s.m@gmail.com>


import sys
from unittest.mock import patch

from gi.repository import Gio, Gtk

import tests

from tests.mainwindow import setUpMainWindow

import zim.plugins.trayicon

from zim.gui.notebookdialog import NotebookDialog
from zim.notebook import init_notebook
from zim.plugins.quicknote import QuickNoteDialog
from zim.plugins.trayicon import TrayIconBase, StatusIconTrayIcon, TrayIconPlugin, TrayIconMainWindowExtension


def _get_test_application():
	application = Gio.Application.get_default()
	if application is None:
		application = Gtk.Application()
		application.register(None) # else windows are not accepted
	return application


@tests.skipIf(sys.platform == 'darwin', 'Gtk.StatusIcon crashes the test process on macOS')
class TestStatusIconTrayIcon(tests.TestCase):

	def runTest(self):
		# "do_popup_menu" is the default handler for the "popup-menu"
		# signal of Gtk.StatusIcon - if it is connected to the signal as
		# well, the menu shows up twice for a single click
		class MyStatusIconTrayIcon(StatusIconTrayIcon):

			def __init__(self):
				self.menus = []
				StatusIconTrayIcon.__init__(self)

			def do_popup_menu(self, button=3, activate_time=0):
				# Build the menu, but don't show it during tests
				self.menus.append(self.get_trayicon_menu())

		icon = MyStatusIconTrayIcon()
		icon.emit('popup-menu', 3, 0)
		self.assertEqual(len(icon.menus), 1)
		icon.destroy()


@tests.skipIf(sys.platform == 'darwin', 'Gtk.StatusIcon crashes the test process on macOS')
class TestTrayIconMainWindowExtension(tests.TestCase):

	def runTest(self):
		# When the plugin is enabled from the preferences dialog the window is
		# already part of the application - the extension must be able to set up
		# in that state as well. Else it is never registered and "teardown()"
		# does not run when the plugin is disabled again, leaving a tray icon
		# for a disabled plugin and a window that keeps hiding itself on close.
		application = _get_test_application()
		window = setUpMainWindow(self.setUpNotebook())
		application.add_window(window)
		self.assertIsNotNone(window.get_application())

		plugin = TrayIconPlugin()
		extension = TrayIconMainWindowExtension(plugin, window)
		self.assertIsNotNone(zim.plugins.trayicon.GLOBAL_TRAYICON)
		self.assertTrue(window.hideonclose)

		extension.teardown()
		self.assertIsNone(zim.plugins.trayicon.GLOBAL_TRAYICON)
		self.assertFalse(window.hideonclose)


class TestTrayIconDialogs(tests.TestCase):

	def _new_dialogs(self, before, cls):
		return [w for w in Gtk.Window.list_toplevels() if w not in before and isinstance(w, cls)]

	def testQuickNoteAttachesToApplicationAndOpensPage(self):
		application = _get_test_application()
		folder = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		init_notebook(folder)

		icon = TrayIconBase()
		before = set(Gtk.Window.list_toplevels())
		icon.do_quick_note()

		dialogs = self._new_dialogs(before, QuickNoteDialog)
		self.assertEqual(len(dialogs), 1)
		dialog = dialogs[0]
		self.addCleanup(dialog.destroy)
		self.assertIs(dialog.get_application(), application)

		dialog.notebookcombobox.set_notebook(folder.uri, append=True)
		dialog.form['new_page'] = True
		dialog.form['namespace'] = ''
		dialog.form['basename'] = 'QuickNoteTest'
		dialog.form['open_page'] = True
		dialog.textview.get_buffer().set_text('Hello from tray icon')

		opened = []
		with patch.object(application, 'open_notebook', side_effect=lambda nb, path: opened.append((nb.uri, path.name)), create=True):
			dialog.assert_response_ok()

		self.assertEqual(opened, [(folder.uri, 'QuickNoteTest')])
		self.assertTrue(folder.file('QuickNoteTest.txt').exists())

	def testOpenNotebookAttachesToApplicationOnce(self):
		application = _get_test_application()
		icon = TrayIconBase()
		before = set(Gtk.Window.list_toplevels())

		with patch.object(application, 'add_window', wraps=application.add_window) as add_window:
			icon.do_open_notebook()
			dialogs = self._new_dialogs(before, NotebookDialog)
			self.assertEqual(len(dialogs), 1)
			dialog = dialogs[0]
			self.addCleanup(dialog.destroy)
			self.assertIs(dialog.get_application(), application)
			self.assertEqual(add_window.call_count, 1)

			# Calling again reuses the unique dialog without re-adding it
			icon.do_open_notebook()
			self.assertEqual(len(self._new_dialogs(before, NotebookDialog)), 1)
			self.assertEqual(add_window.call_count, 1)

		manuals = []
		with patch.object(application, 'open_manual', side_effect=manuals.append, create=True):
			dialog.show_help()

		self.assertEqual(manuals, [':Help:Notebooks'])

	def testDialogsWithoutApplication(self):
		icon = TrayIconBase()
		with patch.object(icon, 'get_application', return_value=None):
			before = set(Gtk.Window.list_toplevels())
			icon.do_quick_note()
			qn_dialogs = self._new_dialogs(before, QuickNoteDialog)
			self.assertEqual(len(qn_dialogs), 1)
			self.addCleanup(qn_dialogs[0].destroy)
			self.assertIsNone(Gtk.Window.get_application(qn_dialogs[0]))

			before = set(Gtk.Window.list_toplevels())
			icon.do_open_notebook()
			nb_dialogs = self._new_dialogs(before, NotebookDialog)
			self.assertEqual(len(nb_dialogs), 1)
			self.addCleanup(nb_dialogs[0].destroy)
			self.assertIsNone(Gtk.Window.get_application(nb_dialogs[0]))
