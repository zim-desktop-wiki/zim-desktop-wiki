# Copyright 2011 NorfCran <norfcran@gmail.com>
# License:  same as zim (gpl)


from zim.errors import Error
from zim.plugins import PluginClass
from zim.actions import action
from zim.base.naturalsort import natural_sort_key
from zim.gui.pageview import PageViewExtension
from zim.gui.pageview.serialize import textbuffer_internal_serialize_range, textbuffer_internal_insert_at_cursor
from zim.gui.pageview.textbuffer import is_numbered_bullet_re


#~ import logging

#~ logger = logging.getLogger('zim.plugins.linesorter')


def _numbered_bullet_kind(bullet):
	'''Tell apart the styles of numbered bullet
	@param bullet: a bullet, as returned by C{TextBuffer.get_bullet()}
	@returns: C{"number"} for "1.", C{"letter"} for "a.", C{"auto"} for "#.",
	or C{None} if this is not a numbered bullet at all
	'''
	if bullet is None or not is_numbered_bullet_re.match(bullet):
		return None
	elif bullet[0].isdigit():
		return 'number'
	elif bullet[0] == '#':
		return 'auto'
	else:
		return 'letter'


def _sort_lines(lines, reverse=False):
	'''Sort lines, keeping indented lines below the line they belong to
	@param lines: list of tuples C{(indent, sort_key, linedata)}
	@param reverse: if C{True} reverse the order on all indent levels
	@returns: sorted list of the same tuples
	'''
	if not lines:
		return []

	# Sub items before the first top level line belong to a line outside of
	# this list. They stay in front, else they end up below another parent.
	indent = min(line[0] for line in lines)
	orphans = []
	blocks = [] # list of (line, sub_lines)
	for line in lines:
		if line[0] == indent:
			blocks.append((line, []))
		elif blocks:
			blocks[-1][1].append(line)
		else:
			orphans.append(line)

	blocks.sort(key=lambda b: b[0][1])
	if reverse:
		blocks.reverse()

	sorted_lines = _sort_lines(orphans, reverse)
	for line, sub_lines in blocks:
		sorted_lines.append(line)
		sorted_lines.extend(_sort_lines(sub_lines, reverse))
	return sorted_lines


class LineSorterPlugin(PluginClass):

	plugin_info = {
		'name': _('Line Sorter'), # T: plugin name
		'description': _('''\
This plugin sorts selected lines in alphabetical order.
If the list is already sorted the order will be reversed
(A-Z to Z-A). Additional features: move text lines up or down,
duplicate or remove lines of text.
'''), # T: plugin description
		'author': 'NorfCran',
		'help': 'Plugins:Line Sorter',
	}


class NoSelectionError(Error):

	def __init__(self):
		Error.__init__(self, _('Please select more than one line of text'))
			# T: Error message for linesorter plugin


