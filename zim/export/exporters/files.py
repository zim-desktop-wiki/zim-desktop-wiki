
# Copyright 2008-2014 Jaap Karssenberg <jaap.karssenberg@gmail.com>

from functools import partial
from os.path import realpath
from unicodedata import normalize

import logging

logger = logging.getLogger('zim.export')

from zim.base import MovingWindowIter

from zim.errors import Error
from zim.notebook import Path
from zim.formats import get_format

from zim.export.exporters import Exporter, createIndexPage
from zim.export.layouts import ExportLayout
from zim.export.linker import ExportLinker
from zim.export.template import ExportTemplateContext

from zim.fs import adapt_from_oldfs
from zim.newfs import FS_CASE_SENSITIVE, SEP, FileNotFoundError, LocalFile, LocalFolder


def _list_attachments(notebook, page, layout):
	source = notebook.get_attachments_dir(page)
	target = layout.attachments_dir(page)
	try:
		return [(file, target.file(file.basename)) for file in source.list_files()]
	except FileNotFoundError:
		return []


class _ExportPlan(ExportLayout):
	'''Per-export layout shared by the writer and all its linkers.

	Keep attachment filenames intact, since attachments can reference each
	other. Reserve all fixed destinations and directories before assigning
	page names, so forward links and the index use the same mapping.
	Only consider this export's outputs, not files left by an earlier run.
	'''

	def __init__(self, layout, pages, template, index_page=None, single_file=None):
		self._layout = layout
		self._notebook = pages.notebook
		self.relative_root = layout.relative_root
		self._occupied = {}
		self._folders = set()
		self._page_files = {}
		self.attachments = {}

		# export_resources replaces the entire tree, including old files.
		self._resource_key = None
		if template.resources_dir and template.resources_dir.exists():
			resources = self.resources_dir()
			owner = _('template resources "%s"') % template.resources_dir.path
			self._reserve(resources, owner)
			self._resource_key = self._key(resources)
		if single_file:
			self._reserve(single_file, _('export file'))

		sources = [pages.notebook.config.file]
		for page in pages:
			sources.append(page.source_file)
			path = Path(page.name) # Don't keep parsed pages in memory
			self.attachments[path] = _list_attachments(pages.notebook, path, layout)
			for source, dest in self.attachments[path]:
				sources.append(source)
				owner = _('attachment "%s"') % source.path
				self._require_parents(dest, owner)
				self._reserve(dest, owner)

		if not single_file:
			if index_page and pages.prefix:
				index_page = pages.prefix + index_page.name
			self._plan_pages(index_page)

		# Overwriting a previous export must never remove an input file.
		for source in sources:
			if source and self._owner(self._key(source)):
				raise Error(_('Export would overwrite notebook file "%s". Choose another destination.')
					% source.path)

	def __iter__(self):
		for path in self.attachments:
			yield self._notebook.get_page(path)

	def _plan_pages(self, index_page):
		for path in self.attachments:
			file = self._layout.page_file(path)
			self._require_parents(file, _('page "%s"') % path.name)
			self._page_files[path] = file
		if index_page:
			owner = _('generated index "%s"') % index_page.name
			self._require_parents(self._layout.page_file(index_page), owner)

		# A fallback name must not displace a later page or a requested index.
		conflicts = []
		for path, file in self._page_files.items():
			if self._owner(self._key(file)):
				conflicts.append(path)
			else:
				self._reserve(file, path.name)

		self.index_page = self._allocate(index_page, 'index') if index_page else None
		for path in conflicts:
			alternate = self._allocate(path, 'page')
			self._page_files[path] = self._layout.page_file(alternate)

	@staticmethod
	def _key(file):
		# Existing output folders may be symlinks to the same directory.
		path = realpath(file.path) if isinstance(file, (LocalFile, LocalFolder)) else file.path
		return path if FS_CASE_SENSITIVE else normalize('NFC', path.casefold())

	def _owner(self, key):
		if self._resource_key and key.startswith(self._resource_key + SEP):
			key = self._resource_key
		return self._occupied.get(key)

	def _reserve(self, file, owner):
		key = self._key(file)
		first = self._owner(key)
		if first:
			raise Error(_('Export conflict at "%(path)s" between %(first)s and %(second)s.')
				% {'path': file.path, 'first': first, 'second': owner})
		self._occupied[key] = owner

	def _require_parents(self, file, owner):
		for folder in file.parents():
			if folder == self.relative_root:
				break
			key = self._key(folder)
			if key in self._folders:
				break
			self._reserve(folder, owner)
			self._folders.add(key)

	def _allocate(self, path, suffix):
		candidate = path
		name = path.name + '-' + suffix
		# At most N + 1 distinct candidates are needed for N occupied paths.
		for i in range(1, len(self._occupied) + 2):
			file = self._layout.page_file(candidate)
			if not self._owner(self._key(file)):
				self._reserve(file, candidate.name)
				if candidate != path:
					logger.info('Exporting %s as %s to avoid a name conflict', path, file)
				return candidate
			candidate = Path(name if i == 1 else name + '-%i' % i)
		raise Error(_('No unique export filename for page "%s"') % path.name)

	def page_file(self, page):
		return self._page_files.get(page) or self._layout.page_file(page)

	def attachments_dir(self, page):
		return self._layout.attachments_dir(page)

	def resources_dir(self):
		return self._layout.resources_dir()


