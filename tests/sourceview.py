
# Copyright 2014-2018 Jaap Karssenberg <jaap.karssenberg@gmail.com>


import tests

from tests.mainwindow import setUpMainWindow
from tests.pageview import get_text, setUpPageView

from zim.notebook import Path
from zim.formats import ParseTree, StubLinker
from zim.formats.html import Dumper as HtmlDumper
from zim.formats.markdown import Dumper as MarkdownDumper
from zim.config import ConfigDict
from zim.gui.pageview.constants import PIXBUF_CHR
from zim.parse.tokenlist import tokens_to_text

from zim.plugins import PluginManager
from zim.plugins.sourceview import *


def get_gtk_action(uimanager, name):
	for group in uimanager.get_action_groups():
		action = group.get_action(name)
		if action is not None:
			return action
	else:
		raise ValueError


@tests.skipIf(GtkSource is None, 'GtkSource not available')
class TestPageView(tests.TestCase):

	def setUp(self):
		PluginManager.load_plugin('sourceview')

	def testWidget(self):
		pageview = setUpPageView(
			self.setUpNotebook(),
			text='''\

{{{code: lang="python" linenumbers="true"
def dump():
		for i in range(1, 5):
				print i
}}}

'''	)
		# test widget loaded
		objects = list(pageview.textview.get_inserted_object_widgets())
		self.assertIsInstance(objects[0], SourceViewWidget)

		# test modify
		widget = objects[0]
		self.assertFalse(pageview.textview.get_buffer().get_modified())
		widget.buffer.set_text('some new code')
		self.assertTrue(pageview.textview.get_buffer().get_modified())

		# test modification ends up in page
		tree = pageview.page.get_parsetree()
		#print(tree.tostring())
		elt = tree.find_element('object')
		self.assertIsNotNone(elt)
		self.assertEqual(elt.attrib['type'], 'code')
		self.assertEqual(elt.content[0][1], 'some new code\n')

	def insert_code_block(self, window):
		def accept_dialog(dialog):
			self.assertIsInstance(dialog, InsertCodeBlockDialog)
			iter = dialog.combobox.get_model().get_iter('5:0')
			dialog.combobox.set_active_iter(iter)
			dialog.assert_response_ok()

		with tests.DialogContext(accept_dialog):
			get_gtk_action(window.uimanager, 'insert_code').activate()

	def testInsertCodeBlock(self):
		window = setUpMainWindow(self.setUpNotebook(content={'Test': 'Test 123'}), path='Test')
		self.insert_code_block(window)

		tree = window.pageview.page.get_parsetree()
		#print(tree.tostring())
		elt = tree.find_element('object')
		self.assertIsNotNone(elt)
		self.assertEqual(elt.attrib['type'], 'code')
		self.assertEqual(tokens_to_text(elt.content), '\n')

		# Run a second time to exercise the default language in uistate
		self.insert_code_block(window)

	def testInsertCodeBlockWithSelection(self):
		code = 'message = "你好"\nprint(message)'
		text = 'Before\n' + code + '\nAfter\n'
		expected = 'Before\n' + PIXBUF_CHR + '\nAfter\n'
		window = setUpMainWindow(self.setUpNotebook(content={'Test': text}), path='Test')
		buffer = window.pageview.textview.get_buffer()

		# Select up to the end of the line, then backwards including the newline
		for include_newline in (False, True):
			with self.subTest(include_newline=include_newline):
				start = buffer.get_iter_at_line(1)
				end = buffer.get_iter_at_line(3)
				if include_newline:
					buffer.select_range(start, end)
				else:
					end.backward_char()
					buffer.select_range(end, start)

				self.insert_code_block(window)
				elt = window.pageview.page.get_parsetree().find_element('object')
				self.assertEqual(tokens_to_text(elt.content), code + '\n')
				self.assertEqual(get_text(buffer), expected)

				buffer.undostack.undo()
				self.assertEqual(get_text(buffer), text)

		buffer.undostack.redo()
		self.assertEqual(get_text(buffer), expected)
		elt = window.pageview.page.get_parsetree().find_element('object')
		self.assertEqual(tokens_to_text(elt.content), code + '\n')

	def testInsertCodeBlockPreservesEmbeddedObjects(self):
		text = 'Before\n{{{code: lang="python"\nprint(42)\n}}}\n'
		window = setUpMainWindow(self.setUpNotebook(content={'Test': text}), path='Test')
		buffer = window.pageview.textview.get_buffer()
		buffer.select_range(*buffer.get_bounds())
		self.insert_code_block(window)

		objects = window.pageview.page.get_parsetree().iter_elements('object')
		self.assertEqual([tokens_to_text(o.content) for o in objects], ['\n', 'print(42)\n'])
		self.assertIn('Before', get_text(buffer))

	def testInsertCodeBlockCancel(self):
		window = setUpMainWindow(self.setUpNotebook(content={'Test': 'Test 123'}), path='Test')
		action = get_gtk_action(window.uimanager, 'insert_code')
		buffer = window.pageview.textview.get_buffer()
		buffer.select_range(*buffer.get_bounds())
		selection = window.pageview.get_selection()

		def cancel_dialog(dialog):
			self.assertIsInstance(dialog, InsertCodeBlockDialog)
			dialog.response(Gtk.ResponseType.CANCEL)

		with tests.DialogContext(cancel_dialog):
			action.activate()

		tree = window.pageview.page.get_parsetree()
		#print(tree.tostring())
		elt = tree.find_element('object')
		self.assertIsNone(elt)
		self.assertEqual(window.pageview.get_selection(), selection)


