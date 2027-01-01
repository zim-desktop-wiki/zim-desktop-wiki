
# Copyright 2008-2012 Jaap Karssenberg <jaap.karssenberg@gmail.com>

'''Test cases for the zim.formats module.'''




import tests

from zim.formats import *
from zim.parse.links import is_url_link
from zim.parse.tokenlist import skip_to_end_token, tokens_to_text, filter_token
from zim.notebook import Path
from zim.templates import Template


class TestFormatMixin(object):
	'''Mixin for testing formats, uses data in C{tests/data/formats/}'''

	reference_xml = tests.TEST_DATA_FOLDER.file('formats/parsetree.xml').read().rstrip('\n')

	reference_data = {
		'wiki': 'wiki.txt',
		'plain': 'plain.txt',
		'html': 'export.html',
		'latex': 'export.tex',
		'markdown': 'export.markdown',
		'markdown-native': 'markdown.md',
		'reST': 'export.rst',
	}

	def testFormatInfo(self):
		for key in ('name', 'desc', 'mimetype', 'extension'):
			self.assertIsInstance(self.format.info[key], str,
				msg='Invalid key "%s" in format info' % key)

		for key in ('native', 'import', 'export'):
			self.assertIsInstance(self.format.info[key], bool,
				msg='Invalid key "%s" in format info' % key)

		if self.format.info['native'] or self.format.info['import']:
			self.assertTrue(hasattr(self.format, 'Parser'))

		if self.format.info['native'] or self.format.info['export']:
			self.assertTrue(hasattr(self.format, 'Dumper'))

	def getReferenceData(self, name=None):
		'''Returns reference data from C{tests/data/formats/} for the
		format being tested.
		'''
		name = name if name else self.format.info['name']
		assert name in self.reference_data, 'No reference data for format "%s"' % name
		basename = self.reference_data[name]
		text = tests.TEST_DATA_FOLDER.file('formats/' + basename).read()

		# No absolute paths ended up in reference
		pwd = tests.ZIM_SRC_FOLDER
		self.assertFalse(pwd.path in text, 'Absolute path ended up in reference')
		self.assertFalse(pwd.userpath in text, 'Absolute path ended up in reference')

		return text

	def getDumper(self):
		linker = StubLinker(tests.TEST_DATA_FOLDER.folder('formats'))
		return self.format.Dumper(linker=linker)

	def testFormat(self):
		'''Test if formats supports full syntax
		Uses data in C{tests/data/formats} as reference data.
		'''
		# Dumper
		wanted = self.getReferenceData()
		reftree = tests.new_parsetree_from_xml(self.reference_xml)
		dumper = self.getDumper()
		result = ''.join(dumper.dump(reftree))
		#~ print('\n' + '>'*80 + '\n' + result + '\n' + '<'*80 + '\n')
		self.assertMultiLineEqual(result, wanted)
		#import ipdb; ipdb.set_trace()
		self.assertNoTextMissing(result, reftree)

		# Check that dumper did not modify the tree
		self.assertMultiLineEqual(reftree.tostring(), self.reference_xml)

		# partial dumper
		parttree = tests.new_parsetree_from_xml("<?xml version='1.0' encoding='utf-8'?>\n<zim-tree>try these <strong>bold</strong>, <emphasis>italic</emphasis></zim-tree>")
		result = ''.join(dumper.dump(parttree))
		#~ print(">>>%s<<<" % result)
		self.assertFalse(result.endswith('\n')) # partial should not end with "\n"

		# Parser
		if not hasattr(self.format, 'Parser'):
			return
		parser = self.format.Parser()
		result = parser.parse(wanted)
		if self.format.info['native']:
			my_reference_xml = self.hackRoundtripReference(self.reference_xml)
			self.assertMultiLineEqual(result.tostring(filter_private_attrib=True), my_reference_xml)
		else:
			self.assertTrue(len(result.tostring().splitlines()) > 10)
				# Quick check that we got back *something*
			string = ''.join(dumper.dump(result))
				# now we may have loss of formatting, but text should all be there
				#~ print('\n' + '>'*80 + '\n' + string + '\n' + '<'*80 + '\n')
			self.assertNoTextMissing(string, reftree)

	def hackRoundtripReference(self, xml):
		return xml

	_nonalpha_re = re.compile(r'\W')

	def assertNoTextMissing(self, text, tree):
		'''Assert that no plain text from C{tree} is missing in C{text}
		intended to make sure that even for lossy formats all information
		is preserved.
		'''
		# TODO how to handle objects ??
		assert isinstance(text, str)

		def check_text(wanted, offset):
			if not wanted:
				return

			wanted = self._nonalpha_re.sub(' ', wanted)
			# Non-alpha chars may be replaced with escapes
			# so no way to hard test them

			if wanted.isspace():
				return

			for piece in wanted.strip().split():
				# ~ print("| >>%s<< @ offset %i" % (piece, offset))
				try:
					start = text.index(piece, offset)
				except ValueError:
					self.fail('Could not find text piece "%s" in text after offset %i\n>>>%s<<<' % (
						piece, offset, text[offset:offset + 100]))
				else:
					offset = start + len(piece)

			return offset

		offset = 0
		token_iter = tree.iter_tokens()
		for t in token_iter:
			if t[0] == TEXT:
				offset = check_text(t[1], offset)
			elif t[0] == IMAGE:
				skip_to_end_token(token_iter, IMAGE) # img text is optional
			else:
				pass

	def assertParseEquals(self, text, xml):
		xml = '<?xml version=\'1.0\' encoding=\'utf-8\'?>\n<zim-tree>%s</zim-tree>' % xml
		tree = self.format.Parser().parse(text)
		self.assertEqual(tree.tostring(), xml, 'Parsing: %r' % text)

	def assertDumpEquals(self, xml, text):
		myxml = '<?xml version=\'1.0\' encoding=\'utf-8\'?>\n<zim-tree>%s</zim-tree>' % xml
		tree = ParseTree().fromstring(myxml)
		lines = self.format.Dumper().dump(tree)
		self.assertEqual(''.join(lines), text, 'Dumping: %r' % xml)

	def assertParseAndDumpEquals(self, text, xml):
		self.assertParseEquals(text, xml)
		self.assertDumpEquals(xml, text)


class TestListFormats(tests.TestCase):

	def runTest(self):
		for name, desc in list_formats(NATIVE_FORMAT):
			format = get_format(name)
			self.assertTrue(format.info['native'])

		for name, desc in list_formats(EXPORT_FORMAT):
			format = get_format(name)
			self.assertTrue(format.info['export'])

		for name, desc in list_formats(TEXT_FORMAT):
			format = get_format(name)
			self.assertTrue(format.info['export'])
			self.assertTrue(format.info['mimetype'].startswith('text/'))


class TestParseTree(tests.TestCase):

	def setUp(self):
		self.xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree>