class FilesExporterBase(Exporter):
	'''Base class for exporters that export to files'''

	def __init__(self, layout, template, format, document_root_url=None):
		'''Constructor
		@param layout: a L{ExportLayout} to map pages to files
		@param template: a L{Template} object
		@param format: the format for the file content
		@param document_root_url: optional URL for the document root
		'''
		self.layout = layout
		self.template = template
		self.format = get_format(format) # XXX
		self.document_root_url = document_root_url

	def export_attachments_iter(self, notebook, page, plan=None):
		files = plan.attachments[page] if plan else _list_attachments(notebook, page, self.layout)
		for file, targetfile in files:
			yield file
			if targetfile.exists():
				targetfile.remove() # Export does overwrite by default
			file.copyto(targetfile)

	def export_resources(self):
		dir = self.layout.resources_dir()

		# Copy icons -- TODO should we define default resources somewhere ?
		#~ for name in ('checked-box', 'unchecked-box', 'xchecked-box'):
			#~ icon = data_file('pixmaps/%s.png' % name)
			#~ file = dir.file(name + '.png')
			#~ icon.copyto(file)

		# Copy template resources (can overwrite icons)
		if self.template.resources_dir \
		and self.template.resources_dir.exists():
			if dir.exists(): # Export does overwrite by default
				dir.remove_children()
				dir.remove()

			resources = self.template.resources_dir
			resources = adapt_from_oldfs(resources)
			resources.copyto(dir)


class MultiFileExporter(FilesExporterBase):
	'''Exporter that exports each page to a single file'''

	def __init__(self, layout, template, format, index_page=None, document_root_url=None):
		'''Constructor
		@param layout: a L{ExportLayout} to map pages to files
		@param template: a L{Template} object
		@param format: the format for the file content
		@param index_page: a page to output the index or C{None}
		@param document_root_url: optional URL for the document root
		'''
		FilesExporterBase.__init__(self, layout, template, format, document_root_url)
		if index_page:
			if isinstance(index_page, str):
				self.index_page = Path(Path.makeValidPageName(index_page))
			else:
				self.index_page = index_page
		else:
			self.index_page = None
		# TODO make index_page generic special page in output selection

	def export_iter(self, pages):
		plan = _ExportPlan(self.layout, pages, self.template, self.index_page)
		self.export_resources()

		for prev, page, next in MovingWindowIter(plan):
			yield page
			try:
				self.export_page(pages.notebook, page, pages, prevpage=prev, nextpage=next, plan=plan)
				yield from self.export_attachments_iter(pages.notebook, page, plan)
			except:
				logger.exception('Error while exporting: %s', page.name)
				raise

		if plan.index_page:
			logger.info('Export index: %s', plan.index_page)
			yield plan.index_page
			self.export_index(plan.index_page, pages, plan)

	def export_page(self, notebook, page, pages, prevpage=None, nextpage=None, plan=None):
		layout = plan or self.layout
		file = layout.page_file(page)
		if file.exists():
			file.remove() # export does overwrite by default

		linker_factory = partial(ExportLinker,
			notebook=notebook,
			layout=layout,
			output=file,
			usebase=self.format.info['usebase'],
			document_root_url=self.document_root_url
		)
		dumper_factory = self.format.Dumper # XXX

		context = ExportTemplateContext(
			notebook,
			linker_factory, dumper_factory,
			title=page.get_title(),
			content=[page],
			home=notebook.get_home_page(),
			up=None, # TODO
			prevpage=prevpage, nextpage=nextpage,
			links={'index': plan.index_page if plan else self.index_page},
			index_generator=pages.index,
			index_page=page,
		)

		lines = []
		self.template.process(lines, context)
		file.writelines(lines)

	def export_index(self, index_page, pages, plan=None):
		if pages.prefix and plan is None:
			index_page = pages.prefix + index_page.name

		page = createIndexPage(pages.notebook, index_page, pages.prefix)
		self.export_page(pages.notebook, page, pages, plan=plan)


class SingleFileExporter(FilesExporterBase):
	'''Exporter that exports all page to the same file'''

	# TODO make robust for errors during page iteration - needs to be in template code - allow removing try .. except in multifile above ?

	def export_iter(self, pages, final_file=None):
		# MHTML renders to a temporary file before writing its final archive.
		plan = _ExportPlan(self.layout, pages, self.template, single_file=final_file or self.layout.file)
		self.export_resources()

		linker_factory = partial(ExportLinker,
			notebook=pages.notebook,
			layout=self.layout,
			output=self.layout.file,
			usebase=self.format.info['usebase'],
			document_root_url=self.document_root_url
		)
		dumper_factory = self.format.Dumper # XXX

		context = ExportTemplateContext(
			pages.notebook,
			linker_factory, dumper_factory,
			title=pages.title, # XXX
			content=plan,
			special=None, # TODO
			home=None,  # TODO
			links=None,
			index_generator=pages.index,
			index_page=None,
		)

		lines = []
		self.template.process(lines, context)
		if self.layout.file.exists():
			self.layout.file.remove() # export does overwrite by default
		self.layout.file.writelines(lines)

		# TODO incremental write to save memory on large notebooks...
		# TODO also yield while exporting main page

		for page in plan:
			yield page
			yield from self.export_attachments_iter(pages.notebook, page, plan)


#~ class StaticFileExporter(SingleFileExporter):

	# Single file, but link files with absolute path
	# used e.g. for print-to-browser

	# TODO overload to prevent copying files
