
# Copyright 2015 Tobias Haupenthal
# Copyright 2016-2018 Jaap Karssenberg <jaap.karssenberg@gmail.com>


import tests

from zim.formats import ParseTree, StubLinker, BackwardParseTreeBuilderWithCleanup
from zim.formats.wiki import Parser as WikiParser
from zim.formats.wiki import Dumper as WikiDumper
from zim.formats.html import Dumper as HtmlDumper
from zim.notebook import Path

from zim.plugins import PluginManager
from zim.plugins.tableeditor import *

from zim.gui.insertedobjects import UnknownInsertedObject

from tests.mainwindow import setUpMainWindow
from tests.pageview import setUpPageView


def get_gtk_action(uimanager, name):
	for group in uimanager.get_action_groups():
		action = group.get_action(name)
		if action is not None:
			return action
	else:
		raise ValueError


TABLE_WIKI_TEXT = '''\

|        H1       <|         H2 h2 | H3                    <|
|:----------------:|--------------:|:-----------------------|
|    Column A1     |     Column A2 | a \\\\name               |
| a very long cell | **bold text** | two\\nlines             |
|    hyperlinks    |   [[wp?wiki]] | [[http://x.org\\|Xorg]] |

'''

TABLE_OBJECT_TEXT = '''\

{{{table:
%s
}}}

''' % TABLE_WIKI_TEXT.strip()

TABLE_TOKENS = [
	('zim-tree', {}),
		('T', '\n'),
		('table', {'aligns': 'center,right,left', 'wraps': '1,0,1'}),
			('thead', {}),
				('th', {}), ('T', 'H1'), ('/', 'th'),
				('th', {}), ('T', 'H2 h2'), ('/', 'th'),
				('th', {}), ('T', 'H3'), ('/', 'th'),
			('/', 'thead'),
			('trow', {}),
				('td', {}), ('T', 'Column A1'), ('/', 'td'),
				('td', {}), ('T', 'Column A2'), ('/', 'td'),
				('td', {}), ('T', 'a \\name'), ('/', 'td'),
			('/', 'trow'),
			('trow', {}),
				('td', {}), ('T', 'a very long cell'), ('/', 'td'),
				('td', {}), ('strong', {}), ('T', 'bold text'), ('/', 'strong'), ('/', 'td'),
				('td', {}), ('T', 'two\n'), ('T', 'lines'), ('/', 'td'),
			('/', 'trow'),
			('trow', {}),
				('td', {}), ('T', 'hyperlinks'), ('/', 'td'),
				('td', {}), ('link', {'href': 'wp?wiki'}), ('T', 'wp?wiki'), ('/', 'link'), ('/', 'td'),
				('td', {}), ('link', {'href': 'http://x.org'}), ('T', 'Xorg'), ('/', 'link'), ('/', 'td'),
			('/', 'trow'),
		('/', 'table'),
		('T', '\n'),
	('/', 'zim-tree')
]


TABLE_WIKI_TEXT_SPECIAL_CHARS = '''\

| Name & Type <b> | Value               |
|:----------------|:--------------------|
| a & b <i>x</i>  | [[http://x.org?a=1&b=2]] |

'''


class TestWikiSyntaxNoPlugin(tests.TestCase):

	def parseAndDump(self, text):
		tree = WikiParser().parse(text)
		self.assertEqual(list(tree.iter_tokens()), TABLE_TOKENS)

	def testWikiText(self):
		self.parseAndDump(TABLE_WIKI_TEXT)

	def testObectText(self):
		# This test is important to ensure backward compatibility with previous
		# versions that would write out an object when the table plugin wasn't
		# loaded
		self.parseAndDump(TABLE_OBJECT_TEXT)


class TestWikiSyntaxWithPlugin(TestWikiSyntaxNoPlugin):

	def setUp(self):
		PluginManager.load_plugin('tableeditor')