<h level="1">Head 1
</h><h level="2">Head 2
</h><h level="3">Head 3
</h><h level="2">Head 4
</h><h level="5">Head 5
</h><h level="4">Head 6
</h><h level="5">Head 7
</h><h level="6">Head 8
</h></zim-tree>'''

	def teststring(self):
		'''Test ParseTree.fromstring() and .tostring()'''
		tree = ParseTree()
		r = tree.fromstring(self.xml)
		self.assertEqual(id(r), id(tree)) # check return value
		text = tree.tostring()
		self.assertEqual(text, self.xml)

	def testcleanup_headings(self):
		'''Test ParseTree.cleanup_headings()'''
		tree = ParseTree().fromstring(self.xml)
		wanted = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree>
<h level="2">Head 1
</h><h level="3">Head 2
</h><h level="4">Head 3
</h><h level="3">Head 4
</h><h level="4">Head 5
</h><h level="4">Head 6
</h><h level="4">Head 7
</h><h level="4">Head 8
</h></zim-tree>'''
		tree.cleanup_headings(offset=1, max=4)
		text = tree.tostring()
		self.assertEqual(text, wanted)

	def testGetHeadingText(self):
		tree = ParseTree().fromstring(self.xml)
		self.assertEqual(tree.get_heading_text(), "Head 1")

	def testGetHeadingTextNestedFormat(self):
		xml = '''<?xml version='1.0' encoding='utf-8'?>
		<zim-tree>
		<h level="1">Head 1 <strong>BOLD</strong> <link>URL</link>
		</h><h level="2">Head 2
		</h></zim-tree>
		'''
		tree = ParseTree().fromstring(xml)
		self.assertEqual(tree.get_heading_text(), "Head 1 BOLD URL")

	def testSetHeadingText(self):
		tree = ParseTree().fromstring(self.xml)
		tree.set_heading_text('Foo')
		wanted = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree>
<h level="1">Foo
</h><h level="2">Head 2
</h><h level="3">Head 3
</h><h level="2">Head 4
</h><h level="5">Head 5
</h><h level="4">Head 6
</h><h level="5">Head 7
</h><h level="6">Head 8
</h></zim-tree>'''
		text = tree.tostring()
		self.assertEqual(text, wanted)

	def testExtend(self):
		tree1 = ParseTree().fromstring(self.xml)
		tree2 = ParseTree().fromstring(self.xml)
		tree = tree1 + tree2
		wanted = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree>
<h level="1">Head 1
</h><h level="2">Head 2
</h><h level="3">Head 3
</h><h level="2">Head 4
</h><h level="5">Head 5
</h><h level="4">Head 6
</h><h level="5">Head 7
</h><h level="6">Head 8
</h>
<h level="1">Head 1
</h><h level="2">Head 2
</h><h level="3">Head 3
</h><h level="2">Head 4
</h><h level="5">Head 5
</h><h level="4">Head 6
</h><h level="5">Head 7
</h><h level="6">Head 8
</h></zim-tree>'''
		text = tree.tostring()
		self.assertEqual(text, wanted)

	def testGetEndsWithNewline(self):
		for xml, newline in (
			('<zim-tree>foo</zim-tree>', False),
			('<zim-tree><strong>foo</strong></zim-tree>', False),
			('<zim-tree><strong>foo</strong>\n</zim-tree>', True),
			('<zim-tree><strong>foo\n</strong></zim-tree>', True),
			('<zim-tree><strong>foo</strong>\n<img src="foo"></img></zim-tree>', False),
			('<zim-tree><li bullet="unchecked-box" indent="0">foo</li></zim-tree>', True),
			('<zim-tree><li bullet="unchecked-box" indent="0"><strong>foo</strong></li></zim-tree>', True),
			('<zim-tree><li bullet="unchecked-box" indent="0"><strong>foo</strong></li></zim-tree>', True),
		):
			tree = ParseTree().fromstring(xml)
			self.assertEqual(tree.get_ends_with_newline(), newline)

	def testReplace(self):
		def replace(elt):
			# level 2 becomes 3
			# level 3 is replaced by text
			# level 4 is removed
			# level 1, 5 and 6 stay as is
			level = int(elt.attrib['level'])
			if level == 2:
				elt.attrib['level'] = 3
				return elt
			elif level == 3:
				return elt.content
			elif level == 4:
				return None
			else:
				return elt
		tree = ParseTree().fromstring(self.xml)
		wanted = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree>
<h level="1">Head 1
</h><h level="3">Head 2
</h>Head 3
<h level="3">Head 4
</h><h level="5">Head 5
</h><h level="5">Head 7
</h><h level="6">Head 8
</h></zim-tree>'''
		newtree = tree.substitute_elements((HEADING,), replace)
		self.assertIsNot(newtree, tree)
		self.assertNotEqual(newtree.tostring(), tree.tostring())
		text = newtree.tostring()
		self.assertEqual(text, wanted)


class TestWhitespaceCleanup(tests.TestCase):

	def runTest(self):
		for input, want in (
			# <b><i><space>foo</i></b> --> <space><b><i>foo</i></b>
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, ' foo'), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, ' '), (STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG)]
			),
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, ' '), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, ' '), (STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG)]
			),
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, '   foo'), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, '   '), (STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG)]
			),

			# <b><space><i>foo</i></b> --> <space><b><i>foo</i></b>
			(
				[(STRONG, None), (TEXT, ' '), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, ' '), (STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG)]
			),

			# <b><i>foo<space></i></b> --> <b><i>foo</i></b><space>
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, 'foo '), (END, EMPHASIS), (END, STRONG)],
				[(STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG), (TEXT, ' ')]
			),

			# <b><i>foo</i><space></b> --> <b><i>foo</i></b><space>
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (TEXT, ' '), (END, STRONG)],
				[(STRONG, None), (EMPHASIS, None), (TEXT, 'foo'), (END, EMPHASIS), (END, STRONG), (TEXT, ' ')]
			),

			# <b><space>foo<i><space>bar</i></b> --> <space><b>foo<space><i>bar</i></b>
			(
				[(STRONG, None), (TEXT, ' foo'), (EMPHASIS, None), (TEXT, ' bar'), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, ' '), (STRONG, None), (TEXT, 'foo'), (TEXT, ' '), (EMPHASIS, None), (TEXT, 'bar'), (END, EMPHASIS), (END, STRONG)]
			),

			# <b><i><space></i></b> --> <space>
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, ' '), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, ' ')]
			),

			# <b><i></i></b> -->  None
			(
				[(STRONG, None), (EMPHASIS, None), (END, EMPHASIS), (END, STRONG)],
				[]
			),

			# <b><i><space><img /></i></b> --> <space><b><i><img /></i></b>
			(
				[(STRONG, None), (EMPHASIS, None), (TEXT, ' '), (IMAGE, {}), (END, IMAGE), (END, EMPHASIS), (END, STRONG)],
				[(TEXT, ' '), (STRONG, None), (EMPHASIS, None), (IMAGE, {}), (END, IMAGE), (END, EMPHASIS), (END, STRONG)]
			),

		):
			got = list(strip_whitespace(iter(input)))
			self.assertEqual(got, want)


class TestTextFormat(tests.TestCase, TestFormatMixin):

	def setUp(self):
		self.format = get_format('plain')


class TestWikiFormat(tests.TestCase, TestFormatMixin):

	def setUp(self):
		self.format = get_format('wiki')

	def testParseHeaderLines(self):
		from zim.formats.wiki import dump_header_lines, parse_header_lines

		text = '''\
Content-Type: text/x-zim-wiki
Wiki-Format: zim 0.4
X-Foo: Some text
	here
Creation-Date: 2010-12-14T14:15:09.134955

