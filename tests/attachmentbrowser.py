
# Copyright 2012,2015 Jaap Karssenberg <jaap.karssenberg@gmail.com>





import tests

import time
import types
import hashlib

from gi.repository import Gdk

from zim.config.dicts import ConfigDict
from zim.gui.clipboard import pack_urilist
from zim.newfs import LocalFile, LocalFolder

from zim.plugins.attachmentbrowser import AttachmentBrowserPluginWidget

from zim.plugins.attachmentbrowser.thumbnailer import *
from zim.plugins.attachmentbrowser.filebrowser import FileBrowserIconView


@tests.slowTest
class TestThumbnailCreators(tests.TestCase):

	creators = [pixbufThumbnailCreator]

	def runTest(self):
		for creator in self.creators:
			thumbdir = self.setUpFolder(name=creator.__name__, mock=tests.MOCK_ALWAYS_REAL)
			thumbdir.touch()

			dir = tests.ZIM_DATA_FOLDER.folder('pixmaps')
			for i, basename in enumerate(dir.list_names()):
				if basename.endswith('.svg'):
					continue # fails on windows in some cases
				if basename.endswith('.ico'):
					continue # Support removed in gdk-pixbuf 2.42.11
				file = dir.file(basename)
				thumbfile = thumbdir.file('thumb--' + basename)

				self.assertFalse(thumbfile.exists())
				pixbuf = creator(file, thumbfile, THUMB_SIZE_NORMAL)
				self.assertIsInstance(pixbuf, GdkPixbuf.Pixbuf)
				self.assertTrue(thumbfile.exists())

				pixbuf = GdkPixbuf.Pixbuf.new_from_file(thumbfile.path)
				self.assertEqual(pixbuf.get_option('tEXt::Thumb::URI'), file.uri)
				self.assertTrue(pixbuf.get_option('tEXt::Thumb::URI').startswith('file:///'))
					# Specific requirement of spec to use file:/// and not file://localhost/
				self.assertEqual(int(pixbuf.get_option('tEXt::Thumb::MTime')), int(file.mtime()))

			self.assertTrue(i > 3)

			src_file = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL).file('test.txt')
			src_file.write('Test 123\n')
			thumbfile = thumbdir.file('thumb-test.txt')
			self.assertRaises(
				ThumbnailCreatorFailure,
				creator, src_file, thumbfile, THUMB_SIZE_NORMAL
			)

@tests.slowTest
class TestThumbnailManager(tests.TestCase):

	def testThumbnailFile(self):
		manager = ThumbnailManager()

		folder = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		file = folder.file('./foo-\u00e8\u00e1\u00f1.png') # non-existing path with unicode name
		self.assertTrue('%C3%A8%C3%A1%C3%B1' in file.uri) # utf encoded!
		try:
			basename = hashlib.md5(file.uri.encode('ascii'), usedforsecurity=False).hexdigest() + '.png'
		except:
			basename = hashlib.md5(file.uri.encode('ascii')).hexdigest() + '.png'
			
		for file, size, wanted in (
			(file, 28, LOCAL_THUMB_STORAGE_NORMAL.file(basename)),
			(file, 64, LOCAL_THUMB_STORAGE_NORMAL.file(basename)),
			(file, 128, LOCAL_THUMB_STORAGE_NORMAL.file(basename)),
			(file, 200, LOCAL_THUMB_STORAGE_LARGE.file(basename)),
			(file, 500, LOCAL_THUMB_STORAGE_LARGE.file(basename)),
		):
			thumbfile = manager.get_thumbnail_file(file, size)
			self.assertEqual(thumbfile, wanted)
			self.assertTrue(len(thumbfile.basename) == 32 + 4) # lenght hexdigest according to spec + ".png"

	def removeThumbnail(self, manager, file):
		# Remove and assert thumbnail does not exist
		manager.remove_thumbnails(file)
		for size in (THUMB_SIZE_NORMAL, THUMB_SIZE_LARGE):
			thumbfile = manager.get_thumbnail_file(file, size)
			self.assertFalse(thumbfile.exists(), msg="File exists: %s" % thumbfile)

	def testCreateThumbnail(self):
		manager = ThumbnailManager()

		dir = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		file = dir.file('zim.png')
		tests.ZIM_DATA_FOLDER.file('zim.png').copyto(file)
		self.assertTrue(file.exists())
		self.assertTrue(file.isimage())
		self.removeThumbnail(manager, file)

		# Thumbfile does not exist
		thumbfile, pixbuf = manager.get_thumbnail(file, 64, create=False)
		self.assertEqual((thumbfile, pixbuf), (None, None))

		thumbfile, pixbuf = manager.get_thumbnail(file, 64)
		self.assertTrue(thumbfile.exists())
		self.assertIsInstance(pixbuf, GdkPixbuf.Pixbuf)

		thumbfile, pixbuf = manager.get_thumbnail(file, 64)
		self.assertTrue(thumbfile.exists())
		self.assertIsInstance(pixbuf, GdkPixbuf.Pixbuf)

		if os.name != 'nt': # Windows support chmod() is limitted
			import stat
			mode = os.stat(thumbfile.path).st_mode
			self.assertEqual(stat.S_IMODE(mode), 0o600)
			mode = os.stat(thumbfile.parent().parent().path).st_mode # thumnails dir
			self.assertEqual(stat.S_IMODE(mode), 0o700)

		# Change mtime to make thumbfile invalid
		oldmtime = file.mtime()
		os.utime(file.path, None)
		self.assertNotEqual(file.mtime(), oldmtime)

		thumbfile, pixbuf = manager.get_thumbnail(file, 64, create=False)
		self.assertEqual((thumbfile, pixbuf), (None, None))

		thumbfile, pixbuf = manager.get_thumbnail(file, 64)
		self.assertTrue(thumbfile.exists())
		self.assertIsInstance(pixbuf, GdkPixbuf.Pixbuf)

		# ensure next call to get_thumbnail cannot call create_thumbnail
		manager.create_thumbnail = None

		thumbfile, pixbuf = manager.get_thumbnail(file, 64)
		self.assertTrue(thumbfile.exists())
		self.assertIsInstance(pixbuf, GdkPixbuf.Pixbuf)

		# Test remove
		self.removeThumbnail(manager, file)