class TestTableObjectType(tests.TestCase):

	def setUp(self):
		PluginManager.load_plugin('tableeditor')
		self.otype = PluginManager.insertedobjects['table']

	def testModelFromElement(self):
		tree = WikiParser().parse(TABLE_WIKI_TEXT)
		element = tree._etree.getroot().find('table')
		self.assertIsNotNone(element)
		model = self.otype.model_from_element(element.attrib, element)

		builder = BackwardParseTreeBuilderWithCleanup() # XXX
		builder.start('zim-tree')
		self.otype.dump(builder, model)
		builder.end('zim-tree')
		tree = ParseTree(builder.close())

		#self.assertEqual(list(tree.iter_tokens()), TABLE_TOKENS) -- XXX should work but doesn;t :(
		self.assertEqual(''.join(WikiDumper().dump(tree)), TABLE_WIKI_TEXT[1:-1])

	def testModelFromData(self):
		notebook = self.setUpNotebook()
		page = notebook.get_page(Path('Test'))
		model = self.otype.model_from_data(notebook, page, {}, TABLE_WIKI_TEXT)

		builder = BackwardParseTreeBuilderWithCleanup() # XXX
		builder.start('zim-tree')
		self.otype.dump(builder, model)
		builder.end('zim-tree')
		tree = ParseTree(builder.close())

		#self.assertEqual(list(tree.iter_tokens()), TABLE_TOKENS) -- XXX should work but doesn;t :(
		self.assertEqual(''.join(WikiDumper().dump(tree)), TABLE_WIKI_TEXT[1:-1])


	def testSuperscriptAndSubscriptRoundTrip(self):
		# Superscript and subscript in a cell should survive loading and
		# dumping the table again, see issue #3038
		text = '''\
| Name   | Formula |
|:-------|:--------|
| quetta | 10^{30} |
| water  | H_{2}O  |
'''
		tree = WikiParser().parse(text)
		element = tree._etree.getroot().find('table')
		model = self.otype.model_from_element(element.attrib, element)

		builder = BackwardParseTreeBuilderWithCleanup()
		builder.start('zim-tree')
		self.otype.dump(builder, model)
		builder.end('zim-tree')
		tree = ParseTree(builder.close())

		dumped = ''.join(WikiDumper().dump(tree))
		self.assertEqual(dumped, text)

		# Export of the re-loaded page should render real tags, not escaped ones
		html = ''.join(HtmlDumper(linker=StubLinker()).dump(WikiParser().parse(dumped)))
		self.assertIn('10<sup>30</sup>', html)
		self.assertIn('H<sub>2</sub>O', html)
		self.assertNotIn('&lt;sup&gt;', html)


class TestPageViewNoPlugin(tests.TestCase):

	def setUp(self):
		self.assertNotIn('table', PluginManager.insertedobjects)

	def testLoadAndDump(self):
		pageview = setUpPageView(
			self.setUpNotebook(),
			text=TABLE_WIKI_TEXT,
		)
		pageview.textview.get_buffer().set_modified(True) # Force re-interpretation of the buffer
		tree = pageview.page.get_parsetree()
		self.assertEqual(list(tree.iter_tokens()), TABLE_TOKENS)


class TestPageViewWithPlugin(TestPageViewNoPlugin):

	def setUp(self):
		PluginManager.load_plugin('tableeditor')
		self.assertIn('table', PluginManager.insertedobjects)

	def testWidget(self):
		pageview = setUpPageView(
			self.setUpNotebook(),
			text=TABLE_WIKI_TEXT,
		)
		# test widget loaded
		objects = list(pageview.textview.get_inserted_object_widgets())
		self.assertIsInstance(objects[0], TableViewWidget)

		# test modify
		#widget = objects[0]
		#self.assertFalse(pageview.textview.get_buffer().get_modified())
		# FIXME: change content via widget
		#self.assertTrue(pageview.textview.get_buffer().get_modified())

		# test modification ends up in page
		tree = pageview.page.get_parsetree()
		#print(tree.tostring())
		elt = tree.find_element('table')
		self.assertIsNotNone(elt)
		# FIXME: test content

	def testInsertDialog(self):
		window = setUpMainWindow(self.setUpNotebook(content={'Test': 'Test 123'}), path='Test')
		action = get_gtk_action(window.uimanager, 'insert_table')

		def insert_table(dialog):
			self.assertIsInstance(dialog, EditTableDialog)
			dialog.assert_response_ok()

		with tests.DialogContext(insert_table):
			action.activate()

		tree = window.pageview.page.get_parsetree()
		elt = tree.find_element('table')
		self.assertIsNotNone(elt)

	def testInsertDialogCancelled(self):
		window = setUpMainWindow(self.setUpNotebook(content={'Test': 'Test 123'}), path='Test')
		action = get_gtk_action(window.uimanager, 'insert_table')

		def cancel_dialog(dialog):
			self.assertIsInstance(dialog, EditTableDialog)
			dialog.response(Gtk.ResponseType.CANCEL)

		with tests.DialogContext(cancel_dialog):
			action.activate()

		tree = window.pageview.page.get_parsetree()
		elt = tree.find_element('table')
		self.assertIsNone(elt)



	def testSpecialCharacters(self):
		# Characters like "&" and "<" in headers and cells are plain text
		# and should not be interpreted as markup - see issue #3035
		pageview = setUpPageView(
			self.setUpNotebook(),
			text=TABLE_WIKI_TEXT_SPECIAL_CHARS,
		)
		widget = list(pageview.textview.get_inserted_object_widgets())[0]
		self.assertIsInstance(widget, TableViewWidget)

		labels = [
			col.get_widget().get_children()[0].get_text()
				for col in widget.treeview.get_columns()
		]
		self.assertEqual(labels, ['Name & Type <b>', 'Value'])

		cell = Gtk.CellRendererText()
		cell.set_property('markup', widget.model.liststore[0][0])
		self.assertEqual(cell.get_property('text'), 'a & b <i>x</i>')

		pageview.textview.get_buffer().set_modified(True) # Force re-interpretation of the buffer
		tree = pageview.page.get_parsetree()
		self.assertEqual(
			list(tree.iter_tokens()),
			list(WikiParser().parse(TABLE_WIKI_TEXT_SPECIAL_CHARS).iter_tokens())
		)


