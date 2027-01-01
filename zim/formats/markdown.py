
# Copyright 2012,2013 Jaap Karssenberg <jaap.karssenberg@gmail.com>
# Copyright 2026 - Markdown native format support

'''This module handles parsing and dumping markdown text with pandoc extensions.

It supports full round-trip as a native storage format: pages can be
stored as ``.md`` files with YAML front matter for metadata.
'''

import os.path
import re
import logging

logger = logging.getLogger('zim.formats.markdown')

from zim.parse import convert_space_to_tab, fix_unicode_whitespace
from zim.parse.encode import escape_string, split_escaped_string, unescape_string, split_quoted_strings, encode_xml_attrib, decode_xml
from zim.parse.regexparser import Rule, RegexParser
from zim.parse.links import is_url_link, match_url_link, is_wiki_link, url_link_re, is_path_re

from zim.config import ConfigDict
from zim.config.dicts import Choice

from zim.formats import *
from zim.formats.plain import Dumper as TextDumper


WIKI_FORMAT_VERSION = 'zim markdown 0.7'
# Value for the 'Wiki-Format' header for markdown written by zim in a notebook page.
# Any file where the 'Wiki-Format' header starts with "zim" shall be interpreted as a zim page.
# The format and version number can be used to detect and handle changes in the syntax.
#
# History:
# - 0.7 introduced after zim 0.77.2 initial release with version header


info = {
	'name': 'markdown',
	'desc': 'Markdown Text (pandoc)',
	'mimetype': 'text/markdown',
	'extension': 'md',
	'extensions': ('md', 'markdown'),
	'native': True,
	'import': True,
	'export': True,
	'usebase': True,
}


# ---- YAML front matter helpers ----

_yaml_front_matter_re = re.compile(r'\A---[ \t]*\n(.*?\n)(\.\.\.|---)[ \t]*\n\n?', re.DOTALL)
	# closing "---" instead of "..." is supported to be backward compatible with error in implementation
_yaml_kv_re = re.compile(r'^([\w-]+):\s+(.*?)$', re.M)


from zim.base import LastDefinedOrderedDict


def parse_yaml_front_matter(text):
	'''Parse YAML front matter delimited by --- lines.

	@returns: tuple of (body_text, meta_dict)
	'''
	meta = LastDefinedOrderedDict()
	m = _yaml_front_matter_re.match(text)
	if m:
		yaml_block = m.group(1)
		for kv in _yaml_kv_re.finditer(yaml_block):
			# Default decode as string - for now no other data types supported
			k, v = kv.group(1), kv.group(2)
			if v.startswith('"'):
				v = v[1:-1].replace('\\"', '"').replace('\\\\', '\\')
			elif v.startswith("'"):
				v = v[1:-1].replace("''", "'")

			meta[k] = v
		text = text[m.end():]
	return text, meta


def dump_yaml_front_matter(headers):
	'''Dump metadata as YAML front matter string.

	@param headers: dict or iterable of key-value pairs
	@returns: string with YAML front matter block, or empty string if no meta
	'''
	if not headers:
		return ''
	elif hasattr(headers, 'items'):
		headers = headers.items

	lines = ['---\n']
	for k, v in headers:
		# Default encode as double quoted string - for now no other data types supported
		v = v.replace('\\', '\\\\').replace('"', '\\"')
		lines.append('%s: "%s"\n' % (k, v))
	lines.append('...\n')
	return ''.join(lines)


# ---- Markdown patterns ----

# GFM task list: - [ ], - [x], - [X]
# Regular bullets: -, *, +
# Numbered: 1. 2. etc.
md_bullet_line_re = re.compile(
	r'^([ \t]*)((?:[-*+]|\d+\.|[a-zA-Z]\.)[ \t]+(?:\[[ xX*><]\][ \t]+)?)(.*$\n?)',
	re.M
)
md_checkbox_re = re.compile(r'[-*+]\s+\[([ xX*><])\]')
md_number_bullet_re = re.compile(r'^(\d+|[a-zA-Z])\.$')

md_empty_lines_re = re.compile(r'((?:^[ \t]*\n)+)', re.M | re.U)

blockquote_line_re = re.compile(r'^((?:>[ \t]?)+)(.*\n?)')


def _parse_link_href_and_title(href: str) -> tuple[bool, str, str, int]:
	# Strip href string to get valid parenthesis and title
	orig_href = href
	if m := re.match(r'^<(.*?)>(\s+(.+))?$', href.strip()):
		href = m.group(1)
		if title := m.group(3):
			valid, title = _match_link_title(title)
			if valid:
				return True, href, title, 0
			else:
				return False, '', '', len(orig_href)
		else:
			return True, href, title, 0
	else:
		string = href

		parts = string.strip().split(maxsplit=1)
		if len(parts) == 2:
			href = parts[0]
			valid, title = _match_link_title(parts[1])
			valid = valid and _has_valid_href_parenthesis(href)
		else:
			href, title = string.strip(), ''
			valid = _has_valid_href_parenthesis(href)

		while not valid and ')' in string:
			# find shorter string that is valid
			i = string.rfind(')')
			string = string[:i]

			parts = string.strip().split(maxsplit=1)
			if len(parts) == 2:
				href = parts[0]
				valid, title = _match_link_title(parts[1])
				valid = valid and _has_valid_href_parenthesis(href)
			else:
				href, title = string.strip(), ''
				valid = _has_valid_href_parenthesis(href)

		if valid:
				return True, href.replace('\\(', '(').replace('\\)', ')'), title, len(orig_href) - len(string)
		else:
			return False, '', '', len(orig_href)