@tests.slowTest
class TestThumbnailQueue(tests.TestCase):

	def testQueue(self):
		queue = ThumbnailQueue()
		self.assertTrue(queue.queue_empty())

		# Test input / output
		src_file = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL).file('test.txt')
		src_file.write('Test 123\n')
		queue.queue_thumbnail_request(src_file, 64)
			# put an error in the queue

		dir = tests.ZIM_DATA_FOLDER.folder('pixmaps')
		pixmaps = set()
		for basename in dir.list_names():
			if basename.endswith('.svg'):
				continue # fails on windows in some cases
			if basename.endswith('.ico'):
				continue # Support removed in gdk-pixbuf 2.42.11

			file = dir.file(basename)
			pixmaps.add(file.path)
			queue.queue_thumbnail_request(file, 64)

		self.assertFalse(queue.queue_empty())

		with tests.LoggingFilter('zim.plugins.attachmentbrowser', 'Exception'):
			queue.start()

			seen = set()
			i = len(pixmaps)
			while i > 0:
				i -= 1
				file, size, thumbfile, pixbuf, mtime = queue.get_ready_thumbnail(block=True)
				seen.add(file.path)
				self.assertEqual(size, 64)
				self.assertTrue(thumbfile.exists())
				self.assertIsInstance(pixbuf, GdkPixbuf.Pixbuf)
				self.assertEqual(mtime, file.mtime())

		self.assertEqual(seen, pixmaps)

		# Test clear
		self.assertTrue(queue.queue_empty())
		for path in pixmaps:
			file = LocalFile(path)
			queue.queue_thumbnail_request(file, 64)
		self.assertFalse(queue.queue_empty())
		queue.start()
		time.sleep(0.1)
		queue.clear_queue()
		self.assertTrue(queue.queue_empty())

	def testError(self):

		def creator_with_failure(*a):
			raise ThumbnailCreatorFailure

		def creator_with_error(*a):
			raise ValueError

		file = tests.ZIM_DATA_FOLDER.file('zim.png')
		self.assertTrue(file.exists())
		self.assertTrue(file.isimage())

		for creator in creator_with_failure, creator_with_error:
			#~ print(">>", creator.__name__)
			queue = ThumbnailQueue(creator)
			queue.queue_thumbnail_request(file, 64)

			with tests.LoggingFilter('zim.plugins.attachmentbrowser', 'Exception'):
				queue.start()
				while not queue.queue_empty():
					r = queue.get_ready_thumbnail()
					self.assertIsNone(r[0], None)


@tests.slowTest
class TestFileBrowserIconView(tests.TestCase):

	def runTest(self):
		opener = tests.MockObject()
		iconview = FileBrowserIconView(opener)

		dir = tests.ZIM_DATA_FOLDER.folder('pixmaps')
		iconview.set_folder(dir)

		# simulate idle events
		while not iconview._thumbnailer.queue_empty():
			iconview._on_check_thumbnail_queue()

		# refresh while nothing changed
		iconview.refresh()
		while not iconview._thumbnailer.queue_empty():
			iconview._on_check_thumbnail_queue()

		iconview.teardown_folder()