class TestEditTable(tests.TestCase):

	def checkUpdateTableDialog(self, dialog):
		self.assertIsInstance(dialog, EditTableDialog)
		dialog.assert_response_ok()

	def runTest(self):
		attrib = {'aligns': 'normal,normal', 'wraps': '0,0'}
		headers = ['h1', 'h2']
		rows = [['t1', 't2'], ]

		model = TableModel(attrib, headers, rows)
		widget = TableViewWidget(model)

		with tests.DialogContext(self.checkUpdateTableDialog):
			widget.on_change_columns(None)

		self.assertTrue(isinstance(widget.treeview, Gtk.TreeView))


class TestTableFunctions(tests.TestCase):

	def testCellFormater(self):
		self.assertEqual(CellFormatReplacer.input_to_cell('**hello**', with_pango=True), '<b>hello</b>')
		self.assertEqual(CellFormatReplacer.cell_to_input('<span background="yellow">highlight</span>', with_pango=True),
						 '__highlight__')
		self.assertEqual(CellFormatReplacer.zim_to_cell('<link href="./alink">hello</link>'),
						 '<span foreground="blue"><span size="1">./alink</span>hello</span>')
		self.assertEqual(CellFormatReplacer.cell_to_zim('<tt>code-block</tt>'), '<code>code-block</code>')
		self.assertEqual(CellFormatReplacer.input_to_cell('10^{30}', with_pango=True), '10<sup>30</sup>')
		self.assertEqual(CellFormatReplacer.input_to_cell('H_{2}O', with_pango=True), 'H<sub>2</sub>O')
		self.assertEqual(CellFormatReplacer.cell_to_input('10<sup>30</sup>', with_pango=True), '10^{30}')
		self.assertEqual(CellFormatReplacer.cell_to_input('H<sub>2</sub>O', with_pango=True), 'H_{2}O')
		self.assertEqual(CellFormatReplacer.input_to_cell('__mark__ H_{2}O', with_pango=True),
						 '<span background="yellow">mark</span> H<sub>2</sub>O')

class TestTableColumnNegativeAndLargeNumbers(tests.TestCase):
	'''Clicking table columns should sort large numbers and negative numbers numerically, not alphabetically'''
	TEST_COLUMN_VALUES = [
		'20480',
		'40960',
		'-1',
		'-200000',
		'1.42',
		'100900000000000000000000000000000000000000000000000000000000000000000',
		'5924.995',
	]

	def _sorted_column(self, values, reverse=False):
		from zim.plugins.tableeditor import cell_sort_key
		return sorted(values, key=cell_sort_key, reverse=reverse)

	def testAscendingTableColumn(self):
		expected = [
			'-200000',
			'-1',
			'1.42',
			'5924.995',
			'20480',
			'40960',
			'100900000000000000000000000000000000000000000000000000000000000000000',
		]
		result = self._sorted_column(self.TEST_COLUMN_VALUES)
		self.assertEqual(result, expected)

	def testDescendingTableColumn(self):
		expected = [
			'100900000000000000000000000000000000000000000000000000000000000000000',
			'40960',
			'20480',
			'5924.995',
			'1.42',
			'-1',
			'-200000',
		]
		result = self._sorted_column(self.TEST_COLUMN_VALUES, reverse=True)
		self.assertEqual(result, expected)


class TestTableCellSortKey(tests.TestCase):
	'''Test that the table editor cell sort key orders negative numbers, large
	numbers and decimals numerically, while text cells keep the natural order.'''

	def testNumericStringsSortNumerically(self):
		from zim.plugins.tableeditor import cell_sort_key
		values = ['10', '3', '100', '-1', '5924.995', '-200000', '1.42', '20480']
		self.assertEqual(
			sorted(values, key=cell_sort_key),
			['-200000', '-1', '1.42', '3', '10', '100', '5924.995', '20480'])

	def testMixedTextAndNumberCells(self):
		# cell_sort_key partitions a cell into a numeric group and a text group
		# (see its docstring): all numbers are ordered numerically and come
		# before all text cells, which keep their natural string order. So the
		# numbers '3' and '10' (in numeric order) precede the text '1st', '2nd'.
		from zim.plugins.tableeditor import cell_sort_key
		values = ['2nd', '1st', '10', '3']
		self.assertEqual(sorted(values, key=cell_sort_key), ['3', '10', '1st', '2nd'])