class LineSorterPageViewExtension(PageViewExtension):

	def _get_selected_lines(self, buffer):
		try:
			start, end = buffer.get_selection_bounds()
		except ValueError:
			raise NoSelectionError()

		first = start.get_line()
		last = end.get_line()
		if end.starts_line():
			last -= 1 # Visually includes trailing newline, but not next line
		return first, last

	def _get_iters_one_or_more_lines(self, buffer):
		try:
			first, last = self._get_selected_lines(buffer)
		except NoSelectionError:
			iter = buffer.get_insert_iter()
			start, end = buffer.get_line_bounds(iter.get_line())
		else:
			start, x = buffer.get_line_bounds(first)
			y, end = buffer.get_line_bounds(last)

		return start, end

	@action(_('_Sort lines'), menuhints='edit') # T: menu item
	def sort_selected_lines(self):
		buffer = self.pageview.textview.get_buffer()
		first_lineno, last_lineno = self._get_selected_lines(buffer)
		if first_lineno == last_lineno:
			raise NoSelectionError()

		with buffer.user_action:
			# Get iters for full selection
			iter_end_line = buffer.get_iter_at_line(last_lineno)
			iter_end_line.forward_line() # include \n at end of line
			if iter_end_line.is_end() and not iter_end_line.starts_line():
				# no \n at end of buffer, insert it
				buffer.insert(iter_end_line, '\n')
				iter_end_line = buffer.get_end_iter()
			iter_begin_line = buffer.get_iter_at_line(first_lineno)

			# Make a list of tuples, first element of each tuple is
			# the indent level, second element is text only sort key
			# (no formatting), third element is buffer data per line
			lines = []
			for line_nr in range(first_lineno, last_lineno + 1):
				start, end = buffer.get_line_bounds(line_nr)
				text = start.get_text(end)
				linedata = textbuffer_internal_serialize_range(buffer, start, end)
				lines.append((buffer.get_indent(line_nr), natural_sort_key(text), linedata))
			#~ logger.debug("Content of selected lines (text, tree): %s", lines)

			# Sort the list of tuples
			sorted_lines = _sort_lines(lines)
			if lines == sorted_lines: # reverse if already sorted
				sorted_lines = _sort_lines(lines, reverse=True)
			#~ logger.debug("Sorted lines: %s",  sorted_lines)

			# Replace selection
			buffer.delete(iter_begin_line, iter_end_line)
			for line in sorted_lines:
				textbuffer_internal_insert_at_cursor(buffer, line[2])


	def move_line(self, offset):
		'''Move line at the current cursor position up or Down
		@param offset: number of lines to move down, or up if value is negative
		'''
		buffer = self.pageview.textview.get_buffer()
		start, end = self._get_iters_one_or_more_lines(buffer)

		# do nothing if target is before begin or after end of document
		if (offset > 0 and end.is_end()) or (offset < 0 and start.is_start()):
			return

		# remember offset of cursor/selection bound
		has_selection = buffer.get_has_selection()
		if has_selection:
			sel_start, sel_end = buffer.get_selection_bounds()
			sel_start_offset = sel_start.get_line_offset()
			sel_end_offset = sel_end.get_line_offset()
			sel_end_lines = sel_end.get_line() - sel_start.get_line()
		else:
			cursor = buffer.get_insert_iter()
			cursor_offset = cursor.get_line_offset()

		# In a numbered list the bullet belongs to the position, not to the
		# line - so remember the number of the top most line we are about to
		# touch. Without this the moved line takes its old number along and
		# the automatic renumbering has no way to tell what the list started
		# with.
		first_line = start.get_line()
		top_line = min(first_line, first_line + offset)
		top_bullet = buffer.get_bullet(top_line)
		top_kind = _numbered_bullet_kind(top_bullet)
		top_indent = buffer.get_indent(top_line)

		# get copy tree
		assert start.starts_line()
		linedata = textbuffer_internal_serialize_range(buffer, start, end)

		with buffer.user_action:
			# delete lines and insert at target
			buffer.place_cursor(start)
			buffer.delete(start, end)
			iter = buffer.get_insert_iter()
			if offset > 0:
				iter.forward_lines(offset)
			else:
				iter.backward_lines(abs(offset))
			buffer.place_cursor(iter)

			# Fixup line end if we move down towards end of buffer without
			# newline at end of buffer
			if not iter.starts_line():
				buffer.insert_at_cursor('\n')
				iter = buffer.get_insert_iter()

			# actual insert
			insert_line = iter.get_line()
			textbuffer_internal_insert_at_cursor(buffer, linedata)

			# Fixup line end if selection happened to be end of buffer without newline
			# and moving up
			iter = buffer.get_insert_iter()
			if not iter.starts_line():
				buffer.insert_at_cursor('\n')

			# Give the top most affected line its original number back and
			# renumber the list from there. Lines above it were not touched,
			# so "top_line" is still valid. Only do so when the line that ended
			# up there belongs to the same list: same indent level and same
			# style of numbering. Else we would e.g. turn a checkbox into a
			# number, or renumber a sub list item with the number of its parent
			if top_kind is not None \
			and _numbered_bullet_kind(buffer.get_bullet(top_line)) == top_kind \
			and buffer.get_indent(top_line) == top_indent:
				buffer.set_bullet(top_line, top_bullet) # also renumbers downward

			# redo selection/place cursor at same position
			if has_selection:
				start = buffer.get_iter_at_line_offset(insert_line, sel_start_offset)
				end = buffer.get_iter_at_line_offset(insert_line + sel_end_lines, sel_end_offset)
				buffer.select_range(start, end)
			else:
				iter = buffer.get_iter_at_line_offset(insert_line, cursor_offset)
				buffer.place_cursor(iter)

			self.pageview.scroll_cursor_on_screen()


	@action(_('_Move Line Up'), accelerator='<Primary>Up', menuhints='edit')  # T: Menu item
	def move_line_up(self):
		'''Menu action to move line up'''
		self.move_line(-1)


	@action(_('_Move Line Down'), accelerator='<Primary>Down', menuhints='edit')  # T: Menu item
	def move_line_down(self):
		'''Menu action to move line down'''
		self.move_line(1)


	@action(_('_Duplicate Line'), accelerator='<Primary><Shift>D', menuhints='edit')  # T: Menu item
	def duplicate_line(self):
		'''Menu action to duplicate line'''
		buffer = self.pageview.textview.get_buffer()
		start, end = self._get_iters_one_or_more_lines(buffer)
		# Remove newline to standardize linedata text
		if not end.is_end():
			end.backward_char()
		linedata = textbuffer_internal_serialize_range(buffer, start, end)
		with buffer.user_action:
			buffer.place_cursor(end)
			buffer.insert_at_cursor('\n')
			textbuffer_internal_insert_at_cursor(buffer, linedata)


	@action(_('_Remove Line'), accelerator='<Primary><Shift>K', menuhints='edit')  # T: Menu item
	def remove_line(self):
		'''Menu action to remove line at the current cursor position'''
		buffer = self.pageview.textview.get_buffer()
		start, end = self._get_iters_one_or_more_lines(buffer)
		buffer.delete(start, end)
		buffer.set_modified(True)
		buffer.update_editmode()