@tests.slowTest
class TestFileBrowserPlaceholder(tests.TestCase):
	'''Test drag & drop onto the "No attachments" placeholder

	See https://github.com/zim-wiki/zim-desktop-wiki/issues/2609
	'''

	def makeWidget(self, folder):
		preferences = ConfigDict()
		preferences.setdefault('use_thumbnails', False)
		preferences.setdefault('thumbnail_svg', False)

		extension = types.SimpleNamespace(uistate=ConfigDict())
		widget = AttachmentBrowserPluginWidget(extension, tests.MockObject(), preferences)
		widget.set_folder(folder)
		return widget

	def getPlaceholder(self, widget):
		return widget._stack.get_child_by_name('placeholder')

	def dropOnPlaceholder(self, widget, uris, action):
		placeholder = self.getPlaceholder(widget)
		target = tests.MockObject(return_values={'name': 'text/uri-list'})
		selectiondata = tests.MockObject(return_values={
			'get_target': target,
			'get_data': pack_urilist(uris),
		})
		dragcontext = tests.MockObject(return_values={'get_selected_action': action})

		# Simulate drag and drop
		widget.iconview.on_drag_data_received(placeholder, dragcontext, 0, 0, selectiondata, 0, 0)

	def testPlaceholderIsDragDestination(self):
		folder = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		widget = self.makeWidget(folder)

		# Empty folder shows the "No attachments" placeholder
		self.assertEqual(len(widget.iconview.get_model()), 0, 
		                 "Attachment browser not starting from empty")
		self.assertEqual(widget._stack.get_visible_child_name(), 'placeholder',
		                 "Attachment browser placeholder panel not found")

		placeholder = self.getPlaceholder(widget)
		self.assertIsNotNone(placeholder.drag_dest_get_target_list(), 
		                     "Attachment browser placeholder panel not initialized")

	def testDropOnPlaceholderCopiesFile(self):
		src_dir = self.setUpFolder(name='source', mock=tests.MOCK_ALWAYS_REAL)
		src_file = src_dir.file('file1.txt')
		src_file.write('Content 123\n')

		folder = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		widget = self.makeWidget(folder)
		self.assertEqual(len(widget.iconview.get_model()), 0, 
		                 "Attachment browser not starting from empty")

		changes = []
		widget.iconview.connect('folder-changed', lambda *a: changes.append(a))

		self.dropOnPlaceholder(widget, [src_file.uri], Gdk.DragAction.COPY)

		dst_file = folder.file('file1.txt')
		self.assertTrue(dst_file.exists(), "File copy failed")
		self.assertEqual(dst_file.read().rstrip('\n'), 'Content 123', 
		                 "File content not as expected")
		self.assertTrue(src_file.exists(), "File not found") # COPY keeps the source file
		self.assertEqual(len(widget.iconview.get_model()), 1, 
		                 "Expected 1 file in attachment folder")
		self.assertEqual(widget._stack.get_visible_child_name(), 'iconview',
		                 "UI did not update to show files after copy")
		self.assertTrue(changes, 'folder-changed was not emitted')

	def testDropOnPlaceholderMovesFile(self):
		src_dir = self.setUpFolder(name='source', mock=tests.MOCK_ALWAYS_REAL)
		src_file = src_dir.file('file1.txt')
		src_file.write('Content 123\n')

		folder = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		widget = self.makeWidget(folder)
		self.assertEqual(len(widget.iconview.get_model()), 0, 
		                 "Attachment browser not starting from empty")

		self.dropOnPlaceholder(widget, [src_file.uri], Gdk.DragAction.MOVE)

		self.assertFalse(src_file.exists(), "File should not exist") # MOVE removes the source file
		dst_file = folder.file('file1.txt')
		self.assertTrue(dst_file.exists(), "Failure to copy test file")
		self.assertEqual(dst_file.read().rstrip('\n'), 'Content 123', 
		                 "File content not as expected")
		self.assertEqual(len(widget.iconview.get_model()), 1, 
		                 "Expected 1 file in attachment folder")
		self.assertEqual(widget._stack.get_visible_child_name(), 'iconview',
		                 "UI did not update to show files after copy")

	def testDropOnPlaceholderMultipleFiles(self):
		src_dir = self.setUpFolder(name='source', mock=tests.MOCK_ALWAYS_REAL)
		src_files = []
		for name in ('file1.txt', 'file2.txt'):
			file = src_dir.file(name)
			file.write(name + '\n')
			src_files.append(file)

		folder = self.setUpFolder(mock=tests.MOCK_ALWAYS_REAL)
		widget = self.makeWidget(folder)
		self.assertEqual(len(widget.iconview.get_model()), 0, 
		                 "Attachment browser not starting from empty")

		self.dropOnPlaceholder(widget, [f.uri for f in src_files], Gdk.DragAction.COPY)

		for name in ('file1.txt', 'file2.txt'):
			self.assertTrue(folder.file(name).exists(), f"File not found: {name}")
		self.assertEqual(len(widget.iconview.get_model()), 2,
		                 "Expected 2 files in attachment folder")
		self.assertEqual(widget._stack.get_visible_child_name(), 'iconview',
		                "UI did not update to show files after copy")


## Plugin & extention objects are loaded in generic "plugins" test ##