def _match_link_title(string: str) -> tuple[bool, str]:
	# Can be enclosed in ".." '..' or (..) with enclosing character escaped
	if len(string) < 2:
		return False, ''
	elif string[0] in ('"', "'"):
		if string[-1] != string[0] \
			or len(re.findall(r'(!<\\)%s' % string[0], string[1:-1])) > 0:
				return False, ''
		# else valid - pass
	elif string[0] == '(':
		if string[-1] != ')' \
			or len(re.findall(r'(!<\\)[()]', string[1:-1])) > 0:
				return False, ''
		# else valid - pass
	else:
		return False, ''

	title = re.sub('\\\\([\'"()])', lambda m: m.group(1), string[1:-1])
	return True, title


def _has_valid_href_parenthesis(href: str) -> bool:
	# Check for balanced pairs of unescaped ()
	open = 0
	for p in re.findall(r'(?<!\\)[()]', href):
		if p == '(':
			open += 1
		elif p == ')':
			if open == 0:
				return False
			else:
				open -= 1
		else:
			pass

	return open == 0


_md_autolink_url_pattern = r'[a-zA-Z][a-zA-Z0-9.+-]*:[^\s>]+'
_md_autolink_email_pattern = r'[a-zA-Z0-9.!#$%&\'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*'

md_autolink_url_re = re.compile(_md_autolink_url_pattern + '$')
md_autolink_email_re = re.compile(_md_autolink_email_pattern + '$')

md_code_span_pattern = r'(?<!`)(?P<code_ticks>`+)(?!`)(.+?)(?<!`)(?P=code_ticks)(?!`)'

# Closing hashes count as heading markers only when separated by whitespace.
MD_HEADING_PATTERN = r'^(\#{1,6})[ \t]+(\S.*?)(?:[ \t]+\#+)?[ \t]*$'

# ---- Markdown Parser ----