Blaat
'''
		body, meta = parse_header_lines(text)
		self.assertEqual(dict(meta), {
			'Content-Type': 'text/x-zim-wiki',
			'Wiki-Format': 'zim 0.4',
			'Creation-Date': '2010-12-14T14:15:09.134955',
			'X-Foo': 'Some text\nhere'
		})
		self.assertEqual(body, 'Blaat\n')

		out = dump_header_lines(meta)
		self.assertEqual(out + '\nBlaat\n', text)

	def testFormattingInsideHeading(self):
		input = "====== heading @foo **bold** ======\n"
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><h level="1">heading <tag name="foo">@foo</tag> <strong>bold</strong>\n</h></zim-tree>'''
		t = self.format.Parser().parse(input)
		self.assertEqual(t.tostring(), xml)
		output = self.format.Dumper().dump(t)
		self.assertEqual(output, input.splitlines(True))

	def testNoFormattingInsideVerbatim(self):
		input = "test 1 2 3 ''code here **not bold!**''\n"
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p>test 1 2 3 <code>code here **not bold!**</code>\n</p></zim-tree>'''
		t = self.format.Parser().parse(input)
		self.assertEqual(t.tostring(), xml)

	def testUnicodeBullet(self):
		'''Test support for unicode bullets in source'''
		input = '''\
A list
• foo
	• bar
	• baz
'''
		text = '''\
A list
* foo
	* bar
	* baz
'''
		tree = self.format.Parser().parse(input)
		#~ print tree.tostring()
		output = self.format.Dumper().dump(tree)
		self.assertEqual(''.join(output), text)

	def testLink(self):
		'''Test iterator function for link'''
		# + check for bugs in link encoding
		text = '[[FooBar]] [[Foo|]] [[|Foo]] [[||]]'
		tree = self.format.Parser().parse(text)
		#~ print tree.tostring()
		found = 0
		for href in tree.iter_href():
			found += 1
		self.assertEqual(found, 2) # only unique href are processed

	def testNoURLWithinLink(self):
		# Ensure nested URL is not parsed
		text = '[[http://link.com/23060.html|//http://link.com/23060.html//]]'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><link href="http://link.com/23060.html"><emphasis>http://link.com/23060.html</emphasis></link></p></zim-tree>'''
		tree = self.format.Parser().parse(text)
		self.assertEqual(tree.tostring(), xml)

	def testBackwardVerbatim(self):
		'''Test backward compatibility for wiki format'''
		input = '''\
test 1 2 3

	Some Verbatim block
	here ....

test 4 5 6
'''
		wanted = '''\
test 1 2 3

\'''
	Some Verbatim block
	here ....
\'''

test 4 5 6
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p>test 1 2 3
</p>
<pre>	Some Verbatim block
	here ....
</pre>
<p>test 4 5 6
</p></zim-tree>'''
		t = self.format.Parser(version='Unknown').parse(input)
		self.assertEqual(t.tostring(), xml)
		output = self.format.Dumper().dump(t)
		self.assertEqual(output, wanted.splitlines(True))

	def testBackwardURLParsing(self):
		input = 'Old link: http://///foo.com\n'
		wanted = 'Old link: [[http://///foo.com]]\n'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p>Old link: <link href="http://///foo.com">http://///foo.com</link>
</p></zim-tree>'''

		t = self.format.Parser(version='zim 0.4').parse(input)
		self.assertEqual(t.tostring(), xml)
		output = self.format.Dumper().dump(t)
		self.assertEqual(output, wanted.splitlines(True))

	def testIndent(self):
		# Test some odditied pageview can give us
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><div indent="0">foo</div>
<div indent="0">bar</div>
<div indent="1">sub list</div>
<div indent="1">here</div>
<div indent="0">hmmm</div>
</zim-tree>'''
		wanted = '''\
foo
bar
	sub list
	here
hmmm
'''
		tree = ParseTree()
		tree.fromstring(xml)
		text = ''.join(self.format.Dumper().dump(tree))
		self.assertEqual(text, wanted)

	def testStringEscapeDoesNotGetEvaluated(self):
		text = "this is not a newline: \\name\n This is not a tab: \\tab \n"
		tree = self.format.Parser().parse(text)
		#~ print tree.tostring()
		output = self.format.Dumper().dump(tree)
		self.assertEqual(''.join(output), text)

	def testGFMAutolinks(self):
		text = 'Test 123 www.google.com/search?q=Markup+(business))) 456'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p>Test 123 <link href="www.google.com/search?q=Markup+(business)">www.google.com/search?q=Markup+(business)</link>)) 456</p></zim-tree>'''
		t = self.format.Parser().parse([text])
		self.assertEqual(t.tostring(), xml)

	def testMatchingLinkBrackets(self):
		text = '[[[foo]]] [[[bar[baz]]]'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p>[<link href="foo">foo</link>] [<link href="bar[baz]">bar[baz]</link></p></zim-tree>'''
		t = self.format.Parser().parse([text])
		self.assertEqual(t.tostring(), xml)

	def testNoNestedURLs(self):
		text = '[[http://example.com|example@example.com]]'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><link href="http://example.com">example@example.com</link></p></zim-tree>'''
		t = self.format.Parser().parse([text])
		self.assertEqual(t.tostring(), xml)

	def testNoNestedLinks(self):
		text = '[[http://example.com|[[example@example.com]]]]'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><link href="http://example.com">[[example@example.com]]</link></p></zim-tree>'''
		t = self.format.Parser().parse([text])
		self.assertEqual(t.tostring(), xml)

	def testLinkWithFormatting(self):
		text = '[[http://example.com| //Example// ]]' # spaces are crucial in this example - see issue #1306
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><link href="http://example.com"> <emphasis>Example</emphasis> </link></p></zim-tree>'''
		t = self.format.Parser().parse([text])
		self.assertEqual(t.tostring(), xml)

	def testAnchor(self):
		text = '{{id: test}}'
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><anchor name="test" /></p></zim-tree>'''
		tree = self.format.Parser().parse(text)
		self.assertEqual(tree.tostring(), xml)

	def testUnicodeSpecial(self):
		text = '''
		1. Some list item\u2029 with stray PARAGRAPH SEPARATOR
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree>
<p><ol indent="2" start="1"><li>Some list item  with stray PARAGRAPH SEPARATOR
</li></ol></p></zim-tree>'''
		tree = self.format.Parser().parse(text)
		self.assertEqual(tree.tostring(), xml)

	def testMissingNewline(self):
		# Partial content e.g. from copy-paste can miss trailing newline
		# for all BLOCK_LEVEL tags, need to be handled sane way on dump and parse
		input = {
			PARAGRAPH: ('<p>text 123</p>', 'text 123'),
			VERBATIM_BLOCK: ('<pre>text 123</pre>', "'''\ntext 123\n'''\n"),
			HEADING: ('<h level="3">text</h>', '==== text ====\n'),
			BLOCK: ('<p><div indent="1">text</div></p>', '\ttext'),
			LISTITEM: ('<p><ul><li bullet="*">text</li></ul></p>', '* text')
		}

		for tag in BLOCK_LEVEL:
			xml, wanted = input[tag]
			xml = "<?xml version='1.0' encoding='utf-8'?>\n<zim-tree>%s</zim-tree>" % xml
			tree = ParseTree().fromstring(xml)
			wiki = self.format.Dumper().dump(tree)
			self.assertEqual(''.join(wiki), wanted)
			if tag in (HEADING, VERBATIM_BLOCK):
				# These cannot retain the newline due to wiki formatting
				newtree = self.format.Parser().parse(wiki)
				self.assertEqual(newtree.tostring().replace('\n</', '</'), xml)
			else:
				newtree = self.format.Parser().parse(wiki)
				self.assertEqual(newtree.tostring(), xml)