@tests.skipIf(GtkSource is None, 'GtkSource not available')
class TestSourceViewObject(tests.TestCase):

	def setUp(self):
		PluginManager.load_plugin('sourceview')

	def testPreferencesChanged(self):
		notebook = self.setUpNotebook()
		page = notebook.get_page(Path('Test'))
		obj = PluginManager.insertedobjects['code']
		model = obj.model_from_data(notebook, page, *obj.new_object())
		widget = obj.create_widget(model)
		self.assertTrue(widget.view.get_smart_home_end())
		obj.plugin.preferences['smart_home_end'] = False
		self.assertFalse(widget.view.get_smart_home_end())

	def testPopUp(self):
		notebook = self.setUpNotebook()
		page = notebook.get_page(Path('Test'))
		obj = PluginManager.insertedobjects['code']
		model = obj.model_from_data(notebook, page, *obj.new_object())
		widget = obj.create_widget(model)

		self.assertTrue(widget.view.get_show_line_numbers())
		menu = Gtk.Menu()
		widget.view.emit('populate-popup', menu)
		item = tests.gtk_get_menu_item(menu, _('Show Line Numbers'))
		item.activate()
		self.assertFalse(widget.view.get_show_line_numbers())

		submenu = tests.gtk_get_menu_item(menu, _('Syntax'))
		item = tests.gtk_get_menu_item(submenu.get_submenu(), 'Python')
		item.activate()
		self.assertEqual(widget.buffer.get_language().get_name(), 'Python')

	def testDumpHtml(self):
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><object lang="python" linenumbers="false" type="code">def foo(a, b):
	print "FOO", a >= b

</object></zim-tree>'''
		tree = ParseTree().fromstring(xml)
		dumper = HtmlDumper(StubLinker())
		html = dumper.dump(tree)
		#print('>>', html)
		self.assertIn(
			'<pre><code class="python">def foo(a, b):\n\tprint "FOO", a &gt;= b\n\n</code></pre>',
			''.join(html)
		)

	def testDumpMarkdown(self):
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><object lang="python" linenumbers="False" type="code">def foo(a, b):
	print "FOO", a >= b

</object></zim-tree>'''
		tree = ParseTree().fromstring(xml)
		dumper = MarkdownDumper(StubLinker())
		text = dumper.dump(tree)
		#print('>>', text)
		self.assertIn(
			'``` python\n'
			'def foo(a, b):\n'
			'	print "FOO", a >= b\n'
			'\n'
			'```\n',
			''.join(text)
		)

class MockPlugin():
	preferences = ConfigDict()

class MockObjectMap():
	__zim_extension_objects__ = []
	def register_object(*a):
		pass