class MarkdownParser(object):
	'''Parser for Markdown text using the same 3-level architecture
	as WikiParser: block -> list/indent -> inline.
	'''

	BULLETS = {
		'[ ]': UNCHECKED_BOX,
		'[x]': XCHECKED_BOX,
		'[X]': XCHECKED_BOX,
		'[*]': CHECKED_BOX,
		'[>]': MIGRATED_BOX,
		'[<]': TRANSMIGRATED_BOX,
	}

	def __init__(self):
		self.blockquote_indent = None
		self.inline_parser = self._init_inline_parser()
		self.para_parser = self._init_intermediate_parser()
		self.block_parser = self._init_block_parser()

	def __call__(self, builder, text):
		builder.start(FORMATTEDTEXT)
		if text:
			self.block_parser(builder, text)
		builder.end(FORMATTEDTEXT)

	def _init_inline_parser(self):
		descent = lambda *a: self.nested_inline_parser_below_link(*a)
		self.nested_inline_parser_below_link = (
			Rule(TAG, r'(?<!\S)@\w+', process=self.parse_tag)
			| Rule(EMPHASIS, r'\\\*', process=self._unescape_char)
			| Rule(STRONG, r'(?<!\*)\*\*\*(?!\*)(.+?)(?<!\*)\*\*\*(?!\*)', process=self.parse_strong_emphasis)
			| Rule(EMPHASIS, r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', descent=descent)
			| Rule(STRONG, r'\*\*(?!\*)(.+?)\*\*', descent=descent)
			| Rule(MARK, r'__(?!_)(.+?)__', descent=descent)
			| Rule(SUBSCRIPT, r'(?<!~)~(?!~)(.+?)(?<!~)~(?!~)', descent=descent)
			| Rule(SUPERSCRIPT, r'\^(?!\^)(.+?)\^', descent=descent)
			| Rule(STRIKE, r'~~(?!~)(.+?)~~', descent=descent)
			| Rule(VERBATIM, md_code_span_pattern, process=self.parse_code_span)
		)

		descent = lambda *a: self.inline_parser(*a)
		return (
			Rule(LINK, r'<(%s)>' % _md_autolink_url_pattern, process=self.parse_autolink)
			| Rule(LINK, r'<(%s)>' % _md_autolink_email_pattern, process=self.parse_autolink) # email autolink
			| Rule(LINK, url_link_re, process=self.parse_url)
			| Rule(LINK, r'\[\[(?!\[)(.*?\]*)\]\]', process=self.parse_wiki_link)
			| Rule(IMAGE,   r'!\[([^\]]*)\]\((.*)\)(\{[^}]*\})?', process=self.parse_image)
			| Rule(LINK, r'\[([^\]]*)\]\((.*)\)', process=self.parse_link)
			| Rule(ANCHOR, r'\{\#(\w[\w-]*)\}', process=self.parse_anchor)
			| Rule(TAG, r'(?<!\S)@\w+', process=self.parse_tag)
			| Rule(EMPHASIS, r'\\\*', process=self._unescape_char)
			| Rule(STRONG, r'(?<!\*)\*\*\*(?!\*)(.+?)(?<!\*)\*\*\*(?!\*)', process=self.parse_strong_emphasis)
			| Rule(EMPHASIS, r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', descent=descent)
			| Rule(STRONG, r'\*\*(?!\*)(.+?)\*\*', descent=descent)
			| Rule(MARK, r'__(?!_)(.+?)__', descent=descent)
			| Rule(SUBSCRIPT, r'(?<!~)~(?!~)(.+?)(?<!~)~(?!~)', descent=descent)
			| Rule(SUPERSCRIPT, r'\^(?!\^)(.+?)\^', descent=descent)
			| Rule(STRIKE, r'~~(?!~)(.+?)~~', descent=descent)
			| Rule(VERBATIM, md_code_span_pattern, process=self.parse_code_span)
		)

	def _init_intermediate_parser(self):
		p = RegexParser(
			Rule('X-Bullet-List', r'''(
				^[ \t]* (?:[-*+]|\d+\.|[a-zA-Z]\.) [ \t]+ (?:\[[ xX*><]\][ \t]+)? .* $\n?    # Line with bullet
				(?:
					^[ \t]* (?:[-*+]|\d+\.|[a-zA-Z]\.) [ \t]+ (?:\[[ xX*><]\][ \t]+)? .* $\n? # More items
				)*
			)''',
				process=self.parse_list
			),
		)
		p.process_unmatched = self.parse_inline_block
		return p

	def _init_block_parser(self):
		p = RegexParser(
			# Backtick fenced code block (``` ... ```)
			Rule(VERBATIM_BLOCK, r'''
				^[ \t]* (?P<backticks>`{3,}) [ \t]* (.*?) \n	# opening backtick fence with optional info
				( (?:^.*\n)*? )									# multi-line content
				^[ \t]* (?P=backticks)`* [ \t]* (?:\n|\Z)		# closing backtick fence of at least same lenght
			''',
				process=self.parse_fenced_code
			),
			# Tilde fenced code block (~~~ ... ~~~)
			Rule(VERBATIM_BLOCK, r'''
				^[ \t]* (?P<tildes>~{3,}) [ \t]* (.*?) \n		# opening tilde fence with optional info
				( (?:^.*\n)*? )									# multi-line content
				^[ \t]* (?P=tildes)~* [ \t]* (?:\n|\Z)			# closing tilde fence of at least same lenght
			''',
				process=self.parse_fenced_code
			),
			# ATX headings: # Heading
			Rule(HEADING,
				MD_HEADING_PATTERN + r'\n?',
				process=self.parse_heading
			),
			# GFM pipe table
			Rule(TABLE, r'''
				^(\|.+\|)[ \t]*\n								# header row
				^([ \t]*\|[ \t\-:|]+\|[ \t]*\n)					# separator row
				((?:^[ \t]*\|.+\|[ \t]*\n)+)					# body rows
			''',
				process=self.parse_table
			),
			# Horizontal rule
			Rule(LINE, r'^[ \t]*(?:[-*_][ \t]*){3,}$\n?', process=self.parse_line),
			# Blockquote
			Rule('X-Blockquote',
				r'((?:^>[ \t]?.*$\n?)+)',						# Lines with > prefix
				process=self.parse_blockquote
			),
		)
		p.process_unmatched = self.parse_para
		return p

	@staticmethod
	def _unescape_char(builder, text):
		builder.text(text[1:]) # strip leading "\"

	def parse_strong_emphasis(self, builder, text):
		builder.start(STRONG)
		builder.start(EMPHASIS)
		self.nested_inline_parser_below_link(builder, text)
		builder.end(EMPHASIS)
		builder.end(STRONG)

	def parse_code_span(self, builder, ticks, text):
		# Strip one padding space at either end, except for all-space content.
		if text.startswith(' ') and text.endswith(' ') and text.strip(' '):
			text = text[1:-1]
		builder.append(VERBATIM, {}, text)

	# --- Block-level handlers ---

	def parse_blockquote(self, builder, text):
		# First break into blocks with same indenting, then recurs block parser per block
		# We set blockquote_indent to apply indent to embedded blocks / paras
		lines = text.splitlines(True)
		blocklvl, block = None, []
		while lines:
			line = lines.pop(0)
			m = blockquote_line_re.match(line)
			lvl = m.group(1).count('>')
			if blocklvl is None:
				blocklvl = lvl
				block.append(m.group(2))
			elif lvl != blocklvl:
				self.blockquote_indent = blocklvl
				self.block_parser(builder, ''.join(block))
				self.blockquote_indent = None

				blocklvl, block = lvl, [m.group(2)]
			else:
				block.append(m.group(2))

		if block:
			self.blockquote_indent = blocklvl
			self.block_parser(builder, ''.join(block))
			self.blockquote_indent = None

	def parse_heading(self, builder, hashes, text):
		level = min(len(hashes), 6)
		text = text.rstrip() + '\n'
		builder.start(HEADING, {'level': level})
		self.inline_parser(builder, text)
		builder.end(HEADING)

	def parse_fenced_code(self, builder, fence, info, text):
		attrib = self.parse_info_string(info) if info and info.strip() else {}
		attrib['_fence'] = fence
		if self.blockquote_indent:
			attrib['indent'] = self.blockquote_indent

		if attrib.get('type'): # object type present
			builder.append(OBJECT, attrib, text)
		else:
			builder.append(VERBATIM_BLOCK, attrib, text)

	def parse_info_string(self, info: str) -> dict:
		# Supported variants:
		#   python
		#   python {#myid}
		#   python {#myid attr=value}
		#   {object: lang=python}
		#   {.object lang=python}
		#   {object lang=python}
		#   {.object .klass}

		if m := re.match(r'^\s*\.?([\w-]+)', info):
			# Special case, assuming code block with language
			attrib = {
				'type': 'code',
				'lang': m.group(1)
			}
		else:
			attrib = {}

		if m := re.search(r'{\s*(.*?)\s*}', info):
			# Parse classes, id and attributes
			parts = split_quoted_strings(m.group(1))
			while parts:
				part = parts.pop(0)
				if part.startswith('#'):
					attrib['id'] = part.lstrip('#')
				elif '=' in part:
					k, v = part.split('=', 1)
					if not v and parts:
						# split_quoted_strings splits 'key="value"' into 2 words
						v = parts.pop(0)
					if v.startswith('"'):
						v = v[1:-1]
					attrib[k] = decode_xml(v)
				else:
					# object type / classes
					cls = part.lstrip('.').rstrip(':')
					if 'type' in attrib:
						if 'class' in attrib:
							attrib['class'] += ' ' + cls
						else:
							attrib['class'] = cls
					else:
						attrib['type'] = cls

		if attrib.get('type') == 'code':
			# special case for pandoc compatibility "numberLines" and "number-lines" class
			classes = attrib.get('class', '').split()
			if 'numberLines' in classes or 'number-lines' in classes:
				attrib['linenumbers'] = True
				classes = [c for c in classes if c not in ('numberLines', 'number-lines')]
				if classes:
					attrib['class'] = ' '.join(classes)
				else:
					attrib.pop('class')

		return attrib

	def parse_table(self, builder, headerline, alignstyle, body):
		headerrow = split_escaped_string(headerline.strip().strip('|'), '|')
		rows = [
			split_escaped_string(line.strip().strip('|'), '|')
				for line in body.strip().split('\n') if line.strip()
		]

		n_cols = max(len(headerrow), max(len(r) for r in rows) if rows else 0)

		aligns = []
		for celltext in alignstyle.strip().strip('|').split('|'):
			celltext = celltext.strip()
			if celltext.startswith(':') and celltext.endswith(':'):
				alignment = 'center'
			elif celltext.startswith(':'):
				alignment = 'left'
			elif celltext.endswith(':'):
				alignment = 'right'
			else:
				alignment = 'normal'
			aligns.append(alignment)

		while len(aligns) < n_cols:
			aligns.append('normal')

		headers = []
		wraps = []
		for celltext in headerrow:
			if celltext.rstrip().endswith('<'):
				celltext = celltext.rstrip().rstrip('<')
				wraps.append(1)
			else:
				wraps.append(0)
			headers.append(celltext)

		while len(headers) < n_cols:
			headers.append('')
			wraps.append(0)

		attrib = {'aligns': ','.join(aligns), 'wraps': ','.join(map(str, wraps))}
		if self.blockquote_indent:
			attrib['indent'] = self.blockquote_indent
		builder.start(TABLE, attrib)

		builder.start(HEADROW)
		for celltext in headers:
			celltext = unescape_string(celltext.strip()) or ' '
			builder.append(HEADDATA, {}, celltext)
		builder.end(HEADROW)

		for bodyrow in rows:
			while len(bodyrow) < n_cols:
				bodyrow.append('')
			builder.start(TABLEROW)
			for celltext in bodyrow:
				builder.start(TABLEDATA)
				celltext = unescape_string(celltext.strip()) or ' '
				self.inline_parser(builder, celltext)
				builder.end(TABLEDATA)
			builder.end(TABLEROW)

		builder.end(TABLE)

	def parse_para(self, builder, text):
		if text.isspace():
			builder.text(text)
		else:
			for block in md_empty_lines_re.split(text):
				if not block:
					pass
				elif block.isspace():
					builder.text(block)
				else:
					block = convert_space_to_tab(block)
					builder.start(PARAGRAPH)
					self.para_parser(builder, block)
					builder.end(PARAGRAPH)

	def parse_inline_block(self, builder, text):
		if self.blockquote_indent:
			builder.start(BLOCK, {'indent': self.blockquote_indent})
			self.inline_parser(builder, text)
			builder.end(BLOCK)
		else:
			self.inline_parser(builder, text)

	def parse_list(self, builder, text):
		lines = text.splitlines(True)
		self.parse_list_lines(builder, lines)

	def parse_list_lines(self, builder, lines):
		stack = [(None, -1)]  # (list_type, indent_level)

		def get_indent(line):
			count = 0
			for ch in line:
				if ch == '\t':
					count += 4
				elif ch == ' ':
					count += 1
				else:
					break
			return count

		def start_list(number_m, my_indent):
			if self.blockquote_indent and len(stack) == 1:
				attrib = {'indent': self.blockquote_indent}
			else:
				attrib = None

			if number_m:
				l = NUMBEREDLIST
				attrib = attrib or {}
				attrib['start'] = number_m.group(1)
			else:
				l = BULLETLIST
			builder.start(l, attrib)
			stack.append((l, my_indent))

		for line in lines:
			m = md_bullet_line_re.match(line)
			if not m:
				continue  # skip malformed lines

			prefix = m.group(1)
			bullet_full = m.group(2)
			text = m.group(3)
			my_indent = get_indent(prefix)

			# Parse bullet type and checkbox
			number_m = None
			bullet_stripped = bullet_full.strip()
			checkbox_m = md_checkbox_re.match(bullet_stripped)
			if checkbox_m:
				checkbox_char = checkbox_m.group(1)
				checkbox_map = {
					' ': UNCHECKED_BOX,
					'x': XCHECKED_BOX,
					'X': XCHECKED_BOX,
					'*': CHECKED_BOX,
					'>': MIGRATED_BOX,
					'<': TRANSMIGRATED_BOX,
				}
				bullet_type = checkbox_map.get(checkbox_char, UNCHECKED_BOX)
			else:
				# Check for numbered list
				number_m = md_number_bullet_re.match(bullet_stripped)
				if not number_m:
					bullet_type = BULLET

			if my_indent > stack[-1][-1]:
				start_list(number_m, my_indent)
			elif len(stack) > 2 and my_indent <= stack[-2][-1]:
				while len(stack) > 2 and my_indent <= stack[-2][-1]:
					l, i = stack.pop()
					builder.end(l)
			elif (stack[-1][0] == NUMBEREDLIST and number_m is None) \
				or (stack[-1][0] == BULLETLIST and number_m is not None):
					l, x = stack.pop()
					builder.end(l)
					start_list(number_m, my_indent)

			if stack[-1][0] == NUMBEREDLIST:
				attrib = None
			else:
				attrib = {'bullet': bullet_type} if bullet_type else {'bullet': BULLET}

			builder.start(LISTITEM, attrib)
			if text:
				self.inline_parser(builder, text)
			builder.end(LISTITEM)

		while len(stack) > 1:
			l, x = stack.pop()
			builder.end(l)

	# --- Inline handlers ---

	def parse_wiki_link(self, builder, text):
		text = text.strip('|') # old bug producing "[[|link]]", or "[[link|]]" or "[[||]]"
		if not text or text.isspace():
			return

		href = None
		if '|' in text:
			href, text = text.split('|', 1)
			text = text.strip('|') # stuff like "[[foo||bar]]"

		if text.endswith(']'):
			delta = text.count(']') - text.count('[')
			if delta > 0:
				self.inline_parser.backup_parser_offset(delta)
				text = text[:-delta]

		if href is None:
			builder.append(LINK, {'href': text}, text)
		else:
			builder.start(LINK, {'href': href})
			self.nested_inline_parser_below_link(builder, text)
			builder.end(LINK)

	def parse_link(self, builder, text, href):
		'''Parse [text](href) links'''
		valid, href, title, delta = _parse_link_href_and_title(href)
		if not valid:
			builder.text('[')
			self.inline_parser.backup_parser_offset(delta + len(text) + len(']()'))
			return
		elif delta > 0:
			self.inline_parser.backup_parser_offset(delta)

		attrib = {'href': href, 'title': title} if title else {'href': href}
		text = text.strip()
		if text and text != href:
			builder.start(LINK, attrib)
			self.nested_inline_parser_below_link(builder, text)
			builder.end(LINK)
		else:
			builder.append(LINK, attrib, text or href)

	def parse_image(self, builder, alt, src, props_str=None):
		'''Parse ![alt](src){props} images'''
		valid, src, title, delta = _parse_link_href_and_title(src)
		if not valid:
			builder.text('![')
			self.inline_parser.backup_parser_offset(delta + len(alt) + len(']()') + len(props_str or ''))
			return
		elif delta > 0:
			self.inline_parser.backup_parser_offset(delta + len(props_str or ''))
			props_str = None # after invalid parenthesis, so not parsed here

		attrib = {'src': src.strip(), 'title': title} if title else {'src': src.strip()}
		if alt:
			attrib['alt'] = alt

		# Parse Pandoc-style properties: {#id width=500px height=20px}
		if props_str:
			props_str = props_str.strip('{}').strip()
			for m in re.findall('#\\w+|\\w+=(?:".*?"|\\w+)', props_str):
				if m.startswith('#'):
					attrib['id'] = m[1:]
				else:
					k, v = m.split('=')
					if k in ('width', 'height') and v.endswith('px'):
						v = v[:-2] # Strip 'px' suffix for width/height
					else:
						v = decode_xml(v.strip('"'))

					attrib[k] = v

		if attrib.get('type'):
			# Backward compatibility of image generators < zim 0.70
			attrib['type'] = 'image+' + attrib['type']
			builder.append(OBJECT, attrib)
		else:
			builder.append(IMAGE, attrib)

	def parse_url(self, builder, *a):
		text = a[0]
		url = match_url_link(text)
		if url is None:
			self.inline_parser.backup_parser_offset(len(text) - 1)
			builder.text(text[0])
		elif url != text:
			self.inline_parser.backup_parser_offset(len(text) - len(url))
			builder.append(LINK, {'href': url}, url)
		else:
			builder.append(LINK, {'href': url}, url)

	@staticmethod
	def parse_autolink(builder, href):
		'''Parse <url> autolinks'''
		builder.append(LINK, {'href': href}, href)

	@staticmethod
	def parse_tag(builder, text):
		builder.append(TAG, {'name': text[1:]}, text)

	@staticmethod
	def parse_anchor(builder, name):
		builder.append(ANCHOR, {'name': name})

	@staticmethod
	def parse_line(builder, text):
		builder.append(LINE)


markdownparser = MarkdownParser()  #: singleton instance


class Parser(ParserClass):
	'''Parser class for reading Markdown files.

	Handles both regular markdown text and file-level input with
	YAML front matter (when file_input=True).
	'''

	def parse(self, input, file_input=False):
		if not isinstance(input, str):
			input = ''.join(input)

		input = input.replace('\u2029', ' ')  # Unicode PARAGRAPH SEPARATOR
		input = fix_unicode_whitespace(input)

		meta = None
		if file_input:
			input, meta = parse_yaml_front_matter(input)

		version = meta.pop('Wiki-Format', WIKI_FORMAT_VERSION) if meta else WIKI_FORMAT_VERSION
			# pop header that is only interesting for the parser

		builder = ParseTreeBuilder()
		markdownparser(builder, input)

		parsetree = builder.get_parsetree()
		if meta is not None:
			parsetree.meta.update(meta)
		return parsetree


class Dumper(TextDumper):
	'''Dumper class for writing Markdown files.

	Supports both export mode (with linker, for resolving links relative
	to export target) and native file output mode (without linker,
	using raw hrefs suitable for storage).
	'''

	EXPORT_BULLETS = {
		UNCHECKED_BOX: '- \u2610',
		XCHECKED_BOX: '- \u2612',
		CHECKED_BOX: '- \u2611',
		MIGRATED_BOX: '- \u25B7',
		TRANSMIGRATED_BOX: '- \u25C1',
		BULLET: '-',
	}

	NATIVE_BULLETS = {
		UNCHECKED_BOX: '- [ ]',
		XCHECKED_BOX: '- [x]',
		CHECKED_BOX: '- [*]',
		MIGRATED_BOX: '- [>]',
		TRANSMIGRATED_BOX: '- [<]',
		BULLET: '-',
	}

	TAGS = {
		EMPHASIS: ('*', '*'),
		STRONG: ('**', '**'),
		MARK: ('__', '__'),
		STRIKE: ('~~', '~~'),
		TAG: ('', ''),  # @tag rendered as-is
		SUBSCRIPT: ('~', '~'),
		SUPERSCRIPT: ('^', '^'),
	}

	TEMPLATE_OPTIONS = {
		'line_breaks': Choice('default', ('default', 'hard')),
	}

	def __init__(self, linker=None, template_options=None):
		super().__init__(linker, template_options)
		self.set_native(not linker) # HACK use precense of linker to detect native mode

	def set_native(self, native):
		self.native = native
		self.BULLETS = self.NATIVE_BULLETS if self.native else self.EXPORT_BULLETS

	def dump(self, tree, file_output=False):
		if file_output:
			# Dump with YAML front matter, assuming native mode
			self.set_native(True) # just to be sure
			headers = [('Wiki-Format', WIKI_FORMAT_VERSION)]
			if hasattr(tree, 'meta') and tree.meta:
				for k, v in tree.meta.items():
					if k != 'Wiki-Format':
						headers.append((k, v))

			head = dump_yaml_front_matter(headers)

			body = TextDumper.dump(self, tree)
			if body and not body[-1].endswith('\n'):
				body[-1] = body[-1] + '\n'

			return [head, '\n'] + body
		else:
			return TextDumper.dump(self, tree)

	def encode_text(self, tag, text):
		if tag in (VERBATIM, VERBATIM_BLOCK):
			return text
		else:
			return text.replace('*', '\\*')

	def _dump(self, token_iter):
		if self.template_options['line_breaks'] == 'hard' \
		and not self.native:
			# Hard line breaks are an export rendering option,
			# they are never written to native markdown pages.
			token_iter = self._add_hard_line_breaks(list(token_iter))
		super()._dump(token_iter)

	@staticmethod
	def _add_hard_line_breaks(tokens):
		'''Insert two spaces before single line breaks in paragraphs

		Two trailing spaces make a Markdown renderer keep a line
		break instead of joining the lines. Which breaks qualify
		can only be decided from the tree structure, not from a
		single text token: the break after a bold, link or image
		element is a lone "\\n" token, while the final newline of
		a paragraph and blank lines are separators that must be
		preserved as they are. Likewise formatting nested in a
		heading or table cell must not get trailing spaces, and
		verbatim text is left alone.

		So walk the tokens keeping track of the open paragraph:
		a newline ending a line with content becomes a candidate,
		and it is only marked once the next line of the same
		paragraph turns out to have content as well.
		'''
		inline_tags = (EMPHASIS, STRONG, MARK, STRIKE, TAG,
			SUBSCRIPT, SUPERSCRIPT, LINK)
		block_tags = (PARAGRAPH, BLOCK, LISTITEM, HEADDATA,
			TABLEDATA, HEADING, VERBATIM_BLOCK)
		# Elements that render inline content of their own, so a
		# line starting or ending with one of these has content
		# even without a text token.
		content_tags = (LINK, IMAGE, ANCHOR, VERBATIM, OBJECT)
		# Block elements inside a paragraph end the current line
		# without a hard break, e.g. a list following an intro line.
		separator_tags = (BLOCK, BULLETLIST, NUMBEREDLIST, TABLE,
			VERBATIM_BLOCK, HEADING, LINE)

		def in_paragraph(stack):
			'''True if text in the innermost open element is
			paragraph text, allowing inline formatting and an
			indented block (div) inside the paragraph, but not
			e.g. a list item, heading or table cell nested in it.
			'''
			if any(tag in (TABLE, HEADING, VERBATIM, OBJECT)
					for tag in stack):
				return False

			for i in range(len(stack) - 1, -1, -1):
				if stack[i] in block_tags:
					blocks = [tag for tag in stack[:i + 1]
						if tag in block_tags]
					inner = stack[i + 1:]
					break
			else:
				return False

			if blocks[-1] == PARAGRAPH:
				pass
			elif blocks[-1] == BLOCK and len(blocks) > 1 \
			and blocks[-2] == PARAGRAPH:
				pass
			else:
				return False

			# Only inline formatting may sit between the paragraph
			# (or its indented block) and the text itself.
			return all(tag in inline_tags for tag in inner)

		stack = []
		paragraphs = [] # one dict per open paragraph
		insertions = {} # token index -> positions of newlines

		def content():
			# Content on the current line confirms a candidate
			# break at the end of the previous line.
			paragraph = paragraphs[-1]
			if paragraph['pending'] is not None:
				index, position = paragraph['pending']
				if position is not None:
					insertions.setdefault(index, []).append(position)
				paragraph['pending'] = None
			paragraph['line_has_content'] = True

		def separator():
			if paragraphs:
				paragraphs[-1]['pending'] = None
				paragraphs[-1]['line_has_content'] = False

		for i, token in enumerate(tokens):
			if token[0] == TEXT:
				if paragraphs and in_paragraph(stack):
					text = token[1]
					parts = text.split('\n')
					position = 0
					for part in parts[:-1]:
						if part.strip():
							content()
						position += len(part)
						# Newline at position in this token
						if paragraphs[-1]['line_has_content']:
							# Position None if the line already
							# ends in two spaces, so it already
							# is a hard break.
							already = text[:position].endswith('  ')
							paragraphs[-1]['pending'] = \
								(i, None if already else position)
						else:
							# Blank line: paragraph separation
							paragraphs[-1]['pending'] = None
						paragraphs[-1]['line_has_content'] = False
						position += 1
					if parts[-1].strip():
						content()
			elif token[0] == END:
				tag = token[1]
				if tag == PARAGRAPH and paragraphs:
					paragraphs.pop()
					separator()
				elif tag == BLOCK:
					separator()
				stack.pop()
			else:
				tag = token[0]
				if tag == PARAGRAPH:
					separator()
					paragraphs.append({
						'line_has_content': False,
						'pending': None,
					})
				elif tag in content_tags and paragraphs \
				and in_paragraph(stack):
					content()
				elif tag in separator_tags:
					separator()
				stack.append(tag)

		if not insertions:
			return tokens

		tokens = list(tokens)
		for i, positions in insertions.items():
			text = tokens[i][1]
			for position in sorted(positions, reverse=True):
				text = text[:position] + '  ' + text[position:]
			tokens[i] = (TEXT, text)
		return tokens

	def dump_indent(self, tag, attrib, strings):
		if attrib and 'indent' in attrib:
			prefix = '> ' * int(attrib['indent'])
			return self.prefix_lines(prefix, strings)
		else:
			return strings

	dump_p = dump_indent
	dump_div = dump_indent

	def dump_code(self, tag, attrib, strings):
		text = ''.join(strings)
		if not text:
			return []
		ticks = '`' * (max((len(run) for run in re.findall(r'`+', text)), default=0) + 1)
		if text.startswith('`') or text.endswith('`') \
			or (text.startswith(' ') and text.endswith(' ') and text.strip(' ')):
				text = ' ' + text + ' '
		return [ticks, text, ticks]

	def dump_list(self, tag, attrib, strings):
		if 'indent' in attrib:
			# top level list with specified indent
			prefix = '> ' * int(attrib['indent'])
			return self.prefix_lines(prefix, strings)
		elif self.context[-1].tag == LISTITEM:
			# indent sub list
			prefix = '  '
			return self.prefix_lines(prefix, strings)
		else:
			# top level list, no indent
			return strings

	dump_ul = dump_list
	dump_ol = dump_list

	def dump_li(self, tag, attrib, strings):
		# Handle numbered lists - convert letters to numbers
		if self.context[-1].tag in (BULLETLIST, NUMBEREDLIST):
			if not self.native and self.context[-1].tag == NUMBEREDLIST \
				and not self.context[-1].attrib.get('_iter'):
					iter = self.context[-1].attrib.get('start', '1')
					self.context[-1].attrib['_iter'] = convert_list_iter_letter_to_number(iter)

		# Get the base list item from parent - includes HACK for raw dump from textbuffer
		return TextDumper.dump_li(self, tag, attrib, strings, indent_string='  ')

	def dump_pre(self, tag, attrib, strings=None):
		# Use fenced code blocks - either verbatim or objects
		if not strings:
			strings = []

		info = self.dump_info_string(attrib) if attrib else ''
		default_fence = '~~~' if tag == OBJECT and not attrib['type'] == 'code' else '```'
			# Default '~~~' for OBJECT that is not a code block
		fence = self._find_fence(strings, attrib.get('_fence', default_fence))
		strings = [fence, info, '\n'] + strings + [fence, '\n']

		if attrib and attrib.get('indent'):
			prefix = '> ' * int(attrib['indent'])
			return self.prefix_lines(prefix, strings)

		return strings

	@staticmethod
	def _find_fence(strings, fence):
		# find sequence for fenced code block that does not occur inside the code block
		char = fence[0]
		count = 0
		for string in ''.join(strings).splitlines():
			string = string.lstrip(' \t')
			if string.startswith(char):
				count = max(count, len(string) - len(string.lstrip(char)))

		if count >= len(fence):
			return char * (count + 3)
		else:
			return fence

	def dump_info_string(self, attrib, skip=('indent',)):
		lang = ''
		if attrib.get('type') == 'code' and attrib.get('lang'):
			# Special case for syntax highlighting
			lang = ' ' + encode_xml_attrib(attrib['lang'])
			skip = skip + ('lang', 'type')

			# special case for pandoc compatibility
			attrib = dict(attrib.all_items()) if isinstance(attrib, ConfigDict) else attrib.copy()
			classes = attrib.get('class', '').split()
			classes = [c for c in classes if c not in ('numberLines', 'number-lines')]
			if attrib.get('linenumbers'):
				classes.append('numberLines')
			attrib['class'] = ' '.join(classes) if classes else None
			skip = skip + ('linenumbers',)

		parts = []
		if attrib.get('id') and not 'id' in skip:
			parts.append('#' + encode_xml_attrib(attrib.get('id')))
			skip = skip + ('id',)

		if attrib.get('type') and not 'type' in skip:
			parts.append('.' + encode_xml_attrib(attrib.get('type')))
			skip = skip + ('type',)

		if attrib.get('class') and not 'class' in skip:
			parts.extend('.' + cls for cls in encode_xml_attrib(attrib.get('class')).split())
			skip = skip + ('class',)

		for key, value in sorted(list(attrib.items())):
			if key in skip or value is None or key[0] == '_':
				continue
			parts.append('%s="%s"' % (key, encode_xml_attrib(str(value))))

		return lang + ' {' + ' '.join(parts) + '}' if parts else lang

	def dump_h(self, tag, attrib, strings):
		level = int(attrib['level'])
		if level < 1:
			level = 1
		elif level > 6:
			level = 6
		prefix = '#' * level
		strings.insert(0, prefix + ' ')
		# Ensure heading ends with newline
		text = strings.pop()
		strings.append(text.rstrip() + '\n')
		return strings

	def dump_anchor(self, tag, attrib, strings=None):
		return ('{#%s}' % attrib['name'],)

	def dump_link(self, tag, attrib, strings=None):
		assert 'href' in attrib, \
			'BUG: link misses href: %s "%s"' % (attrib, strings)

		href = attrib['href']
		text = ''.join(strings) if strings else ''

		if self.linker:
			# Export mode: resolve links through linker and export as standard markdown
			text = '' if text == href else text # check before linker changes href
			href = self.linker.link(href)
		elif is_wiki_link(href):
			# Wiki link that cannot be resolved by other applications --> wiki link extension
			return ('[[', href, '|', text, ']]') if (text and href) and text != href else ('[[', (href or text), ']]')

		if not text or text == href:
			if self.native and is_url_link(href): # autolink extension undecorated urls
				return (href,)
			elif md_autolink_url_re.match(href) or md_autolink_email_re.match(href): # regular autolink
				return ('<', href, '>')
			else:
				text = ''

		if ' ' in href:
			href = '<' + href + '>'
		elif not _has_valid_href_parenthesis(href):
			href = href.replace('(', '\\(').replace(')', '\\)')

		if 'title' in attrib:
			title = attrib['title'].replace('"', '\\"')
			return ['[%s](%s "%s")' % (text, href, title)]
		else:
			return ['[%s](%s)' % (text, href)]

	def dump_img(self, tag, attrib, strings=None):
		src = attrib.get('src', '')
		text = attrib.get('alt', '')

		if self.linker:
			# Export mode: resolve links through linker and export as standard markdown
			text = '' if text == src else text # check before linker changes src
			src = self.linker.img(src)

		# Pandoc-style dimensions: ![alt](src){width=500px height=20px}
		opts = []
		if myid := attrib.get('id'):
			opts.append('#' + str(myid))

		for k, v in sorted(attrib.items()):
			if k in ('src', 'alt', 'id', 'title') or k.startswith('_'):
				continue
			elif v: # skip None, "" and 0
				if k in ('width', 'height'):
					v = "%spx" % v
				elif k == 'href' and self.linker:
					v = self.linker.link(v)

				data = encode_xml_attrib(v)
				if re.match('^\\w+$', data):
					opts.append('%s=%s' % (k, data))
				else:
					opts.append('%s="%s"' % (k, data))

		props = '{%s}' % (' '.join(opts)) if len(opts) > 0 else ''

		if ' ' in src:
			src = '<' + src + '>'
		elif not _has_valid_href_parenthesis(src):
			src = src.replace('(', '\\(').replace(')', '\\)')

		if title := attrib.get('title'):
			title = str(title).replace('"', '\\"')
			return ['![%s](%s "%s")%s' % (text, src, title, props)]
		else:
			return ['![%s](%s)%s' % (text, src, props)]

	dump_object_fallback = dump_pre

	def dump_table(self, tag, attrib, strings):
		table = []
		rows = strings

		aligns, wraps = TableParser.get_options(attrib)
		maxwidths = TableParser.width2dim(rows)
		rowline = lambda row: TableParser.rowline(row, maxwidths, aligns)

		if self.native:
			table.append(TableParser.headline(rows[0], maxwidths, aligns, wraps) + '\n')
		else:
			# Pandoc supports table format, but without wrapping logic
			table.append(rowline(rows[0]) + '\n')

		table.append(TableParser.headsep(maxwidths, aligns, x='|', y='-') + '\n')
		table.extend(rowline(row) + '\n' for row in rows[1:])
		return table

	def dump_td(self, tag, attrib, strings):
		text = ''.join(strings) if strings else ''
		return [escape_string(text.replace('\n', '<br>'), '|')]

	dump_th = dump_td

	def dump_line(self, tag, attrib, strings=None):
		return '---\n'
