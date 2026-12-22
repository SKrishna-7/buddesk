"""Load the GTK and GNOME mixer typelibs used by the Ubuntu application."""
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GIRepository", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GIRepository, GLib, Gtk, Pango

GIRepository.Repository.prepend_search_path("/usr/lib/gnome-shell")
GIRepository.Repository.prepend_library_path("/usr/lib/gnome-shell")
gi.require_version("Gvc", "1.0")
from gi.repository import Gvc