class TestWikiListParsing(tests.TestCase):

	def setUp(self):
		self.format = get_format('wiki')

	def assertListParsing(self, text, xml, wanted=None):
		if wanted is None:
			wanted = text

		tree = self.format.Parser().parse(text)
		self.assertEqual(tree.tostring(), xml)

		lines = self.format.Dumper().dump(tree)
		result = ''.join(lines)
		#~ print('>>>\n' + result + '<<<')
		self.assertEqual(result, wanted)

		# Ensure round trip for topLevelLists() & reverseTopLevelLists()
		newtree = ParseTree.new_from_tokens(tree.iter_tokens())
		self.assertEqual(newtree.tostring(), xml)

	def testBulletList(self):
		text = '''\
* foo
* bar
	* sub list
	* here
		* etc
* hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul><li bullet="*">foo
</li><li bullet="*">bar
</li><ul><li bullet="*">sub list
</li><li bullet="*">here
</li><ul><li bullet="*">etc
</li></ul></ul><li bullet="*">hmmm
</li></ul></p></zim-tree>'''
		self.assertListParsing(text, xml)

	def testNumberedList(self):
		text = '''\
1. foo
2. bar
	a. sub list
	b. here
3. hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ol start="1"><li>foo
</li><li>bar
</li><ol start="a"><li>sub list
</li><li>here
</li></ol><li>hmmm
</li></ol></p></zim-tree>'''
		self.assertListParsing(text, xml)

	def testNumberedListCapitals(self):
		text = '''\
A. foo
B. bar
C. hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ol start="A"><li>foo
</li><li>bar
</li><li>hmmm
</li></ol></p></zim-tree>'''
		self.assertListParsing(text, xml)

	def testNumberedListStartingNumber(self):
		text = '''\
10. foo
11. bar
12. hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ol start="10"><li>foo
</li><li>bar
</li><li>hmmm
</li></ol></p></zim-tree>'''
		self.assertListParsing(text, xml)

	def testInconsistentListBulletCheckbox(self):
		text = '''\
* foo
[ ] bar
* dus
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul><li bullet="*">foo
</li><li bullet="unchecked-box">bar
</li><li bullet="*">dus
</li></ul></p></zim-tree>'''
		wanted = '''\
* foo
[ ] bar
* dus
'''
		self.assertListParsing(text, xml, wanted)

	def testInconsistentListNumberedBullet(self):
		# Inconsistent lists get broken in multiple lists
		text = '''\
1. foo
4. bar
* hmmm
a. dus
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ol start="1"><li>foo
</li><li>bar
</li></ol><ul><li bullet="*">hmmm
</li></ul><ol start="a"><li>dus
</li></ol></p></zim-tree>'''
		wanted = '''\
1. foo
2. bar
* hmmm
a. dus
'''
		self.assertListParsing(text, xml, wanted)

	def testInconsistentListBulletNumbered(self):
		text = '''\
* foo
4. bar
a. hmmm
* dus
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul><li bullet="*">foo
</li></ul><ol start="4"><li>bar
</li><li>hmmm
</li></ol><ul><li bullet="*">dus
</li></ul></p></zim-tree>'''
		wanted = '''\
* foo
4. bar
5. hmmm
* dus
'''
		self.assertListParsing(text, xml, wanted)

	def testInconsistentSubListBreaksList(self):
		text = '''\
* parent
	* foo
	4. bar
	a. hmmm
	* dus
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul><li bullet="*">parent
</li><ul><li bullet="*">foo
</li></ul><ol start="4"><li>bar
</li><li>hmmm
</li></ol><ul><li bullet="*">dus
</li></ul></ul></p></zim-tree>'''
		wanted = '''\
* parent
	* foo
	4. bar
	5. hmmm
	* dus
'''
		self.assertListParsing(text, xml, wanted)

	def testBulletListWithNumberedSubList(self):
		text = '''\
* foo
* bar
	1. sub list
	2. here
* hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul><li bullet="*">foo
</li><li bullet="*">bar
</li><ol start="1"><li>sub list
</li><li>here
</li></ol><li bullet="*">hmmm
</li></ul></p></zim-tree>'''
		self.assertListParsing(text, xml)

	def testIndentedList(self):
		text = '''\
	* foo
	* bar
		1. sub list
		2. here
	* hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul indent="1"><li bullet="*">foo
</li><li bullet="*">bar
</li><ol start="1"><li>sub list
</li><li>here
</li></ol><li bullet="*">hmmm
</li></ul></p></zim-tree>'''
		self.assertListParsing(text, xml)

	def testDoubleIndentSublistCleanup(self):
		# Double indent sub-list - clean up automatically
		text = '''\
* foo
* bar
		1. sub list
		2. here
	3. half jump back is same level
* hmmm
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p><ul><li bullet="*">foo
</li><li bullet="*">bar
</li><ol start="1"><li>sub list
</li><li>here
</li><li>half jump back is same level
</li></ol><li bullet="*">hmmm
</li></ul></p></zim-tree>'''
		wanted = '''\
* foo
* bar
	1. sub list
	2. here
	3. half jump back is same level
* hmmm
'''
		self.assertListParsing(text, xml, wanted)

	def testNotAList(self):
		text = '''\
foo.
dus ja.
1.3
'''
		xml = '''\
<?xml version='1.0' encoding='utf-8'?>
<zim-tree><p>foo.
dus ja.
1.3
</p></zim-tree>'''
		self.assertListParsing(text, xml)


class TestHtmlFormat(tests.TestCase, TestFormatMixin):

	def setUp(self):
		self.format = get_format('html')

	def testEncoding(self):
		'''Test HTML encoding'''
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(PARAGRAPH, None, '<foo>"foo" & "bar"</foo>\n')
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()
		html = self.format.Dumper(linker=StubLinker()).dump(tree)
		self.assertEqual(''.join(html),
			'<p>\n&lt;foo&gt;"foo" &amp; "bar"&lt;/foo&gt;\n</p>\n')

	# TODO add test using http://validator.w3.org

	def testEmptyLines(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(HEADING, {'level': 1}, 'head1\n')
		builder.text('\n\n')
		builder.append(HEADING, {'level': 2}, 'head2\n')
		builder.text('\n')
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()

		html = self.format.Dumper(
			linker=StubLinker(),
			template_options={'empty_lines': 'default'}
		).dump(tree)
		self.assertEqual(''.join(html),
			'<h1>head1<a id="head1" class="h_anchor"></a></h1>\n'
			'<br>\n'
			'<br>\n'
			'<h2>head2<a id="head2" class="h_anchor"></a></h2>\n'
			'<br>\n'
		)

		for option in ('remove', 'Remove'):
			# test also case sensitivity
			html = self.format.Dumper(
				linker=StubLinker(),
				template_options={'empty_lines': option}
			).dump(tree)
			self.assertEqual(''.join(html),
				'<h1>head1<a id="head1" class="h_anchor"></a></h1>\n'
				'\n\n'
				'<h2>head2<a id="head2" class="h_anchor"></a></h2>\n'
				'\n'
			)

	def testLineBreaks(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(PARAGRAPH, None,
			'bla bla bla\n'
			'bla bla bla\n'
		)
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()

		html = self.format.Dumper(
			linker=StubLinker(),
			template_options={'line_breaks': 'default'}
		).dump(tree)
		self.assertEqual(''.join(html),
			'<p>\n'
			'bla bla bla<br>\n'
			'bla bla bla\n'
			'</p>\n'
		)

		html = self.format.Dumper(
			linker=StubLinker(),
			template_options={'line_breaks': 'remove'}
		).dump(tree)
		self.assertEqual(''.join(html),
			'<p>\n'
			'bla bla bla\n'
			'bla bla bla\n'
			'</p>\n'
		)



class TestMarkdownFormat(tests.TestCase, TestFormatMixin):

	def setUp(self):
		self.format = get_format('markdown')

	def testFormat(self):
		# Override: markdown is both native and export format.
		# The standard testFormat dumps with linker (export mode) then
		# expects native XML round-trip on parse-back. This does not hold
		# because linker-resolved links don't map back to internal hrefs.
		# So we test export dump and parser separately.

		# 1. Dump with linker and verify all text is present
		reftree = tests.new_parsetree_from_xml(self.reference_xml)
		linker = StubLinker(tests.TEST_DATA_FOLDER.folder('formats'))
		dumper = self.format.Dumper(linker=linker)
		result = ''.join(dumper.dump(reftree))
		self.assertNoTextMissing(result, reftree)

		# Check that dumper did not modify the tree
		self.assertMultiLineEqual(reftree.tostring(), self.reference_xml)

		# 2. Partial dumper
		parttree = tests.new_parsetree_from_xml(
			"<?xml version='1.0' encoding='utf-8'?>\n"
			"<zim-tree>try these <strong>bold</strong>, "
			"<emphasis>italic</emphasis></zim-tree>"
		)
		result2 = ''.join(dumper.dump(parttree))
		self.assertFalse(result2.endswith('\n'))

		# 3. Parser: parse export output and verify text round-trip
		parser = self.format.Parser()
		tree = parser.parse(result)
		self.assertTrue(len(tree.tostring().splitlines()) > 10)
		string = ''.join(dumper.dump(tree))
		self.assertNoTextMissing(string, reftree)


class TestMarkdownNativeFormat(tests.TestCase, TestFormatMixin):
	'''Tests for Markdown as native storage format (without linker).'''

	def setUp(self):
		self.format = get_format('markdown')

	def getReferenceData(self, name=None):
		# Overload to ensure we get native version
		return TestFormatMixin.getReferenceData(self, name='markdown-native')

	def getDumper(self):
		# Overload to ensure we get native version - HACK native is detected by precense linker
		return self.format.Dumper(linker=None)

	def hackRoundtripReference(self, xml):
		return xml.replace(
			# HACK 1 - para broken by list indenting since we parse indent (blockquote) before para - fix with "toplevel lists"
			'<p>Indented list:\n<ul indent="1"><li bullet="*">item 1',
			'<p>Indented list:\n</p><p><ul indent="1"><li bullet="*">item 1'
		).replace(
			# HACK 2 - nesting bold and italic not parsed correctly - due to regex parsing with same symbol "*" - fix is to do parser according to commonmark appendix
			'normal <strike>strike  <strong>nested bold</strong> middle of the text <emphasis>italic <link href="https://example.org">link</link></emphasis> yet another text <strong>another bold <emphasis>yet another italic</emphasis></strong></strike> normal2',
			'normal <strike>strike  <strong>nested bold</strong> middle of the text <emphasis>italic <link href="https://example.org">link</link></emphasis> yet another text <strong>another bold *yet another italic</strong>*</strike> normal2',
		)

	def testFormatInfo(self):
		self.assertTrue(self.format.info['native'])
		self.assertTrue(self.format.info['import'])
		self.assertTrue(self.format.info['export'])
		self.assertEqual(self.format.info['extension'], 'md')

	def testFencedCodeBlocks(self):
		# Include test without final line break for end-of-file situation
		# Include various cases with and without info string
		for input, expect, output in (
			('```\ndef hello():\n    pass\n```', VERBATIM_BLOCK, ''),
			('~~~\ndef hello():\n    pass\n~~~', VERBATIM_BLOCK, ''),
			('``` python\ndef hello():\n    pass\n```', OBJECT, ''),
			('~~~python\ndef hello():\n    pass\n~~~', OBJECT, '~~~ python\ndef hello():\n    pass\n~~~'),
			('~~~ python {.numberLines}\ndef hello():\n    pass\n~~~', OBJECT, ''),
			('~~~python {.numberLines test=True}\ndef hello():\n    pass\n~~~', OBJECT, '~~~ python {.numberLines test="True"}\ndef hello():\n    pass\n~~~'),
			('``` python {#myId .numberLines test="True"}\ndef hello():\n    pass\n```', OBJECT, ''),
			('```python {#myId}\ndef hello():\n    pass\n```', OBJECT, '``` python {#myId}\ndef hello():\n    pass\n```'),
			('~~~ {.code lang="python"}\ndef hello():\n    pass\n~~~', OBJECT, '~~~ python\ndef hello():\n    pass\n~~~'),
			('~~~ {code lang="python"}\ndef hello():\n    pass\n~~~', OBJECT, '~~~ python\ndef hello():\n    pass\n~~~'),
			('~~~ {code lang="python" id=myId}\ndef hello():\n    pass\n~~~', OBJECT, '~~~ python {#myId}\ndef hello():\n    pass\n~~~'),
			('~~~ {code: lang="python"}\ndef hello():\n    pass\n~~~', OBJECT, '~~~ python\ndef hello():\n    pass\n~~~'),
			('~~~ python\n~~~\n', OBJECT, ''), # emptty block
		):
			output = output.strip() or input.strip()
			parser = self.format.Parser()
			dumper = self.format.Dumper()

			for myinput in (input, input + '\n'):
				tree = parser.parse(myinput)
				text = tokens_to_text(filter_token(tree.iter_tokens(), expect))
				self.assertNotIn('def hello', text)
					# Content does not appear after filtering out expected block type (VERBATIM_BLOCK or OBJECT)
				result = ''.join(dumper.dump(tree))
				self.assertEqual(result.strip(), output)
					# Info line etc. preserved

	def testFencedCodeBlocksInfoString(self):
		parser = self.format.MarkdownParser()
		dumper = self.format.Dumper()
		for info, attrib in (
			('python', {'type': 'code', 'lang': 'python'}),
			('python {#myid}', {'type': 'code', 'lang': 'python', 'id': 'myid'}),
			('python {#myid attr=value}', {'type': 'code', 'lang': 'python', 'id': 'myid', 'attr': 'value'}),
			('{object: lang=python}', {'type': 'object', 'lang': 'python'}),
			('{.object lang=python}', {'type': 'object', 'lang': 'python'}),
			('{object lang=python #myid}', {'type': 'object', 'lang': 'python', 'id': 'myid'}),
			('{.object .style .klass}', {'type': 'object', 'class': 'style klass'})
		):
			self.assertEqual(parser.parse_info_string(info), attrib)
			new_info = dumper.dump_info_string(attrib)
			self.assertEqual(parser.parse_info_string(new_info), attrib) # roundtrip

	def testDumpFencedCodeBlocks(self):
		# Test what happens if the block contains a fence sequence
		dumper = self.format.Dumper()
		for code, fence, result in (
			("foo\n```sdfsd```\n", "```", "``````"),
			("foo\n`sdfsd`\n", "```", "```"),
			("foo\n```sdfsd```\n", "~~~", "~~~"),
			("``````\n```\n", "```", "`````````"),
			("foo\n  ```\n", "```", "``````"),
		):
			for strings in ([code], code.splitlines(True)):
				with self.subTest(code=code, strings=strings):
					self.assertEqual(dumper._find_fence(strings, fence), result)

	def testFencedCodeContentRoundTrip(self):
		for fence in ('```', '~~~'):
			for code in (
				'example\n',
				'example\n' + fence + '\ntail\n',
				fence * 2 + '\nexample\n' + fence + '\ntail\n',
				'example\n  ' + fence + '\ntail\n',
			):
				with self.subTest(fence=fence, code=code):
					tree = ParseTree().fromstring('<zim-tree><pre _fence="%s">%s</pre></zim-tree>' % (fence, code))
					output = ''.join(self.format.Dumper().dump(tree))
					roundtrip = self.format.Parser().parse(output)
					blocks = list(roundtrip.iter_elements(VERBATIM_BLOCK))
					self.assertEqual(len(blocks), 1)
					self.assertEqual(tokens_to_text(blocks[0].content), code)
					self.assertFalse(list(roundtrip.iter_elements(PARAGRAPH)))

	def testObjects(self):
		# Test dumping and parsing of objects
		for markdown, xml in (
			('``` python\ntest 123\n```\n', '<object _fence="```" lang="python" type="code">test 123\n</object>'),
			('~~~ {.unknownobject key="value"}\ntest 123\n~~~\n', '<object _fence="~~~" key="value" type="unknownobject">test 123\n</object>')
		):
			self.assertParseAndDumpEquals(markdown, xml)

	def testParseHeadings(self):
		input = '# Heading 1\n\n## Heading 2\n\n### Heading 3\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<h level="1">Heading 1\n</h>', xml)
		self.assertIn('<h level="2">Heading 2\n</h>', xml)
		self.assertIn('<h level="3">Heading 3\n</h>', xml)

	def testHeadingTrailingHashes(self):
		parser = self.format.Parser()
		dumper = self.format.Dumper()
		for source, heading, expected in (
			('# C#\n', 'C#', '# C#\n'),
			('## Topic##\n', 'Topic##', '## Topic##\n'),
			('###### Tag#  \n', 'Tag#', '###### Tag#\n'),
			('# C# ###\n', 'C#', '# C#\n'),
			('## Heading ##\n', 'Heading', '## Heading\n'),
			('### Heading\t#  \n', 'Heading', '### Heading\n'),
			('# Release #42\n', 'Release #42', '# Release #42\n'),
		):
			with self.subTest(source=source):
				tree = parser.parse(source)
				self.assertEqual(tree.get_heading_text(), heading)
				output = ''.join(dumper.dump(tree))
				self.assertEqual(output, expected)
				self.assertEqual(parser.parse(output).tostring(), tree.tostring())

	def testParseTripleAsteriskStrongEmphasis(self):
		markdown = 'An ***example***\n'
		parser = self.format.Parser()
		tree = parser.parse(markdown)
		xml = tree.tostring()
		self.assertIn('<strong><emphasis>example</emphasis></strong>', xml)
		output = ''.join(self.format.Dumper().dump(tree))
		self.assertEqual(output, markdown)
		self.assertEqual(parser.parse(output).tostring(), xml)

	def testInlineCodeBackticks(self):
		for markdown, code in (
			('`code`', 'code'),
			('``a`b``', 'a`b'),
			('```a``b```', 'a``b'),
			('`` `code` ``', '`code`'),
			('`` ` ``', '`'),
			('`  code  `', ' code '),
			('`   `', '   '),
		):
			with self.subTest(markdown=markdown):
				self.assertParseAndDumpEquals(markdown + '\n', '<p><code>%s</code>\n</p>' % code)

	def testInlineCodeBackticksInLink(self):
		self.assertParseAndDumpEquals(
			'[``a`b``](https://example.org)\n',
			'<p><link href="https://example.org"><code>a`b</code></link>\n</p>'
		)

	def testParseFormatting(self):
		input = '**bold** *italic* ~~strike~~ `code` __mark__ ~sub~ ^sup^\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<strong>bold</strong>', xml)
		self.assertIn('<emphasis>italic</emphasis>', xml)
		self.assertIn('<strike>strike</strike>', xml)
		self.assertIn('<code>code</code>', xml)
		self.assertIn('<mark>mark</mark>', xml)
		self.assertIn('<sub>sub</sub>', xml)
		self.assertIn('<sup>sup</sup>', xml)

	def testParseTags(self):
		input = 'Some text @foo @bar more text\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<tag name="foo">@foo</tag>', xml)
		self.assertIn('<tag name="bar">@bar</tag>', xml)

	def testParseAnchors(self):
		input = '{#myanchor}\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<anchor name="myanchor"', xml)

	def testParseBulletList(self):
		input = '- item 1\n- item 2\n    - sub item\n- item 3\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<ul>', xml)
		self.assertIn('bullet="*"', xml)
		self.assertIn('item 1', xml)
		self.assertIn('item 2', xml)
		self.assertIn('sub item', xml)

	def testParseCheckboxList(self):
		input = '- [ ] unchecked\n- [x] checked\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('bullet="unchecked-box"', xml)
		self.assertIn('bullet="xchecked-box"', xml)

	def testParseNumberedList(self):
		input = '1. first\n2. second\n3. third\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<ol', xml)

	def testParseTable(self):
		input = '| H1 | H2 |\n|---|---|\n| A | B |\n| C | D |\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<table', xml)
		self.assertIn('<th>H1</th>', xml)
		self.assertIn('<td>', xml)

	def testParseHorizontalRule(self):
		input = '---\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<line />', xml)

	def testDumperHeadings(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(HEADING, {'level': 1}, 'Head 1\n')
		builder.append(HEADING, {'level': 2}, 'Head 2\n')
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()
		dumper = self.format.Dumper()
		result = ''.join(dumper.dump(tree))
		self.assertIn('# Head 1', result)
		self.assertIn('## Head 2', result)

	def testDumperFormatting(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.start(PARAGRAPH)
		builder.append(STRONG, {}, 'bold')
		builder.text(' ')
		builder.append(EMPHASIS, {}, 'italic')
		builder.text('\n')
		builder.end(PARAGRAPH)
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()
		dumper = self.format.Dumper()
		result = ''.join(dumper.dump(tree))
		self.assertIn('**bold**', result)
		self.assertIn('*italic*', result)

	def testDumperLineBreaks(self):
		def dump(tree, option='hard', linker=True):
			dumper = self.format.Dumper(
				linker=StubLinker() if linker else None,
				template_options={'line_breaks': option}
			)
			return ''.join(dumper.dump(tree))

		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(HEADING, {'level': 1}, 'Head\n')
		builder.append(PARAGRAPH, None,
			'bla bla bla\n'
			'bla bla bla\n'
		)
		builder.start(PARAGRAPH)
		builder.append(VERBATIM, {}, 'code\ncode')
		builder.text('\n')
		builder.end(PARAGRAPH)
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()

		# Default output and native output are unchanged, even
		# if the option is set without an export linker. The
		# final newline of a paragraph is a separator, so with
		# "hard" only the break between the two lines is marked
		# and verbatim text is left alone.
		self.assertEqual(dump(tree, 'default'),
			'# Head\n'
			'bla bla bla\n'
			'bla bla bla\n'
			'`code\ncode`\n'
		)
		self.assertEqual(dump(tree, 'hard', linker=False),
			dump(tree, 'default'))
		self.assertEqual(dump(tree, 'hard'),
			'# Head\n'
			'bla bla bla  \n'
			'bla bla bla\n'
			'`code\ncode`\n'
		)

		# The break after a formatted, link, image or verbatim
		# element is a lone newline token, it still counts as a
		# line break in the paragraph.
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		for tag, attrib, text in (
			(STRONG, {}, 'bold'),
			(LINK, {'href': 'https://example.org'}, 'link'),
			(IMAGE, {'src': './img.png', 'alt': 'img'}, None),
			(VERBATIM, {}, 'code\ncode'),
		):
			builder.start(PARAGRAPH)
			if text is None:
				builder.start(tag, attrib)
				builder.end(tag)
			else:
				builder.append(tag, attrib, text)
			builder.text('\n')
			builder.text('plain\n')
			builder.end(PARAGRAPH)
			builder.text('\n')
		builder.end(FORMATTEDTEXT)
		self.assertEqual(dump(builder.get_parsetree()),
			'**bold**  \nplain\n'
			'\n'
			'[link](https://example.org)  \nplain\n'
			'\n'
			'![img](./img.png)  \nplain\n'
			'\n'
			'`code\ncode`  \nplain\n'
			'\n'
		)

		# Paragraph boundaries, blank lines and list items are
		# separators, they do not get trailing spaces.
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(PARAGRAPH, None, 'one\ntwo\n')
		builder.text('\n')
		builder.append(PARAGRAPH, None, 'three\n\nfour\n')
		builder.start(PARAGRAPH)
		builder.text('Intro:\n')
		builder.start(BULLETLIST)
		builder.append(LISTITEM, {'bullet': BULLET}, 'item 1\n')
		builder.append(LISTITEM, {'bullet': BULLET}, 'item 2\n')
		builder.end(BULLETLIST)
		builder.end(PARAGRAPH)
		builder.end(FORMATTEDTEXT)
		self.assertEqual(dump(builder.get_parsetree()),
			'one  \ntwo\n'
			'\n'
			'three\n'
			'\n'
			'four\n'
			'Intro:\n'
			'- item 1\n'
			'- item 2\n'
		)

		# Formatting nested in a heading or table cell does not
		# get trailing spaces either.
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.start(HEADING, {'level': 1})
		builder.append(STRONG, {}, 'Head\n')
		builder.end(HEADING)
		builder.start(TABLE, {'aligns': 'left', 'wraps': '0'})
		builder.start(HEADROW)
		builder.start(HEADDATA)
		builder.append(STRONG, {}, 'H\n')
		builder.text('h2')
		builder.end(HEADDATA)
		builder.end(HEADROW)
		builder.start(TABLEROW)
		builder.start(TABLEDATA)
		builder.append(STRONG, {}, 'A\n')
		builder.text('a2')
		builder.end(TABLEDATA)
		builder.end(TABLEROW)
		builder.end(TABLE)
		builder.end(FORMATTEDTEXT)
		result = dump(builder.get_parsetree())
		self.assertIn('# **Head', result)
		self.assertIn('| **H<br>**h2 |', result)
		self.assertIn('| **A<br>**a2 |', result)
		self.assertNotIn('  \n', result)
		self.assertNotIn('  <br>', result)

	def testDumperCheckboxes(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.start(PARAGRAPH)
		builder.start(BULLETLIST)
		builder.append(LISTITEM, {'bullet': UNCHECKED_BOX}, 'todo\n')
		builder.append(LISTITEM, {'bullet': XCHECKED_BOX}, 'done\n')
		builder.end(BULLETLIST)
		builder.end(PARAGRAPH)
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()
		dumper = self.format.Dumper()
		result = ''.join(dumper.dump(tree))
		self.assertIn('[ ]', result)
		self.assertIn('[x]', result)

	def testYAMLFrontMatter(self):
		from zim.formats.markdown import WIKI_FORMAT_VERSION
		input = (
			'---\n'
			'Wiki-Format: "%s"\n'
			'Creation-Date: "2024-01-01"\n'
			'Custom-Header: "test123"\n'
			'...\n'
			'\n'
			'# Hello\n'
			'\n'
			'World\n' % WIKI_FORMAT_VERSION
		)
		parser = self.format.Parser()
		tree = parser.parse(input, file_input=True)
		self.assertEqual(tree.meta.get('Creation-Date'), '2024-01-01')
		self.assertNotIn('Wiki-Format', tree.meta) # to be used by parser and kept internal

		# Dump back with file_output
		dumper = self.format.Dumper()
		result = ''.join(dumper.dump(tree, file_output=True))
		self.assertEqual(result, input)

	def testSimpleNativeRoundTrip(self):
		'''Test that parse -> dump -> parse gives consistent results.'''
		input = (
			'# Test Page\n'
			'\n'
			'Some **bold** and *italic* text with `code`.\n'
			'\n'
			'## Links\n'
			'\n'
			'[[Internal Page]]\n'
			'\n'
			'http://example.com\n'
			'\n'
			'## Lists\n'
			'\n'
			'- item 1\n'
			'- item 2\n'
			'  - sub item\n'
			'\n'
			'1. first\n'
			'2. second\n'
			'\n'
			'## Code\n'
			'\n'
			'``` python\n'
			'def hello():\n'
			'    pass\n'
			'```\n'
			'\n'
			'---\n'
			'\n'
			'| H1 | H2 |\n'
			'|----|----|\n'
			'| A  | B  |\n'
		)
		parser = self.format.Parser()
		dumper = self.format.Dumper()

		# Parse
		tree1 = parser.parse(input)

		# Dump
		output = ''.join(dumper.dump(tree1))
		self.assertMultiLineEqual(output, input)

		# Parse again
		tree2 = parser.parse(output)
		self.assertMultiLineEqual(tree1.tostring(), tree2.tostring())

	def testNestedFormatting(self):
		input = '**bold and *italic* inside**\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<strong>', xml)
		self.assertIn('<emphasis>italic</emphasis>', xml)

	def testBlockquote(self):
		input = '> This is a quote\n> with more text\n'
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<zim-tree><p><div indent="1">This is a quote\nwith more text\n</div></p></zim-tree>', xml)

	def testIndentedList(self):
		input = '''\
> - foo
> - bar
'''
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn('<zim-tree><p><ul indent="1"><li bullet="*">foo\n</li><li bullet="*">bar\n</li></ul></p></zim-tree>', xml)

	def testMixedBlockQuote(self):
		input = '''\
> My list:
> - foo
> - bar
> 
> > other block here
> > dus ja
'''
		wanted = '''\
<zim-tree><p><div indent="1">My list:
</div><ul indent="1"><li bullet="*">foo
</li><li bullet="*">bar
</li></ul></p>
<p><div indent="2">other block here
dus ja
</div></p></zim-tree>'''
		parser = self.format.Parser()
		tree = parser.parse(input)
		xml = tree.tostring()
		self.assertIn(wanted, xml)

	def testLinks(self):
		for markdown, xml in (
			('[](./foo.pdf)', '<p><link href="./foo.pdf">./foo.pdf</link></p>'),
			('[some text](./foo.pdf)', '<p><link href="./foo.pdf">some text</link></p>'),
			('[](./foo(part1).pdf)', '<p><link href="./foo(part1).pdf">./foo(part1).pdf</link></p>'), # balanced pair of ()
			('[](./foo(part1).pdf)foo', '<p><link href="./foo(part1).pdf">./foo(part1).pdf</link>foo</p>'),
			('[](./foo(part1).pdf) and (this)', '<p><link href="./foo(part1).pdf">./foo(part1).pdf</link> and (this)</p>'), # balanced pair of ()
			('[](./foo-part1).pdf) and (this)', '<p><link href="./foo-part1">./foo-part1</link>.pdf) and (this)</p>'), # unbalanced pair of ()
			('[](./foo\\(part1.pdf)', '<p><link href="./foo(part1.pdf">./foo(part1.pdf</link></p>'), # escaped (
			('[](foo((bar)', '<p>[](foo((bar)</p>'), # invalid parenthesis
			('[](./foo%20part1.pdf)', '<p><link href="./foo%20part1.pdf">./foo%20part1.pdf</link></p>'),
			('http://example.com', '<p><link href="http://example.com">http://example.com</link></p>'),
			('[[Page]]', '<p><link href="Page">Page</link></p>'),
			('[[Other Page|display]]', '<p><link href="Other Page">display</link></p>'),
			('[](./my%20file.pdf)', '<p><link href="./my%20file.pdf">./my%20file.pdf</link></p>'),
			('[](<./my file.pdf>)', '<p><link href="./my file.pdf">./my file.pdf</link></p>'),
			('[](<./my file.pdf> "my title")', '<p><link href="./my file.pdf" title="my title">./my file.pdf</link></p>'),
			('[](<./my file.pdf> my title)', '<p>[](&lt;./my file.pdf&gt; my title)</p>'), # invalid
			('[](./myfile.pdf "my ( title")', '<p><link href="./myfile.pdf" title="my ( title">./myfile.pdf</link></p>'),
		):
			self.assertParseAndDumpEquals(markdown, xml)

		for markdown, xml, result in (
			# Some test cases that should parse, but dump differently
			('[Page](Page)', '<p><link href="Page">Page</link></p>', '[[Page]]'),
			('[display](OtherPage)', '<p><link href="OtherPage">display</link></p>', '[[OtherPage|display]]'),
			('[some text]()', '<p><link href="">some text</link></p>', '[[some text]]'),
			('[]()', '<p><link href="" /></p>', '[[]]'), # empty link - valid markdown, not usefull in zim
			('[](./myfile.pdf \'my title\')', '<p><link href="./myfile.pdf" title="my title">./myfile.pdf</link></p>', '[](./myfile.pdf "my title")'),
			('[](./myfile.pdf (my title))', '<p><link href="./myfile.pdf" title="my title">./myfile.pdf</link></p>', '[](./myfile.pdf "my title")'),
		):
			self.assertParseEquals(markdown, xml)
			self.assertDumpEquals(xml, result)

	def testImages(self):
		for markdown, xml in (
			('![alt text](./image.png){width=500px}', '<p><img alt="alt text" src="./image.png" width="500" /></p>'),
			('![](./image.png){width=500px}', '<p><img src="./image.png" width="500" /></p>'),
			('![](./image.png){#myid width=500px}', '<p><img id="myid" src="./image.png" width="500" /></p>'),
			('![](./image.png)', '<p><img src="./image.png" /></p>'),
			('![alt text](./image.png)', '<p><img alt="alt text" src="./image.png" /></p>'),
			('![alt text]()', '<p><img alt="alt text" src="" /></p>'),
			('![]()', '<p><img src="" /></p>'), # empty image - valid markdown, not usefull in zim
			('![](foo((bar)', '<p>![](foo((bar)</p>'), # invalid parenthesis
			('![](./image.png){href=Page}', '<p><img href="Page" src="./image.png" /></p>'),
			('![](./image.png){href="Page Foo %quot;Bar%quot;"}', '<p><img href="Page Foo %quot;Bar%quot;" src="./image.png" /></p>'),
			('![](./file(1).pdf)', '<p><img src="./file(1).pdf" /></p>'),
			('![](./file(1).pdf)foo', '<p><img src="./file(1).pdf" />foo</p>'),
			('![](./foo(part1).pdf) and (this)', '<p><img src="./foo(part1).pdf" /> and (this)</p>'), # balanced pair of ()
			('![](./foo-part1).pdf) and (this)', '<p><img src="./foo-part1" />.pdf) and (this)</p>'), # unbalanced pair of ()
			('![](./foo\\(part1.pdf)', '<p><img src="./foo(part1.pdf" /></p>'), # escaped (
			('![](./my%20image.png)', '<p><img src="./my%20image.png" /></p>'),
			('![](<./my image.png>)', '<p><img src="./my image.png" /></p>'),
			('![](<./my image.png> "my title")', '<p><img src="./my image.png" title="my title" /></p>'),
			('![](<./my image.png> my title)', '<p>![](&lt;./my image.png&gt; my title)</p>'), # invalid
		):
			self.assertParseAndDumpEquals(markdown, xml)

		#for markdown, xml in (
			# Some test cases that should parse, but dump differently
		#):
		#	self.assertParseEquals(markdown, xml)


class TestRstFormat(tests.TestCase, TestFormatMixin):

	def setUp(self):
		self.format = get_format('rst')


class TestLatexFormat(tests.TestCase, TestFormatMixin):

	def setUp(self):
		self.format = get_format('latex')

	def testEncode(self):
		'''test the escaping of certain characters'''
		format = get_format('latex')

		input = r'\foo $ % ^ \% bar < >'
		wanted = r'$\backslash$foo \$  \% \^{} $\backslash$\% bar \textless{} \textgreater{}'
		self.assertEqual(format.Dumper.encode_text(PARAGRAPH, input), wanted)

	def testEncodeAmpersand(self):
		self.assertEqual(
			self.format.Dumper.encode_text(PARAGRAPH, 'Tom & Jerry'),
			r'Tom \& Jerry'
		)

	def testDocumentType(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(HEADING, {'level': 1}, 'head1\n')
		builder.text('\n')
		builder.append(HEADING, {'level': 2}, 'head2\n')
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()

		for type, head1 in (
			('report', 'chapter'),
			('article', 'section'),
			('book', 'part'),
		):
			lines = self.format.Dumper(
				linker=StubLinker(),
				template_options={'document_type': type}
			).dump(tree)
			self.assertIn(head1, ''.join(lines))

	def testImagesWhitelist(self):
		builder = ParseTreeBuilder()
		builder.start(FORMATTEDTEXT)
		builder.append(IMAGE, {'src': 'test.png'})
		builder.text('\n')
		builder.append(IMAGE, {'src': 'test.tiff'})
		builder.text('\n')
		builder.append(IMAGE, {'src': 'test.tiff', 'href': 'foo'})
		builder.text('\n')
		builder.end(FORMATTEDTEXT)
		tree = builder.get_parsetree()

		wanted = [
			'\\includegraphics[]{test.png}\n', '\n',
			'\\href{test.tiff}{test.tiff}\n', '\n',
			'\\href{foo}{foo}\n', '\n'
		]
		lines = self.format.Dumper(linker=StubLinker()).dump(tree)
		self.assertEqual(lines, wanted)


class StubFile(object):

	def __init__(self, path, text):
		self.path = path
		self.text = text

	def read(self):
		return self.text


class TestSplitHeading(tests.TestCase):

	def runTest(self):
		tmpl = "<?xml version='1.0' encoding='utf-8'?>\n<zim-tree>%s</zim-tree>"

		for treexml, headxml, bodyxml in (
			(
				'<h level="1">My Head</h>\n\nMy body\n',
				'<h level="1">My Head</h>',
				'My body\n'
			),
			( # without empty lines
				'<h level="1">My Head</h>My body\n',
				'<h level="1">My Head</h>',
				'My body\n'
			),
			( # with starting empty lines
				'\n\n<h level="1">My Head</h>\n\nMy body\n',
				'<h level="1">My Head</h>',
				'My body\n'
			),
			( # without head
				'\nMy body\n',
				None,
				'My body\n'
			),
			( # without body
				'<h level="1">My Head</h>\n\n',
				'<h level="1">My Head</h>',
				None
			),
			( # empty tree
				'', None, None
			),
		):
			tree = ParseTree()
			tree.fromstring(tmpl % treexml)

			head, body = None, None
			if headxml:
				head = ParseTree()
				head.fromstring(tmpl % headxml)

			if bodyxml:
				body = ParseTree()
				body.fromstring(tmpl % bodyxml)

			myhead, mybody = split_heading_from_parsetree(tree)
			if head:
				self.assertEqual(myhead.tostring(), head.tostring())
			else:
				self.assertIsNone(myhead)

			if body:
				self.assertEqual(mybody.tostring(), body.tostring())
			else:
				self.assertIsNone(mybody)