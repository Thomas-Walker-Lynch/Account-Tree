# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Window - the Account-Tree resource window

One window shows the resources of one account, the window account, runs
under it, and acts with its authority. So a window means the same thing
however many are open on one desktop: what it offers is what its account can
do. The window button of an account below asks the request gate to open that
account's window, which the gate starts as a session of that account, on this
window's display, as enter starts a shell; it is the window the account would
get from a shell of its own.

The initial window is small: a line naming the window account, a row of three
buttons, account, file and sound, and the result of the last request, with the
button opening the log of them all. Each button opens a window of its own, a
framed area in which every option is visible without menus. An option that
does not apply, or has no implementation yet, is shown greyed out. Pointing at
any option shows what it does in a tooltip.

  account        the window account, then every account below it, depth first,
                 a row for each: its name, then a button for each thing done
                 to an account, window, enter, run, share, make child, rename
                 and deallocate, then its state. What an account does to
                 another is done from above, so the window account's own row
                 has what it does for itself alone
  file           copy, move, share, open and delete the files of the window
                 account and the accounts below it, from the source, on the
                 left, to the destination, on the right
  sound          in the login account's window alone, as it owns the tree's
                 sound: the two matrices of the tree's buses, every account
                 of the tree, the devices and the buses as rows, and the
                 input weights and broadcast strengths; see
                 document/design_audio.html

From the account window:

  share          the accounts the account of the row is shared with on this
                 system, sharing with another, and ending a share
  make resource  the kinds of resource, by group

And from the initial window:

  settings       the command the run button gives an account, and those the
                 files window opens a file and a directory with
  request log    what each request did, as the request interpreter reported
                 it, or why it was refused

A button's label is written as RT writes an identifier: small letters, but
for a proper noun, as in WireGuard tunnel.

The window keeps what it remembers between openings, its request log, the
size of each window, the windows open when it closed, and the files
window's panels and choices, in Account-Tree_window.sqlite3 in the top of its
account's home; see Window·State.py.

Every change is a request to the request gate, made through the work
functions of Request·Composer.py, the same ones the commands call; the
guard decides. The window reads the tree from the names of the system
accounts, AccountTree.py, and the sound of an account with the request
sound_show. A request blocks the window for the moment it takes.

The window is drawn with GTK 4, the toolkit of the desktop's own programs,
so it opens on Wayland directly, or on X when that is what the session has.
"""

import os ,posixpath ,shlex ,shutil ,subprocess ,threading ,time ,traceback

import AccountTree
import Notice
import Version
import Window·State as WindowState
import ResourceKind
import Share

GTK__MISSING = """\
Account-Tree window: GTK 4 for Python is not available to {python}
  {error}
This Python needs the PyGObject package and the GTK 4 introspection data.
  System Python, openSUSE:  zypper install python313-gobject typelib-1_0-Gtk-4_0   (313 for Python 3.13)
  Project Python:           zypper install gobject-introspection-devel cairo-devel typelib-1_0-Gtk-4_0
                            python3 -m pip install PyGObject
"""

APPLICATION_ID = "com.ReasoningTechnology.Account-Tree"
PAD = 6
STATE_REFRESH__SECONDS = 5
FPA__ACCOUNT_TREE = os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"Account-Tree")

# run in the terminal that enter opens: $1 is Account-Tree, $2 the account
ENTER__SCRIPT = '"$1" enter "$2" || { echo; echo "Press Enter to close this terminal."; read line; }'

MARK__SYMBOL = {"blank": "not held" ,"gray": "held, and its row without the grant" ,"full": "held and in force"}
SWITCH__SYMBOL = {"blank": "off" ,"gray": "on, and the grant does not reach the row" ,"full": "on, and the row active"}

# the windows the initial window and those it opens open, by key, and the title of each
WINDOW__TITLE = {"account": "account" ,"make": "make resource" ,"share": "share" ,"sound": "sound" ,"files": "file"
                 ,"request": "request log" ,"patch": "patch panel" ,"weight": "input weights" ,"strength": "broadcast strength"
                 ,"aware": "awareness" ,"settings": "settings"}
# the windows the Sound window opens, each a part of the patch panel, in the
# order of its buttons
LIST__SOUND_WINDOW = ("patch" ,"weight" ,"strength" ,"aware")
SIZE__INITIAL = "initial"   # the initial window's size; main, kept before pass 74, was of a taller window
SIZE__TRANSCRIPT = "files·transcript"   # the files window's transcript, whose height its divider sets
SECOND__AWARE = 5     # how often the Awareness window reads the routers' reports while it is open
SECOND__AWARE_LINE = 30    # how often the Sound window reads them again for its awareness line while it is open
# the items named in the question a delete asks, before "and <n> more"
DELETE__SHOWN = 12
KEY__ESCAPE = 0xff1b  # GDK_KEY_Escape
# the requests of earlier openings shown in the log when the window opens
REQUEST__SHOWN = 200


# library order, as listings are in: see Collation
from Collation import library_order


def load_gtk():
  # Draw with cairo, on the processor, and do not open OpenGL at all. A
  # window of buttons gains nothing from the graphics chip, and a child account
  # is often not allowed to open it, which makes GTK print a warning for every
  # attempt. GDK_DISABLE=gl is read by GTK 4.16 and later. Values already in
  # the environment win.
  os.environ.setdefault("GSK_RENDERER" ,"cairo")
  os.environ.setdefault("GDK_DISABLE" ,"gl")
  import gi
  gi.require_version("Gtk" ,"4.0")
  from gi.repository import Gtk ,Gio ,GLib
  return Gtk ,Gio ,GLib


# Panel borders drawn in the theme's own text colour at partial strength, so
# they stand out on a dark theme and a light one alike. The theme's default
# frame border is faint on dark themes.
PANEL__CSS = """
frame.account-tree-panel > border {
  border: 1px solid alpha(currentColor ,0.45);
  border-radius: 6px;
}
frame.account-tree-panel > label {
  font-weight: bold;
}
textview.account-tree-text {
  font-family: monospace;
}
/* the grant column green, the permits blue, only while the row has the
   grant; a switch on or a permit held in a row without it is a dash in the
   theme's own colours */
checkbutton.account-tree-grant check:checked {
  background-image: none;
  background-color: #26a269;
  border-color: #26a269;
  color: white;
}
checkbutton.account-tree-permit check:checked {
  background-image: none;
  background-color: #1c71d8;
  border-color: #1c71d8;
  color: white;
}
checkbutton.account-tree-grant check:indeterminate ,checkbutton.account-tree-permit check:indeterminate {
  background-image: none;
  background-color: transparent;
  border-color: alpha(currentColor ,0.5);
  color: currentColor;
}
/* the heading before each matrix's title, the login account's switch over
   the system's grant: checked and green when on with the grant held, a dash
   when on without it */
checkbutton.account-tree-own check:checked ,checkbutton.account-tree-own check:indeterminate {
  background-image: none;
  background-color: #26a269;
  border-color: #26a269;
  color: white;
}
/* the grant cell of a device not on this system: hatched; its switch can be
   on, a dash, until the device is here */
checkbutton.account-tree-absent check ,checkbutton.account-tree-absent:disabled check {
  background-image: repeating-linear-gradient(45deg ,#9a9996 0px ,#9a9996 3px ,transparent 3px ,transparent 6px);
  border-color: #9a9996;
  opacity: 1;
}
/* a bus's volume slider: the part above 100 percent, over the gathered
   volume, red; 100 percent is the middle of the slider */
scale.account-tree-volume trough {
  background-image: linear-gradient(to right ,transparent 50% ,alpha(#c01c28 ,0.45) 50%);
}
checkbutton.account-tree-loop check:checked ,checkbutton.account-tree-loop check:indeterminate {
  background-image: none;
  background-color: #c01c28;
  border-color: #c01c28;
  color: white;
}
/* text that tells a state: ok green, a warning or a repair yellow, a
   failure red. Each colour is the one libadwaita gives that kind of text in
   its light or its dark style, chosen to be read on that background: a
   window whose own text is light, on a dark theme, is marked
   account-tree-dark, and takes the light colours (palette__mark) */
label.account-tree-aware-ok {
  color: #1b8553;
  font-weight: bold;
}
label.account-tree-aware-warning {
  color: #9c6e03;
  font-weight: bold;
}
label.account-tree-aware-failing {
  color: #c01c28;
  font-weight: bold;
}
label.account-tree-loop-label {
  color: #c01c28;
}
.account-tree-dark label.account-tree-aware-ok {
  color: #8ff0a4;
}
.account-tree-dark label.account-tree-aware-warning {
  color: #f8e45c;
}
.account-tree-dark label.account-tree-aware-failing ,.account-tree-dark label.account-tree-loop-label {
  color: #ff7b63;
}
/* the rows of the input weights and broadcast strength panels, packed: the
   buttons as small as their margin, the sliders and the meter no taller
   than they need */
button.account-tree-compact {
  padding: 0px 6px;
  min-height: 0px;
}
scale.account-tree-compact {
  padding-top: 0px;
  padding-bottom: 0px;
  min-height: 0px;
}
levelbar.account-tree-compact trough {
  min-height: 6px;
}
/* a mute button pushed in: filled red with white text, which reads on any
   theme, light or dark; the theme's own pushed state, a slightly darker
   button, was all but invisible on a dark one, and a muted microphone went
   unseen */
button.account-tree-muted ,button.account-tree-muted:hover ,button.account-tree-muted:checked {
  background: #c01c28;
  color: #ffffff;
  font-weight: bold;
}
/* a row's name in the patch panel, a button that opens what is known of
   the row, looking like the label it was */
button.account-tree-row-name {
  padding: 0px 2px;
  min-height: 0px;
  min-width: 0px;
}
textview.account-tree-row-info {
  font-family: monospace;
}
"""

def install_css(Gtk):
  from gi.repository import Gdk
  provider = Gtk.CssProvider()
  if hasattr(provider ,"load_from_string"):
    provider.load_from_string(PANEL__CSS)
  else:
    provider.load_from_data(PANEL__CSS ,-1)
  Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default() ,provider,
    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
  palette__follow(Gtk)

def palette__mark(window):
  """
  Mark window account-tree-dark while its own text is light, as on a dark
  theme, so text that tells a state takes the colours made to be read on a
  dark background, and unmark it on a light one. It goes by the window's
  text colour rather than a theme's name, so it holds for any theme. GTK
  before 4.10 cannot give the colour, and the light colours stay.
  """
  if not hasattr(window ,"get_color"): return
  c = window.get_color()
  if 0.2126 * c.red + 0.7152 * c.green + 0.0722 * c.blue > 0.5:
    window.add_css_class("account-tree-dark")
  else:
    window.remove_css_class("account-tree-dark")

def palette__follow(Gtk):
  """
  Mark each window as it is shown, and every window again when the theme
  changes, once GTK has restyled them.
  """
  from gi.repository import GLib
  def mark__all():
    for window in Gtk.Window.list_toplevels(): palette__mark(window)
    return False
  def on_items(model ,position ,removed ,added):
    for i in range(position ,position + added):
      model.get_item(i).connect("map" ,palette__mark)
  if hasattr(Gtk.Window ,"get_toplevels"):
    Gtk.Window.get_toplevels().connect("items-changed" ,on_items)
  settings = Gtk.Settings.get_default()
  for name in ("gtk-theme-name" ,"gtk-application-prefer-dark-theme" ,"gtk-interface-color-scheme"):
    try:
      settings.connect(f"notify::{name}" ,lambda *_: GLib.idle_add(mark__all))
    except TypeError:
      pass     # a setting this GTK does not have


def terminal__argv(argv):
  """
  The command that opens a terminal running argv: GNOME Console, kgx, which
  IdealX has, then gnome-terminal, then xterm. None when there is none.
  """
  if shutil.which("kgx"):
    return ["kgx" ,"--"] + argv
  if shutil.which("gnome-terminal"):
    return ["gnome-terminal" ,"--"] + argv
  if shutil.which("xterm"):
    return ["xterm" ,"-e"] + argv
  return None


UNIT__ROUTER = "Account-Tree_router.service"

TEXT__SOUND_HELP = """\
Account-Tree speaks of signals, not of sound. A signal producer makes a signal: a program that plays, a \
microphone, a bus's broadcast. A signal consumer takes one in: a speaker, headphones, a program that records, a \
bus's gather end. A speaker makes sound in the room, and so is often called a sound producer, but here it is a \
signal consumer.

A bus sums what is connected to its gather end and broadcasts the sum from its broadcast end. The first matrix \
connects each signal producer to the gather ends of buses; the second connects each signal consumer to their \
broadcast ends. A bus's own broadcast can be a producer for another bus, and a bus's gather end a consumer of \
another's broadcast: those are the bus rows at the bottom.

The login account owns the tree's sound, and this window is its alone. Rows: the login account first, then the \
devices, then every account of the tree, each followed by the accounts below it, then the buses. The grant \
column is each row's grant box, independent of every other row's; the box before each matrix's title is the \
heading, the login account's switch over the system's grant, and a box on is green only while the heading is. \
A green cell has the grant, a blue cell is a connection in force, a dash is set but without the grant. A device cell hatched grey is a device not on this system: its \
settings are kept for the systems that have it, and its switch, turned on, is a dash until the device is here. \
The right button on a grant cell gives a menu. The bus panel, right of the matrices, renumbers the buses, and enables, deletes or adds each.

An account is connected as a whole: every program of it plays and hears through the same row. To connect one \
program apart from the others, run it in a child account of its own.

Input weights sets how loud each signal consumer takes in what reaches it: the speaker's row is its volume, \
an account's row how loud its programs hear. Broadcast strength sets how loud each signal producer puts out its \
signal, before the buses sum it. The matrices are the connections; with the weights and the strengths, the panel \
is laid out as a neural network is."""

def router__ensure():
  """
  Make sure the sound router of the account the window runs under is
  running: its user manager starts it at a login or an enter when the unit
  is enabled, but not when it was enabled after the user manager started.
  None when it runs, or was started now; otherwise what is wrong, to show
  in the Sound panel.
  """
  if shutil.which("systemctl") is None:
    return "the sound router cannot be checked: there is no systemctl"
  def systemctl(*argument):
    try:
      done = subprocess.run(["systemctl" ,"--user" ,*argument] ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True
                            ,timeout=30)
    except (OSError ,subprocess.TimeoutExpired) as error:
      return 1 ,str(error)
    return done.returncode ," ".join((done.stderr or done.stdout).split())
  status ,_ = systemctl("is-active" ,"--quiet" ,UNIT__ROUTER)
  if status == 0:
    return None
  status ,text = systemctl("start" ,UNIT__ROUTER)
  if status == 0:
    return None
  return (f"the sound router of this account is not running, and starting it failed: {text or f'status {status}'};"
          f" nothing in these matrices reaches the sound until it runs: systemctl --user status {UNIT__ROUTER}")


def build_window_class(Gtk ,GLib):
  import Request·Composer as composer
  from gi.repository import Pango ,Gdk

  def box__clear(box):
    child = box.get_first_child()
    while child is not None:
      following = child.get_next_sibling()
      box.remove(child)
      child = following

  class PanelHelper:
    """
    The pieces both kinds of window are built from.
    """

    def panel(self ,title):
      """
      A framed panel and the box its contents go in.
      """
      frame = Gtk.Frame(label=title)
      frame.add_css_class("account-tree-panel")
      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD,
        margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      frame.set_child(box)
      return frame ,box

    def label(self ,text ,dim=False ,markup=False ,wrap=True):
      widget = Gtk.Label(xalign=0 ,wrap=wrap)
      if markup:
        widget.set_markup(text)
      else:
        widget.set_text(text)
      if dim:
        widget.add_css_class("dim-label")
      return widget

    def option(self ,text ,description ,action=None ,reason="not written yet"):
      """
      A clickable option. Without an action it is greyed out, and its
      tooltip says why: reason, by default that it is not written yet.
      """
      button = Gtk.Button(label=text)
      if action is None:
        button.set_sensitive(False)
        button.set_tooltip_text(f"{description}\n[{reason}]")
      else:
        button.set_tooltip_text(description)
        button.connect("clicked" ,lambda b: action())
      return button

    def row(self ,list__widget ,is__expand=True):
      box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      for widget in list__widget:
        if is__expand: widget.set_hexpand(True)
        box.append(widget)
      return box

    def entry(self ,placeholder ,tooltip):
      widget = Gtk.Entry(placeholder_text=placeholder)
      widget.set_tooltip_text(tooltip)
      widget.set_hexpand(True)
      return widget


  class MakeWindow(PanelHelper ,Gtk.Window):
    """
    The window for making resources of one group, such as Storage, for the
    window account. Each kind of resource in the group is a row: its
    button, which does that kind's making in the resource window, and what
    it is.
    """

    def __init__(self ,parent ,group ,resource):
      super().__init__(transient_for=parent)
      window_account = resource.window_account
      title = ResourceKind.GROUP_TITLE[group]
      self.set_title(f"Account-Tree: {window_account.name}: make {title}")

      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD,
        margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      box.append(self.label(f"<b>{escape(window_account.name)}</b>" ,markup=True))

      frame ,panel = self.panel(f"Make {title}")
      grid = Gtk.Grid(column_spacing=PAD*2 ,row_spacing=PAD)
      list__kind = dict(ResourceKind.list__kind__by_group())[group]
      for i ,kind in enumerate(list__kind):
        action = None
        if kind.implemented:
          def action(k=kind):
            self.close()
            getattr(resource ,k.action)()
        grid.attach(self.option(kind.name ,kind.description ,action) ,0 ,i ,1 ,1)
        text = kind.description if kind.implemented else f"{kind.description}  (not written yet)"
        description = self.label(text ,dim=not kind.implemented)
        description.set_hexpand(True)
        grid.attach(description ,1 ,i ,1 ,1)
      panel.append(grid)
      box.append(frame)

      close = Gtk.Button(label="close" ,halign=Gtk.Align.END)
      close.connect("clicked" ,lambda b: self.close())
      box.append(close)
      self.set_child(box)
      self.set_default_size(560 ,-1)


  class AskWindow(PanelHelper ,Gtk.Window):
    """
    A small window asking for one line of text: its question, an entry, and a
    button that acts on what was typed. With confirm, the button is offered
    only once the entry holds exactly that text, as for deallocation, where
    the account's full name is typed. text is what the entry holds at first.
    """

    def __init__(self ,parent ,title ,question ,verb ,action ,confirm=None ,placeholder="" ,text=""):
      super().__init__(transient_for=parent ,modal=True)
      self.set_title(f"Account-Tree: {title}")
      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD,
        margin_top=PAD*2 ,margin_bottom=PAD*2 ,margin_start=PAD*2 ,margin_end=PAD*2)
      box.append(self.label(question))
      self.text = Gtk.Entry(placeholder_text=placeholder ,text=text)
      box.append(self.text)
      cancel = Gtk.Button(label="cancel")
      cancel.connect("clicked" ,lambda b: self.close())
      self.do = Gtk.Button(label=verb)
      self.do.add_css_class("destructive-action" if confirm else "suggested-action")
      def act(*_):
        if not self.do.get_sensitive(): return
        value = self.text.get_text().strip()
        self.close()
        action(value)
      self.do.connect("clicked" ,act)
      self.text.connect("activate" ,act)
      if confirm is not None:
        self.do.set_sensitive(False)
        self.text.connect("changed" ,lambda e: self.do.set_sensitive(e.get_text().strip() == confirm))
      line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD ,halign=Gtk.Align.END)
      line.append(cancel); line.append(self.do)
      box.append(line)
      self.set_child(box)
      self.set_default_size(420 ,-1)


  class ConfirmWindow(PanelHelper ,Gtk.Window):
    """
    A small window asking whether to go on: what is to be done, the things
    it is to be done to, and two buttons, cancel, which has the focus, and
    one that acts. Escape cancels.
    """

    def __init__(self ,parent ,title ,question ,list__line ,verb ,action):
      super().__init__(transient_for=parent ,modal=True)
      self.set_title(f"Account-Tree: {title}")
      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD,
        margin_top=PAD*2 ,margin_bottom=PAD*2 ,margin_start=PAD*2 ,margin_end=PAD*2)
      box.append(self.label(question))
      for text in list__line:
        line = self.label("    " + text)
        line.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        box.append(line)
      cancel = Gtk.Button(label="cancel")
      cancel.connect("clicked" ,lambda b: self.close())
      do = Gtk.Button(label=verb)
      do.add_css_class("destructive-action")
      def act(_):
        self.close()
        action()
      do.connect("clicked" ,act)
      line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD ,halign=Gtk.Align.END)
      line.append(cancel); line.append(do)
      box.append(line)
      self.set_child(box)
      self.set_default_size(520 ,-1)
      self.set_focus(cancel)
      key = Gtk.EventControllerKey()
      key.connect("key-pressed" ,lambda c ,keyval ,code ,state: keyval == KEY__ESCAPE and (self.close() or True))
      self.add_controller(key)


  def list__account_below(name):
    "the account name and the names of every account below it, depth first, the children of each in library order"
    result = [name]
    for child in sorted(AccountTree.list__child_account(name) ,key=lambda c: library_order(c.name)):
      result += list__account_below(child.name)
    return result

  def size__text(size):
    for unit in ("B" ,"kB" ,"MB" ,"GB"):
      if size < 1000 or unit == "GB":
        return f"{size} {unit}" if unit == "B" else f"{size:.1f} {unit}"
      size /= 1000

  def name__relative(name ,name__window):
    "an account's name as the command takes it, from the window account: . for it, developer for its child"
    if name == name__window:
      return "."
    if name.startswith(name__window + "·"):
      return name[len(name__window) + 1:]
    return name

  def path__typed(text):
    "a path typed into a panel: . and ./ are the home, given as the empty path; a relative path is normalized"
    text = text.strip()
    if not text or text.startswith("/"):
      return text
    text = posixpath.normpath(text)
    return "" if text == "." else text

  def entry__detail(entry ,account_name ,directory):
    "(label ,value) lines of what a listing says of an entry, for its details"
    mode = entry["mode"]
    letter = "".join(c if mode & bit else "-" for c ,bit in zip("rwxrwxrwx" ,(0o400 ,0o200 ,0o100 ,0o040 ,0o020 ,0o010 ,0o004 ,0o002 ,0o001)))
    list__line = [("name" ,entry["name"]) ,("kind" ,entry["kind"]) ,("account" ,account_name)
                  ,("in" ,directory or ".")]
    if entry["kind"] == "file":
      list__line.append(("size" ,f"{entry['size']:,} bytes" + (f", {size__text(entry['size'])}" if entry["size"] >= 1000 else "")))
    if entry["link"]:
      list__line.append(("leads to" ,entry["link"]))
    if entry["kind"] != "link":
      list__line.append(("permission" ,f"{letter}  ({mode:04o})"))
      list__line.append(("shared" ,"open to the account's group" if mode & 0o040 else "no"))
    list__line.append(("modified" ,time.strftime("%Y-%m-%d %H:%M:%S UTC" ,time.gmtime(entry["mtime"]))))
    return list__line

  def count__text(count):
    return f"{count} item" + ("" if count == 1 else "s")

  class FilePane(PanelHelper):
    """
    One panel of the files window: an account, chosen among the window
    account and those below it, a directory of it, and its entries, read with
    file_list under that account. A directory is entered by activating it, a
    file opened; the right button on an entry offers open, rename, details
    and new folder, and on the list's empty part new folder. Each panel is in
    library order or newest first, its own choice. An entry out of the
    account's reach, which it neither owns nor can read, is gray and cannot
    be chosen. The path is shown from the account's home, which the empty path
    is. The window places the account's drop-down, account, above the panel's
    frame, frame, so swap sits between the two drop-downs.

    The files of an account are read under the account that owns them. So a
    directory in the home of another of the window's accounts, reached by
    its path or by way of /home, changes the panel's account to that one:
    under the account shown before, the kernel would refuse the listing, or,
    through a share, show it with that account's rights alone. account_name
    and current are what the entries listed are of; a listing refused leaves
    them, the entries and the drop-down as they were.
    """

    def __init__(self ,window ,list__name ,index ,kept=None):
      self.window = window
      self.list__name = list__name
      self.frame ,box = self.panel(None)
      self.account_name = list__name[min(index ,len(list__name) - 1)]
      # the account and directory this panel showed when the window last closed
      path__kept = ""
      if kept is not None and kept[0] in list__name:
        self.account_name ,path__kept = kept
      self.current = ""
      self.is__following = False
      # names from the window account, as the command takes them: . is the window account, developer its child
      self.account = Gtk.DropDown.new_from_strings([name__relative(name ,list__name[0]) for name in list__name])
      self.account.set_selected(list__name.index(self.account_name))
      self.account.set_tooltip_text("the account whose files are shown; opening a directory in another account's home"
                                    " changes it to that account")
      self.account.connect("notify::selected" ,self.on_account)
      self.account.set_hexpand(True)
      self.path = Gtk.Entry(placeholder_text=".")
      self.path.set_hexpand(True)
      self.path.set_tooltip_text("a directory, from the account's home, which is .; Enter reads it")
      self.path.connect("activate" ,lambda e: self.load(path__typed(e.get_text())))
      up = Gtk.Button(label="up")
      up.set_tooltip_text("the directory above, up to the account's home")
      up.connect("clicked" ,lambda b: self.up())
      home = Gtk.Button(label="home")
      home.set_tooltip_text("the account's home")
      home.connect("clicked" ,lambda b: self.load(""))
      box.append(self.row([self.path ,up ,home] ,is__expand=False))
      # the order of the entries, and new folder
      self.order = "name"
      self.order__button = {}
      list__widget = [self.label("order" ,dim=True ,wrap=False)]
      for order ,tooltip in (("name" ,"library order: punctuation, then digits, then letters, a capital before its small"
                                       " letter")
                             ,("time" ,"newest first")):
        button = Gtk.ToggleButton(label=order)
        button.set_tooltip_text(tooltip)
        if self.order__button:
          button.set_group(next(iter(self.order__button.values())))
        button.set_active(order == self.order)
        button.connect("toggled" ,lambda b ,o=order: b.get_active() and self.order__set(o))
        self.order__button[order] = button
        list__widget.append(button)
      spacer = Gtk.Box(hexpand=True)
      folder = Gtk.Button(label="new folder")
      folder.set_tooltip_text("make a folder in this directory, under this panel's account, and go into it")
      folder.connect("clicked" ,lambda b: self.folder__ask())
      browse = Gtk.Button(label="browse")
      browse.set_tooltip_text("open this directory, under this panel's account, with the program Settings gives:"
                              " xdg-open, the desktop's file manager, unless another is set")
      browse.connect("clicked" ,lambda b: self.window.browse(self ,self.current))
      box.append(self.row(list__widget + [spacer ,folder ,browse] ,is__expand=False))
      self.list__entry = []
      self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.MULTIPLE ,activate_on_single_click=False)
      self.list.connect("row-activated" ,self.on_activate)
      click = Gtk.GestureClick(button=3)
      click.connect("pressed" ,self.on_right_press)
      self.list.add_controller(click)
      scroller = Gtk.ScrolledWindow(min_content_height=320 ,min_content_width=380 ,vexpand=True ,hexpand=True)
      scroller.set_child(self.list)
      box.append(scroller)
      if not (path__kept and self.load(path__kept ,is__quiet=True)):
        self.load("")

    def list__name__set(self ,list__name):
      """
      The accounts to choose among, when one was made, renamed or
      deallocated. The panel keeps its account and directory while the
      account is among them, and otherwise goes to the window account's home.
      """
      if list__name == self.list__name: return
      is__gone = self.account_name not in list__name
      self.list__name = list__name
      if is__gone: self.account_name = list__name[0]
      self.is__following = True        # the drop-down is brought to the account, and does not choose it
      self.account.set_model(Gtk.StringList.new([name__relative(name ,list__name[0]) for name in list__name]))
      self.account.set_selected(list__name.index(self.account_name))
      self.is__following = False
      if is__gone: self.load("")

    def home(self):
      "the home of the account shown, where Eanpi serves it"
      return posixpath.join("/home" ,self.account_name)

    def path__shown(self):
      "the directory listed, from the account's home: empty for the home itself"
      home = self.home()
      if not self.current or self.current == home:
        return ""
      if self.current.startswith(home + "/"):
        return self.current[len(home) + 1:]
      return self.current

    def up(self):
      "the directory above, unless this is the home, which a panel does not go above"
      if not self.current or self.current == self.home():
        self.load(""); return
      self.load(posixpath.dirname(self.current))

    def on_account(self ,*_):
      "an account chosen in the drop-down: its home"
      if self.is__following: return
      self.load("" ,self.list__name[self.account.get_selected()])

    def account__show(self):
      "the drop-down shows account_name, as after a listing refused, or one that changed the account"
      self.is__following = True
      self.account.set_selected(self.list__name.index(self.account_name))
      self.is__following = False

    def load(self ,path ,name=None ,is__quiet=False):
      """
      List path, from the home of the account name when not absolute, by
      default the account shown. Returns whether it was listed; a refusal is
      reported, with its reason, unless is__quiet.
      """
      name = name or self.account_name
      if path:
        holder = AccountTree.account__holding(path ,name ,self.list__name)
        if holder != name:
          name ,path = holder ,AccountTree.path__absolute(path ,name)
      try:
        listing = composer.file_list(name ,path)
      except composer.RequestError as error:
        if not is__quiet:
          self.window.report(f"list {path or 'the home'} of {name}" ,refusal__lines(error))
        self.account__show()
        self.path.set_text(self.path__shown() or ".")
        return False
      self.account_name ,self.current = name ,listing["path"]
      self.account__show()
      self.path.set_text(self.path__shown() or ".")
      self.list__entry = listing["list__entry"]
      self.fill()
      return True

    def order__set(self ,order):
      "list the entries again in order, name or time; what is selected stays selected"
      if order == self.order: return
      self.order = order
      list__name = {entry["name"] for entry in self.list__entry__selected()}
      self.fill()
      for row in self.rows():
        if row.entry["name"] in list__name:
          self.list.select_row(row)

    def rows(self):
      "the list's rows, in order; a menu shown over the list is its child too, and is not one"
      index = 0
      row = self.list.get_row_at_index(0)
      while row is not None:
        yield row
        index += 1
        row = self.list.get_row_at_index(index)

    def fill(self):
      """
      The entries, in the panel's order: library order, or newest first with
      library order among those of one time. An entry out of the account's
      reach is gray, and is neither chosen nor activated.
      """
      # the rows alone: a menu shown over the list is its child too
      for row in list(self.rows()):
        self.list.remove(row)
      list__entry = sorted(self.list__entry ,key=lambda e: library_order(e["name"]))
      if self.order == "time":
        list__entry.sort(key=lambda e: -e["mtime"])
      for entry in list__entry:
        text = entry["name"] + ("/" if entry["kind"] == "directory" else "")
        if entry["link"]: text += f"  -> {entry['link']}"
        detail = size__text(entry["size"]) if entry["kind"] == "file" else entry["kind"]
        # open to the group: readable by the accounts this one shares with
        if entry["kind"] != "link" and entry["mode"] & 0o040:
          detail = "shared   " + detail
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD*2)
        name__label = Gtk.Label(label=text ,xalign=0 ,hexpand=True)
        line.append(name__label)
        line.append(Gtk.Label(label=f"{detail}   {time.strftime('%Y-%m-%d %H:%M' ,time.localtime(entry['mtime']))}" ,xalign=1))
        row = Gtk.ListBoxRow()
        row.set_child(line)
        row.entry = entry
        if not entry.get("is__reach" ,True):
          row.set_sensitive(False); row.set_selectable(False); row.set_activatable(False)
          row.set_tooltip_text("out of this account's reach: it neither owns this nor can read it")
        self.list.append(row)

    def reload(self):
      """
      List the directory again, after a request or when the window comes
      forward; when it is gone, as one deleted or moved is, the nearest
      directory above it that can be listed. What was selected stays selected
      where it is still listed.
      """
      path = self.current
      list__name = {entry["name"] for entry in self.list__entry__selected()}
      is__listed = False
      while path:
        if self.load(path ,is__quiet=True):
          is__listed = True; break
        if path == "/": break
        path = posixpath.dirname(path)
      if not is__listed:
        self.load("")
      # what was selected, where it is still listed and selectable
      if path == self.current and list__name:
        for row in self.rows():
          if row.entry["name"] in list__name and row.get_selectable():
            self.list.select_row(row)

    def on_activate(self ,listbox ,row):
      "a directory is entered; anything else is opened, as open does"
      if row.entry["kind"] == "directory":
        self.load(posixpath.join(self.current ,row.entry["name"]))
      else:
        self.window.open__entry(self ,row.entry)

    def on_right_press(self ,gesture ,count ,x ,y):
      """
      The right button on an entry: the entry is selected, alone unless it
      was already among those selected, and its menu shown where pressed.
      """
      row = self.list.get_row_at_y(int(y))
      folder = ("new folder ..." ,True ,lambda: self.folder__ask())
      if row is None or not row.get_selectable():
        list__item = [folder]
        if row is not None:
          list__item.insert(0 ,("details" ,True ,lambda: self.details__show(row.entry ,x ,y)))
        self.popover__at(self.window.resource.menu__popover(list__item) ,x ,y)
        return
      if not row.is_selected():
        self.list.unselect_all()
        self.list.select_row(row)
      entry = row.entry
      if entry["kind"] == "directory":
        opening = ("browse" ,True ,lambda: self.window.browse(self ,posixpath.join(self.current ,entry["name"])))
      else:
        opening = ("open" ,True ,lambda: self.window.open__entry(self ,entry))
      list__item = [
        opening
        ,("rename ..." ,True ,lambda: self.rename__ask(entry))
        ,("details" ,True ,lambda: self.details__show(entry ,x ,y))
        ,folder
      ]
      self.popover__at(self.window.resource.menu__popover(list__item) ,x ,y)

    def popover__at(self ,popover ,x ,y):
      "show popover pointing at x ,y of the list; it is let go when it closes"
      popover.set_parent(self.list)
      rectangle = Gdk.Rectangle()
      rectangle.x ,rectangle.y ,rectangle.width ,rectangle.height = int(x) ,int(y) ,1 ,1
      popover.set_pointing_to(rectangle)
      popover.set_position(Gtk.PositionType.BOTTOM)
      popover.connect("closed" ,lambda p: GLib.idle_add(lambda: p.unparent() and False))
      popover.popup()

    def folder__ask(self):
      "ask for the new folder's name"
      where = self.path__shown() or "the home"
      ask = AskWindow(self.window ,"new folder" ,f"A name for the new folder, in {where} of {self.account_name}:"
                      ,"Make" ,lambda name: self.window.folder__make(self ,name) ,placeholder="folder name")
      ask.present()

    def rename__ask(self ,entry):
      "ask for the entry's new name, offering the old one with the part before its extension chosen"
      name = entry["name"]
      where = self.path__shown() or "the home"
      ask = AskWindow(self.window ,f"rename {name}" ,f"A new name for {name}, in {where} of {self.account_name}:"
                      ,"Rename" ,lambda new: self.window.rename(self ,entry ,new))
      ask.text.set_text(name)
      dot = name.rfind(".")
      ask.present()
      # once shown: the entry's focus has chosen all of it by then
      GLib.idle_add(lambda: ask.text.select_region(0 ,dot if dot > 0 else len(name)) and False)

    def details__show(self ,entry ,x ,y):
      "the entry's details, as the listing read them, in a popover where the menu was"
      popover = Gtk.Popover()
      grid = Gtk.Grid(column_spacing=PAD*2 ,row_spacing=2 ,margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      for index ,(key ,value) in enumerate(entry__detail(entry ,self.account_name ,self.path__shown())):
        grid.attach(Gtk.Label(label=key ,xalign=1 ,css_classes=["dim-label"]) ,0 ,index ,1 ,1)
        value__label = Gtk.Label(label=value ,xalign=0 ,selectable=True)
        grid.attach(value__label ,1 ,index ,1 ,1)
      popover.set_child(grid)
      self.popover__at(popover ,x ,y)
      # the first label takes the focus, and with it all its text chosen; none is chosen until the person does
      first = grid.get_child_at(1 ,0)
      GLib.idle_add(lambda: first.select_region(0 ,0) and False)

    def list__entry__selected(self):
      return [row.entry for row in self.list.get_selected_rows()]

    def list__selected(self):
      return [posixpath.join(self.current ,entry["name"]) for entry in self.list__entry__selected()]

  def is__refusal(list__line):
    "whether a report says something was not done"
    return any(line.startswith(("not done" ,"placed nothing" ,"deleted nothing")) for line in list__line)

  # a warning's colour in a transcript: an amber that reads on a light and on a
  # dark background alike, as the red of a refusal does
  COLOR__WARNING = "#c88800"

  def is__warning(line):
    "whether a line of a report is a warning, such as a transfer's sanity check gives"
    return line.startswith("warning")

  def tag__make(buffer):
    "the tags a report is shown with: refused, red, and warning, amber"
    buffer.create_tag("refused" ,foreground="#e05252")
    buffer.create_tag("warning" ,foreground=COLOR__WARNING)

  def report__insert(buffer ,head ,list__line):
    """
    Add a report at the end of buffer: head, then each line, indented. A
    report of something not done is red, head and every line; a warning is
    amber, in a report done or not.
    """
    tag__report = "refused" if is__refusal(list__line) else None
    def insert(text ,tag):
      if tag is None: buffer.insert(buffer.get_end_iter() ,text)
      else: buffer.insert_with_tags_by_name(buffer.get_end_iter() ,text ,tag)
    insert(head + "\n" ,tag__report)
    for line in list__line:
      insert(f"  {line}\n" ,"warning" if is__warning(line) else tag__report)

  def refusal__lines(error):
    "a refused request's report: that it was not done, then why"
    return [f"not done: {error}"] + composer.list__reason(error.output)

  class FilesWindow(PanelHelper ,Gtk.Window):
    """
    Copy, move, share, open and delete files of the window account and the
    accounts below it. The panel on the left is the source, the one on the
    right the destination: every button acts on what is selected in the
    source, and copy, move and share go to the destination's directory or
    account. swap, between the two panels' account drop-downs, exchanges the
    panels, each with its account, its directory and what is selected in it,
    so what was found on the right can be acted on. An entry is opened by
    activating it, and renamed from its right button menu.

    Each copy or move is a file_copy request, made by Eanpi's server as at
    one instant: what programs do to the items or the destination directory
    meanwhile waits for it, and a file held open refuses it, naming the file.
    The options say what happens to an item that exists at the destination.
    A request runs in a thread of its own, so the window stays responsive;
    its report is added at the foot of the transcript below, red when it was
    not done, and the transcript kept scrolled to its end. The divider above
    the transcript is dragged to give it more room, and kept for the next
    opening.

    The panels show the homes of the window account and the accounts below
    it, the accounts whose files a transfer from this window can move: a
    panel does not go above an account's home.
    """

    def __init__(self ,resource ,window_account):
      super().__init__()
      self.resource = resource
      self.window_account = window_account
      self.set_title(f"Account-Tree: {window_account.name}: {WINDOW__TITLE['files']}")
      list__name = list__account_below(window_account.name)
      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD,
        margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      self.text = Gtk.TextView(editable=False ,cursor_visible=False ,wrap_mode=Gtk.WrapMode.WORD_CHAR)
      buffer = self.text.get_buffer()
      tag__make(buffer)
      # stays at the end as text is added there: the transcript scrolls to it
      self.mark__end = buffer.create_mark("end" ,buffer.get_end_iter() ,False)
      # the source, then the destination; swap reverses the list
      self.pane = [FilePane(self ,list__name ,0 ,resource.state.pane__of(0))
                   ,FilePane(self ,list__name ,1 ,resource.state.pane__of(1))]
      self.middle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD ,valign=Gtk.Align.CENTER)
      self.list__button = []
      def button__make(text ,action ,tooltip):
        button = Gtk.Button(label=text)
        button.set_tooltip_text(tooltip)
        button.connect("clicked" ,lambda b ,a=action: a())
        self.list__button.append(button)
        return button
      self.swap__button = button__make("⇄ swap" ,self.swap ,"exchange the two panels, with what is selected in each:"
                                       " the destination becomes the source")
      for group in ((("copy →" ,self.copy ,"copy what is selected in the source into the destination's directory")
                     ,("move →" ,self.move ,"move what is selected in the source into the destination's directory")
                     ,("share →" ,self.share ,"share the source account with the destination account, and open what is"
                       " selected to the source account's group, so the destination account, and every other account the"
                       " source account shares with, can read it"))
                    ,(("open" ,self.open ,"open the file selected in the source with the program the desktop gives its kind,"
                       " under the file's account")
                      ,("unshare" ,self.unshare ,"take every group permission from what is selected in the source, and all"
                        " below it; the shares stay")
                      ,("delete" ,self.delete ,"delete what is selected in the source, and all below it, for good; asks first"))):
        if self.middle.get_first_child() is not None:
          self.middle.append(Gtk.Separator(margin_top=PAD ,margin_bottom=PAD))
        for text ,action ,tooltip in group:
          self.middle.append(button__make(text ,action ,tooltip))
      # the panels: each one's role, then its account and swap between them, then its directory
      self.grid = Gtk.Grid(column_spacing=PAD ,row_spacing=PAD)
      for column ,role in ((0 ,"Source") ,(2 ,"Destination")):
        self.grid.attach(self.label(f"<b>{role}</b>" ,markup=True) ,column ,0 ,1 ,1)
      self.grid.attach(self.swap__button ,1 ,1 ,1 ,1)
      self.grid.attach(self.middle ,1 ,2 ,1 ,1)
      self.pane__place()
      top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD)
      top.append(self.grid)
      top.append(self.panel__option())
      self.text.add_css_class("account-tree-text")
      self.scroller = Gtk.ScrolledWindow(min_content_height=80)
      self.scroller.set_child(self.text)
      self.paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL ,wide_handle=True ,vexpand=True)
      self.paned.set_start_child(top)
      self.paned.set_end_child(self.scroller)
      self.paned.set_resize_start_child(True)
      self.paned.set_resize_end_child(False)
      self.paned.set_shrink_start_child(False)
      self.paned.set_shrink_end_child(False)
      box.append(self.paned)
      self.transcript__height__restore(resource.state.size__of(SIZE__TRANSCRIPT))
      # the window has been behind another since its panels were last listed
      self.is__away = False
      self.connect("notify::is-active" ,self.on_active)
      self.set_child(box)
      self.set_default_size(*(resource.state.size__of("files") or (1100 ,-1)))
      self.connect("close-request" ,self.on_close)

    def on_close(self ,*_):
      "keep the panels, the choices and the size for the next opening"
      state = self.resource.state
      for index ,pane in enumerate(self.pane):
        state.pane__set(index ,pane.account_name ,pane.current)
      state.option__set({"exist": self.exist() ,"merge": self.merge()})
      state.size__set("files" ,self.get_width() ,self.get_height())
      state.size__set(SIZE__TRANSCRIPT ,self.scroller.get_width() ,self.scroller.get_height())
      self.resource.files__closed(self)
      return False

    def on_active(self ,*_):
      """
      The window coming forward lists its panels again, keeping what is
      selected that is still there, so what was deleted, moved or made in
      another window or program in the meantime is shown as it is now, and a
      vanished entry is not left to be chosen. Not while a request is running.
      """
      if not self.is_active():
        self.is__away = True; return
      if not self.is__away or not self.swap__button.get_sensitive(): return
      self.is__away = False
      for pane in self.pane:
        pane.reload()

    def list__name__refresh(self):
      "read the accounts again, after a change in the tree"
      list__name = list__account_below(self.window_account.name)
      for pane in self.pane:
        pane.list__name__set(list__name)

    def pane__place(self):
      "the source's drop-down and frame in the left column, the destination's in the right"
      for column ,pane in ((0 ,self.pane[0]) ,(2 ,self.pane[1])):
        for widget in (pane.account ,pane.frame):
          if widget.get_parent() is not None:
            self.grid.remove(widget)
        self.grid.attach(pane.account ,column ,1 ,1 ,1)
        self.grid.attach(pane.frame ,column ,2 ,1 ,1)

    def swap(self):
      "exchange the panels; each keeps its account, its directory, what is selected in it and where it is scrolled to"
      self.pane.reverse()
      self.pane__place()

    def transcript__height__restore(self ,kept):
      """
      Once the divider's range is known, place it so the transcript has the
      height it had when the window last closed.
      """
      if kept is None: return
      height = kept[1]
      handler = []
      def place(paned ,_):
        maximum = paned.get_property("max-position")
        if maximum <= 0: return
        paned.set_position(max(paned.get_property("min-position") ,maximum - height))
        paned.disconnect(handler[0])
      handler.append(self.paned.connect("notify::max-position" ,place))

    def radio(self ,box ,list__value ,default ,tooltip):
      """
      A group of radio buttons; returns a function giving the value chosen,
      and the buttons. The value is kept as each button becomes active, not
      read from the buttons when asked: choosing another button first turns
      the old one off, and its toggled signal comes while none is on.
      """
      group = None
      list__button = []
      chosen = [default if default in list__value else list__value[0]]
      def on_toggled(button ,value):
        if button.get_active():
          chosen[0] = value
      for value in list__value:
        button = Gtk.CheckButton(label=value)
        button.set_tooltip_text(tooltip[value])
        if group is not None:
          button.set_group(group)
        group = group or button
        button.set_active(value == chosen[0])
        button.connect("toggled" ,on_toggled ,value)
        box.append(button)
        list__button.append((value ,button))
      return lambda: chosen[0] ,[b for _ ,b in list__button]

    def panel__option(self):
      kept = self.resource.state.option__of() or {"exist": "refuse" ,"merge": "skip"}
      frame ,box = self.panel("When an item exists at the destination")
      line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD*2)
      self.exist ,list__exist = self.radio(line ,("refuse" ,"replace" ,"rename" ,"merge") ,kept["exist"]
        ,{"refuse": "copy nothing; the destination stays as it is"
          ,"replace": "the new item takes the old one's place"
          ,"rename": "the new item is placed as name (1)"
          ,"merge": "overlay directories; an entry in both is decided by the choice after the colon"})
      line.append(self.label(":"))
      self.merge ,list__merge = self.radio(line ,("update" ,"clobber" ,"skip" ,"rename") ,kept["merge"]
        ,{"update": "replace an entry when the new one is newer" ,"clobber": "replace the entry"
          ,"skip": "leave the entry as it is" ,"rename": "place the new entry as name (1)"})
      def on_exist(*_):
        for b in list__merge: b.set_sensitive(self.exist() == "merge")
      for b in list__exist: b.connect("toggled" ,on_exist)
      on_exist()
      box.append(line)
      return frame

    def note(self ,what ,list__line):
      """
      Add a report at the foot of the transcript, and scroll to it; a report
      of something not done is red, what and every line of it, and a warning
      amber.
      """
      report__insert(self.text.get_buffer() ,what ,list__line)
      GLib.idle_add(lambda: self.text.scroll_to_mark(self.mark__end ,0.0 ,True ,0.0 ,1.0) and False)

    def report(self ,what ,list__line):
      "a request's report: shown here, and kept in the initial window's request log"
      self.note(what ,list__line)
      if list__line != ["working ..."]:
        self.resource.report(what ,list__line)

    def in_thread(self ,what ,work ,after=None):
      """
      Run work(), which makes a request and returns its output, in a thread of
      its own, so the window stays responsive; what was done, or why it was
      not, is reported in the main loop when it ends, and after(), given, is
      called there once the panels are listed again, when it was done. An
      error other than a refusal is reported too, with its traceback, so the
      window never waits on a thread that has ended.
      """
      self.report(what ,["working ..."])
      for button in self.list__button: button.set_sensitive(False)
      def run():
        try:
          list__line = composer.list__done(work()) or ["done"]
        except composer.RequestError as error:
          # what a delete did before it was stopped, and a transfer's warnings, are reported beside why
          list__line = refusal__lines(error) + [line for line in composer.list__done(error.output or "")
                                                if line.startswith("deleted") or is__warning(line)]
        except Exception as error:
          list__line = ([f"not done: the window failed: {type(error).__name__}: {error}"]
                        + traceback.format_exc().rstrip().splitlines())
        GLib.idle_add(lambda: self.done(what ,list__line ,after))
      threading.Thread(target=run ,daemon=True).start()

    def list__source(self ,verb):
      "the paths selected in the source, to verb; when there are none, says so, and returns an empty list"
      list__path = self.pane[0].list__selected()
      if not list__path:
        line = f"select what to {verb} in the source first"
        if self.pane[1].list__selected():
          line += "; what is selected is in the destination, and swap makes it the source"
        self.note(verb ,[line])
      return list__path

    def copy(self):
      self.transfer(False)

    def move(self):
      self.transfer(True)

    def transfer(self ,is__move):
      source ,destination = self.pane
      verb = "move" if is__move else "copy"
      list__path = self.list__source(verb)
      if not list__path: return
      option = {"exist": self.exist() ,"merge": self.merge() ,"is__move": is__move}
      argument = (source.account_name ,list__path ,destination.account_name ,destination.current ,option)
      self.in_thread(f"{verb} {count__text(len(list__path))} from {source.account_name} to {destination.account_name}"
                     ,lambda: composer.file_copy(*argument))

    def share(self):
      owner ,member = self.pane[0].account_name ,self.pane[1].account_name
      list__path = self.list__source("share")
      if not list__path: return
      if owner == member:
        self.note("share" ,["both panels show the same account; choose the account to share with as the destination"]); return
      self.in_thread(f"share {count__text(len(list__path))} of {owner} with {member}"
                     ,lambda: composer.file_share(owner ,list__path ,[member]))

    def unshare(self):
      name ,list__path = self.pane[0].account_name ,self.list__source("unshare")
      if not list__path: return
      self.in_thread(f"unshare {count__text(len(list__path))} of {name}" ,lambda: composer.file_unshare(name ,list__path))

    def delete(self):
      pane = self.pane[0]
      name ,list__path ,list__entry = pane.account_name ,self.list__source("delete") ,pane.list__entry__selected()
      if not list__path: return
      has__directory = any(entry["kind"] == "directory" for entry in list__entry)
      list__line = [entry["name"] + ("/" if entry["kind"] == "directory" else "") for entry in list__entry[:DELETE__SHOWN]]
      if len(list__entry) > DELETE__SHOWN:
        list__line.append(f"and {len(list__entry) - DELETE__SHOWN} more")
      ConfirmWindow(self ,f"delete from {name}"
        ,f"Delete {count__text(len(list__path))} of {name}, in {pane.current}"
         + (", with everything in each directory" if has__directory else "") + "? What is deleted cannot be brought back."
        ,list__line ,"delete"
        ,lambda: self.in_thread(f"delete {count__text(len(list__path))} of {name}"
                                ,lambda: composer.file_delete(name ,list__path))).present()

    def done(self ,what ,list__line ,after=None):
      self.report(what ,list__line)
      for button in self.list__button: button.set_sensitive(True)
      for pane in self.pane: pane.reload()
      if after is not None and not is__refusal(list__line):
        after()
      return False

    def open(self):
      list__entry = self.pane[0].list__entry__selected()
      if not self.list__source("open"): return
      if len(list__entry) != 1:
        self.note("open" ,["select one file to open"]); return
      self.open__entry(self.pane[0] ,list__entry[0])

    def open__entry(self ,pane ,entry):
      "open an entry of a panel, either one, under its account, with the program Settings gives for a file"
      self.open__with(pane ,posixpath.join(pane.current ,entry["name"]) ,"open")

    def browse(self ,pane ,path):
      "open a directory of a panel under its account, with the program Settings gives for a directory"
      self.open__with(pane ,path or pane.home() ,"browse")

    def open__with(self ,pane ,path ,name):
      """
      Open path, of the panel's account, with the command Settings keeps
      under name, open or browse, the path added after it, under the panel's
      account. xdg-open, kept or by default, is the open request, as before;
      any other command is run by command_run, in a session of the account.
      The window's own account is not below itself, so the gate takes neither
      request for it; its files are opened here, by this program, which runs
      under it already.
      """
      command = self.resource.state.command__of(name)
      what = f"{name} {path} of {pane.account_name}" + ("" if command == WindowState.COMMAND__DEFAULT else f" with {command}")
      if pane.account_name == self.window_account.name:
        try:
          subprocess.Popen(["/bin/bash" ,"-lc" ,f"{command} {shlex.quote(path)}"] ,start_new_session=True
                           ,stdin=subprocess.DEVNULL ,stdout=subprocess.DEVNULL ,stderr=subprocess.DEVNULL)
          self.report(what ,["started here, under this window's account"])
        except OSError as error:
          self.report(what ,[f"not done: {error}"])
        return
      try:
        if command == WindowState.COMMAND__DEFAULT:
          output = composer.file_open(pane.account_name ,path)
        else:
          output = composer.command_run(pane.account_name ,f"{command} {shlex.quote(path)}")
        self.report(what ,composer.list__done(output) or ["done"])
      except composer.RequestError as error:
        self.report(what ,refusal__lines(error))

    def folder__make(self ,pane ,name):
      "make a folder in a panel's directory, under its account, and go into it"
      if not name: return
      path = posixpath.join(pane.current ,name)
      self.in_thread(f"make the folder {name} in {pane.path__shown() or 'the home'} of {pane.account_name}"
                     ,lambda: composer.file_directory_make(pane.account_name ,path)
                     ,after=lambda: pane.load(path ,is__quiet=True))

    def rename(self ,pane ,entry ,name):
      "rename an entry of a panel, either one, under its account"
      if not name or name == entry["name"]: return
      path = posixpath.join(pane.current ,entry["name"])
      self.in_thread(f"rename {entry['name']} of {pane.account_name} to {name}"
                     ,lambda: composer.file_rename(pane.account_name ,path ,name))


  class PanelWindow(Gtk.Window):
    """
    A window of its own for one panel of a resource window, opened from the
    initial window or from another panel. Its size is kept in the window's database when it
    closes, and closing it tells the resource window, which stops filling
    the panel.
    """

    def __init__(self ,resource ,key ,widget):
      super().__init__()
      self.resource = resource
      self.key = key
      self.set_title(f"Account-Tree: {resource.window_account.name}: {WINDOW__TITLE[key]}")
      size = resource.state.size__of(key)
      if size:
        self.set_default_size(*size)
      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
        margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      box.append(widget)
      scroller = Gtk.ScrolledWindow(propagate_natural_height=True ,propagate_natural_width=True)
      scroller.set_child(box)
      self.set_child(scroller)
      self.connect("close-request" ,self.on_close)

    def on_close(self ,*_):
      self.resource.state.size__set(self.key ,self.get_width() ,self.get_height())
      self.resource.window__closed(self.key)
      return False


  class ResourceWindow(PanelHelper ,Gtk.ApplicationWindow):
    """
    The initial window of an account: one line naming it, the buttons
    account, file and sound, each opening a window of its own, and the result
    of the last request. It holds what those windows share, and makes every
    request they ask for.
    """

    def __init__(self ,application ,window_account):
      super().__init__(application=application)
      self.window_account = window_account
      self.set_title(f"Account-Tree: {window_account.name}")
      self.state = WindowState.WindowState(window_account.home)
      self.map__window = {}             # key -> the window open for it
      self.list__files_window = []      # the files windows open; there can be several
      self.account__box = None          # the panels' boxes, while their windows are open
      self.account_state__label = []
      self.share__box = None
      self.share__account = window_account    # the account the share window is of
      self.sound__box = None
      self.sound__sub = {}              # the Sound window's own windows open: key -> the box they are filled in
      self.aware__timer = None
      self.aware__line_box = None       # the Sound window's awareness line, in a box of its own, while it is open
      self.aware__line_timer = None
      self.request__text = None
      self.request__buffer = Gtk.TextBuffer()
      tag__make(self.request__buffer)
      self.request__end = self.request__buffer.create_mark("end" ,self.request__buffer.get_end_iter() ,False)
      self.list__below__name = list__account_below(window_account.name)    # with the window account, as last listed

      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD,
        margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      box.append(self.line__account())
      box.append(self.row__open())
      box.append(self.line__status())
      self.set_child(box)
      self.set_default_size(*(self.state.size__of(SIZE__INITIAL) or (480 ,-1)))
      self.request__load()
      self.connect("close-request" ,self.on_close)

      GLib.timeout_add_seconds(STATE_REFRESH__SECONDS ,self.refresh_account_state)
      # the tree's notice: a change made anywhere in the tree, from another
      # window, a command, or the administrator, reaches this window
      self.notice = Notice.Watch(Notice.login__of_name(window_account.name))
      self.notice__source = None
      self.is__refresh_due = False
      self.notice__attach()
      # the windows open when this one last closed open again
      GLib.idle_add(self.window__restore)

    # ----------------------------------------------------------------------------
    # the windows of the panels

    def is__login_window(self):
      "whether the window account is a login account, the owner of its tree's sound"
      return AccountTree.parent_of(self.window_account.name) == "root"

    def window__open(self ,key):
      """
      Open the window for key, or bring it forward when it is open. Files is
      the exception: each time it is asked for, another files window opens,
      so one can be used while another waits on a long transfer, or stays
      as it is while something it needs is done in another. Sound opens in
      the login account's window alone, as a window remembered open from
      before this rule is not opened again elsewhere.
      """
      if (key == "sound" or key in LIST__SOUND_WINDOW) and not self.is__login_window():
        label = getattr(self ,"status__label" ,None)
        if label is not None:
          label.set_text("the sound of the tree is set in its login account's window alone")
        return None
      if key == "files":
        window = FilesWindow(self ,self.window_account)
        self.list__files_window.append(window)
        window.present()
        return window
      window = self.map__window.get(key)
      if window is not None:
        window.present()
        return window
      builder = {"account": self.panel__account ,"make": self.panel__make ,"share": self.panel__share
                 ,"sound": self.panel__sound ,"request": self.panel__request ,"settings": self.panel__settings
                 ,**{k: (lambda k=k: self.panel__sound_part(k)) for k in LIST__SOUND_WINDOW}}.get(key)
      if builder is None: return None
      window = PanelWindow(self ,key ,builder())
      self.map__window[key] = window
      window.present()
      # a window opens with its focus on its first control, an entry with its
      # text selected, as a bus name in the Sound window; nothing is focused,
      # once the window has been mapped and given its first focus
      GLib.timeout_add(150 ,lambda: window.set_focus(None) and False)
      return window

    def files__closed(self ,window):
      "a files window closed"
      if window in self.list__files_window:
        self.list__files_window.remove(window)

    def window__closed(self ,key):
      "a panel's window closed: its panel is no longer filled"
      self.map__window.pop(key ,None)
      if key == "account":
        self.account__box = None
        self.account_state__label = []
      elif key == "share":
        self.share__box = None
      elif key == "sound":
        self.sound__box = None
        self.aware__line_box = None
        if self.aware__line_timer is not None:
          GLib.source_remove(self.aware__line_timer)
          self.aware__line_timer = None
      elif key in LIST__SOUND_WINDOW:
        self.sound__sub.pop(key ,None)
        if key == "aware" and self.aware__timer is not None:
          GLib.source_remove(self.aware__timer)
          self.aware__timer = None
      elif key == "request":
        self.request__text = None

    def window__restore(self):
      for key in self.state.list__open():
        if key in WINDOW__TITLE:
          self.window__open(key)
      return False

    def parent__for(self ,key):
      "the window a small window asking something opens over: the panel's window when open, else this one"
      return self.map__window.get(key) or self

    def on_close(self ,*_):
      "keep the size and the windows open, then close those windows with this one"
      self.state.size__set(SIZE__INITIAL ,self.get_width() ,self.get_height())
      self.state.open__set(list(self.map__window) + (["files"] if self.list__files_window else []))
      for window in list(self.map__window.values()) + list(self.list__files_window):
        window.close()
      return False

    # ----------------------------------------------------------------------------
    # requests

    def request(self ,what ,function ,*argument):
      """
      Make a request through Request·Composer and report it: what the
      interpreter did, or why the request was refused. Returns what the work
      function returns, or None when it was refused.
      """
      try:
        value = function(*argument)
      except composer.RequestError as error:
        self.report(what ,refusal__lines(error))
        return None
      output = value[1] if isinstance(value ,tuple) else value
      if isinstance(output ,str):
        self.report(what ,composer.list__done(output) or ["done"])
      return value

    def report(self ,what ,list__line):
      "add a request's report to the log, the window's database and the status line"
      self.log__append(WindowState.now() ,what ,list__line)
      self.state.request__add(what ,list__line)
      first = list__line[0] if list__line else ""
      self.status__label.set_text(f"last: {what}" + (f": {first}" if first and first != "done" else ""))
      self.status__label.set_tooltip_text("\n".join([what] + list__line))

    def log__append(self ,stamp ,what ,list__line):
      report__insert(self.request__buffer ,f"{stamp}  {what}" ,list__line)
      if self.request__text is not None:
        view = self.request__text
        GLib.idle_add(lambda: view.scroll_to_mark(self.request__end ,0.0 ,True ,0.0 ,1.0) and False)

    def request__load(self):
      "the requests kept from earlier openings, into the log"
      for stamp ,what ,list__line in self.state.list__request(REQUEST__SHOWN):
        self.log__append(stamp ,what ,list__line)
      if self.state.problem:
        self.status__label.set_text(f"the window keeps nothing between openings: {self.state.problem}")

    # ----------------------------------------------------------------------------
    # the initial window's parts

    def line__account(self):
      name = self.window_account.name
      parent = AccountTree.parent_of(name)
      if not parent:
        relation = "root, at the top of the account tree"
      elif parent == "root":
        relation = "login account"
      else:
        relation = f"child account of {parent}"
      line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      label = self.label(f"<big><b>{escape(name)}</b></big>    {escape(relation)} · system uid {self.window_account.uid}"
                         ,markup=True)
      label.set_hexpand(True)
      line.append(label)
      settings = Gtk.Button(label="settings")
      settings.set_tooltip_text("the command the run button gives an account, and what a file and a directory are opened with")
      settings.connect("clicked" ,lambda b: self.window__open("settings"))
      line.append(settings)
      return line

    def panel__settings(self):
      """
      The window's settings, kept in its state database for every window of
      this account: the command the account window's run button runs in the
      account of its row, as the first thing that account's login shell does,
      with no terminal: emacsclient -c, say, for an editor in place of a
      shell; and the commands the files window opens a file and a directory
      with.
      """
      frame ,box = self.panel("Settings")
      box.append(self.label("<b>The run button of the account window runs</b>" ,markup=True))
      entry = Gtk.Entry(text=self.state.run_command__of() ,placeholder_text='emacsclient -c -a ""' ,hexpand=True)
      entry.set_tooltip_text("read as a line typed at the account's login shell; what it writes goes to the journal")
      def keep(*_):
        self.state.run_command__set(entry.get_text())
        self.account__fill()           # the run buttons are offered while there is a command
      entry.connect("changed" ,keep)
      box.append(entry)
      box.append(self.label("It runs as the first thing the account's login shell does, so it finds the programs a"
                            " shell of the account would. It has no terminal: for a program that needs one, use enter."
                            " While it is empty, run is greyed out." ,dim=True))
      box.append(self.label("<b>The files window opens</b>" ,markup=True))
      for name ,text ,tooltip in (("open" ,"a file with:" ,"double-click, open, and open in an entry's menu")
                                  ,("browse" ,"a directory with:" ,"browse, beside new folder, and browse in a directory's menu")):
        # its own name: entry, above, is the run command's, which keep() reads when called
        command__entry = Gtk.Entry(text=self.state.command__of(name) ,placeholder_text=WindowState.COMMAND__DEFAULT
                                   ,hexpand=True)
        command__entry.set_tooltip_text(f"{tooltip}; the path is added after the command")
        command__entry.connect("changed" ,lambda e ,n=name: self.state.command__set(n ,e.get_text()))
        box.append(self.row([self.label(text ,wrap=False) ,command__entry] ,is__expand=False))
      box.append(self.label("Each runs under the account whose file or directory it is, as the first thing that account's"
                            " login shell does, with the path added after it: emacs client, say, which shows a directory"
                            " in dired. xdg-open lets the desktop choose, by the file's kind, and for a directory its file"
                            " manager, nautilus on GNOME; empty is xdg-open. A command a child cannot find on its own"
                            " PATH is given by its full path." ,dim=True))
      return frame

    def row__open(self):
      line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      for key ,text ,tooltip in (
          ("account" ,"account" ,"this account and every account below it, with what can be done to each: its window, a"
           " shell, a share, making a child, renaming and deallocating")
          ,("files" ,"file" ,"copy, move, open and share the files of this account and the accounts below it")
          ,("sound" ,"sound" ,"the tree's buses, the grant box and permits of every account of the tree, the devices, and the volumes")):
        # the login account owns the tree's sound; another account has no Sound window
        if key == "sound" and not self.is__login_window(): continue
        button = Gtk.Button(label=text)
        button.set_tooltip_text(tooltip)
        button.connect("clicked" ,lambda b ,k=key: self.window__open(k))
        line.append(button)
      return line

    def line__status(self):
      self.status__label = Gtk.Label(xalign=0 ,hexpand=True ,ellipsize=Pango.EllipsizeMode.END)
      self.status__label.set_text("last: none yet")
      log = Gtk.Button(label="request log")
      log.set_tooltip_text("every request this window has made, kept between openings, with what was done or why it was refused")
      log.connect("clicked" ,lambda b: self.window__open("request"))
      return self.row([self.status__label ,log] ,is__expand=False)

    # ----------------------------------------------------------------------------
    # the panels, each shown in a window of its own

    def panel__request(self):
      frame ,box = self.panel("Request log")
      self.request__text = Gtk.TextView(buffer=self.request__buffer ,editable=False ,cursor_visible=False,
                                        wrap_mode=Gtk.WrapMode.WORD_CHAR)
      self.request__text.add_css_class("account-tree-text")
      scroller = Gtk.ScrolledWindow(min_content_height=300 ,min_content_width=600 ,vexpand=True)
      scroller.set_child(self.request__text)
      box.append(scroller)
      box.append(self.label(f"each change is a request of {self.window_account.name}; the request guard decides" ,dim=True))
      text ,buffer = self.request__text ,self.request__buffer
      GLib.idle_add(lambda: text.scroll_to_mark(buffer.get_insert() ,0 ,False ,0 ,0) and False)
      return frame

    def panel__account(self):
      """
      One row for the window account, then one for each account below it,
      depth first, each followed by the accounts below it, as the Sound and
      files windows list them. In a row: the account's name, from the window
      account; a button for each thing done to an account; and its state,
      read again every few seconds, so a session starting or ending shows
      without reopening the window. A button that does not apply to the
      account is greyed out, and its tooltip says why.
      """
      frame ,self.account__box = self.panel("Account")
      self.account__fill()
      return frame

    def list__account_button(self ,account ,has__below):
      """
      The buttons of the row of account, as (label ,what it does ,action
      ,why it is greyed out when action is None). Every row has the same, in
      one order, so each is a column.
      """
      name = account.name
      is__own = name == self.window_account.name
      command = self.state.run_command__of()
      def below(action):
        "action, on the row of an account below the window account; None on its own"
        return None if is__own else lambda: action(account)
      return (
        ("window" ,f"open the window of {name}; it runs under {name}, with its authority"
         ,below(self.window_of__open) ,"this is its window")
        ,("enter" ,f"open a terminal with a login shell of {name}"
          ,below(self.enter) ,"an account is entered from above it")
        ,("run" ,f"run {command or 'the command settings gives'} in {name}, with no terminal"
          ,below(lambda a: self.command__run(a ,command)) if command else None
          ,"an account is entered from above it" if is__own else "settings, in the initial window, gives no command")
        ,("share" ,f"the accounts {name} is shared with, sharing it with another, and ending a share"
          ,lambda: self.share__open(account) ,"")
        ,("make child" ,f"make an account below {name}" ,lambda: self.child_account__make(account) ,"")
        ,("rename" ,f"give {name} another short name, and each account below it the name that follows"
          ,below(self.rename) ,"an account is renamed from above it")
        ,("deallocate" ,f"remove {name}: its processes end, its system account goes, its home is moved to account-deallocated"
          " on its storage"
          ,None if has__below else below(self.deallocate)
          ,"an account is deallocated from above it" if is__own else "deallocate the accounts below it first"))

    def account__fill(self):
      box = self.account__box
      if box is None: return             # the account window is not open
      box__clear(box)
      self.account_state__label = []
      grid = Gtk.Grid(column_spacing=PAD ,row_spacing=PAD)
      set__session = AccountTree.set__session__system_uid()
      list__account = [self.window_account] + AccountTree.list__account_below(self.window_account.name)
      set__parent = {AccountTree.parent_of(account.name) for account in list__account}
      for i ,account in enumerate(list__account):
        is__own = i == 0
        label = self.label(account.name if is__own else name__relative(account.name ,self.window_account.name) ,wrap=False)
        # right justified, as in the patch panel, so each name ends beside its row's buttons
        label.set_xalign(1)
        label.set_tooltip_text(f"{account.name}\nhome {account.home}, "
                               f"{'present' if account.home_exists else 'not found'}\nsystem uid {account.uid}")
        grid.attach(label ,0 ,i ,1 ,1)
        list__button = self.list__account_button(account ,account.name in set__parent)
        for column ,(text ,description ,action ,reason) in enumerate(list__button ,1):
          button = self.option(text ,description ,action ,reason)
          button.add_css_class("account-tree-compact")
          grid.attach(button ,column ,i ,1 ,1)
        state = self.label(AccountTree.state(account ,set__session) ,dim=True ,wrap=False)
        state.set_margin_start(PAD)
        grid.attach(state ,len(list__button) + 1 ,i ,1 ,1)
        self.account_state__label.append((account ,state))
      box.append(grid)
      box.append(self.row([self.option("make resource" ,f"the kinds of resource that can be made for {self.window_account.name}, by group"
                                       ,lambda: self.window__open("make"))] ,is__expand=False))

    def tree__fill(self):
      "read again what a change in the tree changes: the account window, the files windows' accounts, the share and the sound"
      self.list__below__name = list__account_below(self.window_account.name)
      self.account__fill()
      for window in self.list__files_window:
        window.list__name__refresh()
      if AccountTree.account(self.share__account.name) is None:
        self.share__account = self.window_account    # the account shown was renamed or deallocated
      self.share__fill()
      self.sound__fill()

    def notice__attach(self):
      """
      Hold the watch on the tree's notice and have GLib's main loop wake on
      it. False when the notice file does not exist yet, before the tree's
      first change since the system started; the state timer tries again.
      """
      if not self.notice.open():
        return False
      self.notice__source = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT ,self.notice.fd ,GLib.IOCondition.IN
                                                  ,self.notice__on)
      return True

    def notice__on(self ,fd ,condition):
      is__changed = self.notice.read()
      if is__changed and not self.is__refresh_due:
        # notices that come together make one refresh
        self.is__refresh_due = True
        GLib.timeout_add(200 ,self.refresh)
      if self.notice.fd is None:
        self.notice__source = None
        return False                   # the file went; the state timer watches it again
      return True

    def refresh(self):
      "read every open panel again, after a notice"
      self.is__refresh_due = False
      self.tree__fill()
      return False

    def refresh_account_state(self):
      if not self.get_visible():
        self.notice.close()
        return False
      if self.notice__source is None and self.notice__attach():
        self.refresh()                 # the notice file was made, so a change was made
      # an account made, renamed or deallocated from elsewhere, at any depth
      if list__account_below(self.window_account.name) != self.list__below__name:
        self.tree__fill()
        return self.get_visible()
      if self.account_state__label:
        set__session = AccountTree.set__session__system_uid()
        for account ,label in self.account_state__label:
          label.set_text(AccountTree.state(account ,set__session))
      return self.get_visible()       # False stops the timer once the window is closed

    def panel__share(self):
      """
      The accounts one account, the window account or one below it, is shared
      with on this system, each with a button ending the share, and sharing
      with another. A share makes the member a member of the account's own
      group. The account is the one whose share button was pressed last.
      """
      frame ,self.share__box = self.panel("Share")
      self.share__fill()
      return frame

    def share__fill(self):
      box = self.share__box
      if box is None: return             # the Share window is not open
      box__clear(box)
      name = self.share__account.name
      list__member = Share.list__member(name)
      box.append(self.label(f"{name} is shared with" ,dim=True))
      if not list__member:
        box.append(self.label("(no account)" ,dim=True))
      for member in list__member:
        end = Gtk.Button(label="end")
        end.set_tooltip_text(f"end the share of {name} with {member}")
        end.connect("clicked" ,lambda b ,m=member: self.share__remove(m))
        box.append(self.row([self.label(member) ,end] ,is__expand=False))
      entry = self.entry("account" ,"an account name, relative to the current account, or absolute with a leading ·")
      button = Gtk.Button(label="share with")
      button.set_tooltip_text(f"make the account typed a member of {name}'s own group")
      def share(*_):
        self.share__with(entry.get_text().strip())
      button.connect("clicked" ,share)
      entry.connect("activate" ,share)
      box.append(self.row([entry ,button] ,is__expand=False))
      box.append(self.label("to choose what a member can read, select it in the files window and use share" ,dim=True))

    def share__open(self ,account):
      "the share window, of account"
      self.share__account = account
      self.share__fill()                 # when it is open, of another account
      self.window__open("share")

    def panel__make(self):
      """
      One button per group of resources. Each opens the window for making
      resources of that group for the window account.
      """
      frame ,box = self.panel("Make resource")
      for group ,list__kind in ResourceKind.list__kind__by_group():
        button = Gtk.Button(label=group)
        button.set_tooltip_text(", ".join(kind.name for kind in list__kind))
        button.connect("clicked" ,lambda b ,g=group: self.open_make(g))
        box.append(button)
      return frame

    def panel__sound(self):
      """
      The Sound panel; its title is Sound, then the version of the code this
      window runs, its last number the pass, so a person sees whether a pass
      just installed is the one running; a window opened before the install
      shows the version before it. The headings are in the patch panel,
      each before the title of the matrix it grants. The window is the
      login account's alone: it owns the tree's sound.
      """
      frame ,self.sound__box = self.panel("Sound")
      title = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      title.append(self.label("<b>Sound</b>" ,markup=True ,wrap=False))
      version = self.label(Version.VERSION ,wrap=False ,dim=True)
      version.set_tooltip_text("the version of Account-Tree this window runs; its last number is the pass")
      title.append(version)
      frame.set_label_widget(title)
      self.router__problem = router__ensure()
      self.sound__fill()
      return frame

    def sound__master_check(self ,sound ,end):
      """
      The heading for end, set before the title of its matrix in the patch
      panel: gather before the producers', broadcast before the consumers',
      so it is plain what it grants. It is the login account's switch over
      the system's grant: blank when off; a green check when on and the
      system's grant held; a dash when on and the grant not held. Every box
      of the tree for its end is green only while the heading is. None when
      the sound has no heading for end.
      """
      name = self.window_account.name
      for master in sound["list__master"]:
        if master["end"] != end: continue
        end ,is__on ,is__reached = master["end"] ,master["is__on"] ,master["is__reached"]
        check = Gtk.CheckButton()
        check.add_css_class("account-tree-own")
        check.set_active(is__reached and is__on)
        check.set_inconsistent(is__on and not is__reached)
        source = ("the system's grant is held" if is__reached else
                  f"the system issues no grant to {name}; the administrator issues one with"
                  f" Account-Tree_admin sound grant issue {name}")
        check.set_tooltip_text(f"the heading for {end} ends, {'on' if is__on else 'off'}: {source}; every row of the tree"
                               f" is {'on as its box says' if is__on else 'silent'} on {end} ends;"
                               f" click to turn it {'off' if is__on else 'on'}")
        check.connect("toggled" ,lambda c ,e=end ,o=is__on: self.sound__own_toggle(f"master.{e}" ,not o))
        return check
      return None

    def sound__own_toggle(self ,switch ,is__on):
      name = self.window_account.name
      self.request(f"turn the {switch} switch of {name} {'on' if is__on else 'off'}" ,composer.sound_own_set ,name ,switch ,is__on)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__fill(self):
      """
      Fill the Sound window and each of its own windows open, from one
      sound_show: the Sound window, the headings, the toolbar, a
      summary, and the buttons that open the patch panel, the input weights,
      the broadcast strength and the awareness, each in a window of its own,
      as the four together are too large for many screens.
      """
      box = self.sound__box
      if box is None and not self.sound__sub: return     # no Sound window is open
      name = self.window_account.name
      for b in [box] + list(self.sound__sub.values()):
        if b is not None: box__clear(b)
      try:
        sound = composer.sound_show(name)
      except composer.RequestError as error:
        for b in [box] + list(self.sound__sub.values()):
          if b is None: continue
          b.append(self.label(f"no sound to show: {error}" ,dim=True))
          for line in [line.strip() for line in (error.output or "").splitlines() if "broken" in line]:
            b.append(self.label(line ,dim=True))
          refresh = Gtk.Button(label="read again" ,halign=Gtk.Align.START)
          refresh.connect("clicked" ,lambda b: self.sound__fill())
          b.append(refresh)
        return
      self.sound = sound
      is__login = name == sound["login"]
      if box is not None:
        self.sound__summary(box ,sound ,is__login)
      for key ,b in list(self.sound__sub.items()):
        self.sound__part_fill(key ,b ,sound ,is__login)
      # the windows are rebuilt; nothing in them is to take the focus and
      # show as selected
      for key in ("sound" ,) + LIST__SOUND_WINDOW:
        window = self.map__window.get(key)
        if window is not None:
          GLib.idle_add(lambda w=window: w.set_focus(None) and False)

    def sound__summary(self ,box ,sound ,is__login):
      """
      The Sound window: the toolbar, what this account's sound is, in a few
      lines, the awareness in a line, and the buttons that open the parts of
      the patch panel.
      """
      problem = getattr(self ,"router__problem" ,None)
      if problem:
        box.append(self.label(problem))
      if not sound["is__configured"]:
        box.append(self.label("sound is not configured for the tree yet: the first switch or permit set, or the first bus made,"
                              " makes the default buses" ,dim=True))
      # the toolbar: help, and read again; the buses are made, numbered and
      # deleted in the patch panel's bus panel
      toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      help_ = Gtk.MenuButton(label="help")
      popover = Gtk.Popover()
      text = Gtk.Label(label=TEXT__SOUND_HELP ,wrap=True ,xalign=0)
      text.set_max_width_chars(80)
      popover.set_child(text)
      help_.set_popover(popover)
      toolbar.append(help_)
      refresh = Gtk.Button(label="read again")
      refresh.set_tooltip_text("read the sound of this account again")
      refresh.connect("clicked" ,lambda b: self.sound__fill())
      toolbar.append(refresh)
      box.append(toolbar)
      for line in self.list__sound_line(sound):
        box.append(self.label(line))
      # the awareness, in a line: a status, so it is read again, the routers'
      # reports being rewritten every five seconds; once a little after the
      # window is filled, as after a change the routers report the new state
      # within five seconds, and then every half minute while it is open
      self.aware__line_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
      box.append(self.aware__line_box)
      self.aware__line_refresh()
      GLib.timeout_add_seconds(SECOND__AWARE + 2 ,lambda: self.aware__line_refresh() and False)
      if self.aware__line_timer is None:
        self.aware__line_timer = GLib.timeout_add_seconds(SECOND__AWARE_LINE ,self.aware__line_tick)
      row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      for key ,tip in (("patch" ,"the two matrices: which signal producers reach each bus, and which consumers hear it")
                       ,("weight" ,"how loud each signal consumer takes in what reaches it")
                       ,("strength" ,"how loud each signal producer puts out its signal")
                       ,("aware" ,"whether each account's sound is as the patch panel says, and what is being repaired")):
        button = Gtk.Button(label=WINDOW__TITLE[key])
        button.set_tooltip_text(tip)
        button.connect("clicked" ,lambda b ,k=key: self.window__open(k))
        row.append(button)
      box.append(row)

    def list__sound_line(self ,sound):
      "what this account's sound is, in a few lines: the buses, what it plays onto and hears, the devices on the buses"
      list__bus = [b for b in sound["list__bus"]]
      list__line = []
      if list__bus:
        text = ", ".join(str(b["number"]) + (" (disabled)" if b["is__off"] else "") for b in list__bus)
        list__line.append(f"buses: {text}")
      own = sound["list__row"][0]
      def buses(end):
        return [p.partition(".")[0] for p in (m["permit"] for m in own["list__mark"] if m["mark"] == "full")
                if p.endswith("." + end) and not p.startswith("grant")]
      gather ,broadcast = buses("gather") ,buses("broadcast")
      list__line.append(f"{AccountTree.short_name(own['name'])} plays onto "
                        + (f"bus {', '.join(gather)}" if gather else "no bus")
                        + "; hears " + (f"bus {', '.join(broadcast)}" if broadcast else "no bus"))
      for r in sound["list__row"][1:]:
        if r["kind"] != "device" or not r["is__present"]: continue
        on = [p.partition(".")[0] for p in (m["permit"] for m in r["list__mark"] if m["mark"] == "full") if not p.startswith("grant")]
        if on:
          list__line.append(f"{r['description']}: bus {', '.join(on)}")
      return list__line

    def panel__sound_part(self ,key):
      """
      One of the Sound window's own windows: the patch panel, the input
      weights, the broadcast strength, or the awareness, which reads the
      routers' reports again every few seconds while it is open.
      """
      frame ,box = self.panel({"patch": "Patch panel" ,"weight": "Input weights" ,"strength": "Broadcast strength"
                               ,"aware": "Awareness"}[key])
      self.sound__sub[key] = box
      if key == "aware" and self.aware__timer is None:
        self.aware__timer = GLib.timeout_add_seconds(SECOND__AWARE ,self.aware__tick)
      # filled before the window is shown, which takes the size of what it
      # holds then: from the sound the Sound window read, or read now
      sound = getattr(self ,"sound" ,None)
      if sound is not None:
        self.sound__part_fill(key ,box ,sound ,self.window_account.name == sound["login"])
      else:
        self.sound__fill()
      return frame

    def sound__part_fill(self ,key ,box ,sound ,is__login):
      if key == "patch":
        side = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD*2)
        for end ,title in (("gather" ,"Signal producers to bus gather")
                           ,("broadcast" ,"Signal consumers from bus broadcast")):
          frame ,inner = self.panel(title)
          frame.set_valign(Gtk.Align.START)
          # the heading for the matrix's end, before its title
          check = self.sound__master_check(sound ,end)
          if check is not None:
            heading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
            heading.append(check)
            heading.append(self.label(f"<b>{title}</b>" ,markup=True ,wrap=False))
            frame.set_label_widget(heading)
          inner.append(self.sound__matrix(sound ,is__login ,end))
          side.append(frame)
        frame ,inner = self.panel("Bus")
        frame.set_valign(Gtk.Align.START)
        inner.append(self.sound__bus_panel(sound ,is__login))
        side.append(frame)
        box.append(side)
        if any(link["is__cycle"] for link in sound["list__bus_link"]):
          box.append(self.label("red: links between buses that form a loop; the hub does not make them while the loop is closed"
                                ,dim=True))
      elif key in ("weight" ,"strength"):
        box.append(self.sound__level(sound ,is__login ,key))
      elif key == "aware":
        self.aware__fill(box)

    # ---- awareness

    def sound__health(self):
      "the health of this account's sound and of each below it, from sound_health_show, or None when it could not be read"
      try:
        return composer.sound_health_show(self.window_account.name)
      except composer.RequestError:
        return None

    def aware__line(self ,list__health):
      "the awareness in a line, for the Sound window"
      list__bad = [h for h in list__health if h["state"] in ("stopped" ,"failing" ,"repairing" ,"unreached")]
      list__running = [h for h in list__health if h["state"] not in ("no session" ,"not here")]
      list__warning = [w for h in list__health for w in h.get("list__warning") or []]
      list__note = [n for h in list__health for n in h.get("list__note") or []]
      if not list__bad:
        text = f"awareness: the sound of each account in use, {len(list__running)}, is as the patch panel says"
        if list__warning:
          text += f"; {len(list__warning)} warning{'s' if len(list__warning) > 1 else ''}: {list__warning[0]}"
        elif list__note:
          text += f"; {len(list__note)} note{'s' if len(list__note) > 1 else ''}: {list__note[0]}"
        widget = self.label(text)
        widget.add_css_class("account-tree-aware-warning" if list__warning else "account-tree-aware-ok")
        return widget
      first = list__bad[0]
      widget = self.label(f"awareness: {len(list__bad)} of {len(list__running)} accounts in use differ from the patch panel;"
                          f" {AccountTree.short_name(first['account'])}: {first['state']}"
                          + (f", {first['list__problem'][0]}" if first["list__problem"] else ""))
      widget.add_css_class("account-tree-aware-failing" if any(h["state"] in ("stopped" ,"failing") for h in list__bad)
                           else "account-tree-aware-warning")
      return widget

    def aware__line_refresh(self):
      "read the routers' reports and put the awareness line in the Sound window, while it is open; True when it is"
      holder = self.aware__line_box
      if holder is None: return False
      list__health = self.sound__health()
      box__clear(holder)
      if list__health is not None:
        holder.append(self.aware__line(list__health))
      return True

    def aware__line_tick(self):
      "every half minute while the Sound window is open, its awareness line read again"
      if self.aware__line_refresh(): return True
      self.aware__line_timer = None
      return False

    def aware__tick(self):
      "read the routers' reports again, while the Awareness window is open"
      box = self.sound__sub.get("aware")
      if box is None:
        self.aware__timer = None
        return False
      box__clear(box)
      self.aware__fill(box)
      return True

    def aware__fill(self ,box):
      """
      The Awareness window: for this account and each below it, whether its
      sound is as the patch panel says, as its own router reports it every
      few seconds: ok; repairing, a difference the router is mending;
      failing, one it has not mended, which it repairs by steps, reading its
      plan again, then starting again; stopped, its router not running
      though the account is in use, which the hub's router starts within
      half a minute, or start router does now; unreached, its PipeWire not
      answering; no session, the account not in use, with no sound to keep.
      Each router's version is shown, so one running code older than this
      window is seen. A warning, in yellow, is something the router sees but
      does not repair, as a granted microphone giving only zeros; with
      warnings and no problem the state is warning. A note, in the plain
      colour, is something in effect as the records say that a person looking
      for missing sound needs to know, as a device muted by its own row. Each
      says since when it has held: the window shows conditions in effect, a
      summary of the router's journal, which keeps the events.
      """
      list__health = self.sound__health()
      if list__health is None:
        box.append(self.label("the routers' reports could not be read" ,dim=True))
        return
      box.append(self.aware__line(list__health))
      grid = Gtk.Grid(column_spacing=PAD*2 ,row_spacing=2)
      for column ,text in enumerate(("account" ,"state" ,"version" ,"" ,"what differs")):
        head = self.label(f"<b>{text}</b>" ,markup=True ,wrap=False)
        if column == 0: head.set_xalign(1)
        grid.attach(head ,column ,0 ,1 ,1)
      for i ,h in enumerate(list__health ,1):
        name = self.label(AccountTree.short_name(h["account"]) ,wrap=False ,dim=h["state"] in ("no session" ,"not here"))
        name.set_xalign(1)
        name.set_tooltip_text(h["account"])
        grid.attach(name ,0 ,i ,1 ,1)
        state = self.label(h["state"] ,wrap=False ,dim=h["state"] in ("no session" ,"not here"))
        css = {"ok": "account-tree-aware-ok" ,"warning": "account-tree-aware-warning" ,"repairing": "account-tree-aware-warning"
               ,"unreached": "account-tree-aware-warning" ,"failing": "account-tree-aware-failing"
               ,"stopped": "account-tree-aware-failing"}.get(h["state"])
        if css: state.add_css_class(css)
        grid.attach(state ,1 ,i ,1 ,1)
        version = self.label(h["version"] ,wrap=False ,dim=h["version"] == Version.VERSION)
        if h["version"] and h["version"] != Version.VERSION:
          version.add_css_class("account-tree-aware-failing")
          version.set_tooltip_text(f"this window runs {Version.VERSION}; the router starts again with the new code on its own")
        grid.attach(version ,2 ,i ,1 ,1)
        if h["state"] == "stopped":
          start = Gtk.Button(label="start router" ,valign=Gtk.Align.CENTER)
          start.add_css_class("account-tree-compact")
          start.connect("clicked" ,lambda b ,n=h["account"]: self.sound__router_start(n))
          grid.attach(start ,3 ,i ,1 ,1)
        differ = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        problem = self.label("; ".join(h["list__problem"]) if h["list__problem"] else "" ,wrap=True)
        problem.set_max_width_chars(70)
        differ.append(problem)
        for text in h.get("list__warning") or []:
          warning = self.label(f"warning: {text}" ,wrap=True)
          warning.set_max_width_chars(70)
          warning.add_css_class("account-tree-aware-warning")
          differ.append(warning)
        for text in h.get("list__note") or []:
          note = self.label(f"note: {text}" ,wrap=True)
          note.set_max_width_chars(70)
          differ.append(note)
        grid.attach(differ ,4 ,i ,1 ,1)
      box.append(grid)

    def sound__router_start(self ,name):
      self.request(f"start the sound router of {name}" ,composer.sound_router_start ,name)
      GLib.timeout_add_seconds(2 ,lambda: self.aware__tick() and False)

    def menu_button(self ,label ,list__item ,tooltip=None):
      """
      A button that drops down a menu: list__item, (label ,is__sensitive
      ,action) each, an item that cannot be chosen now shown greyed out.
      """
      # a menu button with no label shows the arrow alone
      button = Gtk.MenuButton(label=label) if label else Gtk.MenuButton()
      button.set_popover(self.menu__popover(list__item))
      if tooltip: button.set_tooltip_text(tooltip)
      return button

    def menu__popover(self ,list__item):
      popover = Gtk.Popover()
      menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
      for text ,is__sensitive ,action in list__item:
        item = Gtk.Button(label=text ,has_frame=False)
        item.get_child().set_halign(Gtk.Align.START)
        item.set_sensitive(is__sensitive)
        def chosen(_ ,a=action):
          popover.popdown()
          GLib.idle_add(lambda: a() and False)
        item.connect("clicked" ,chosen)
        menu.append(item)
      popover.set_child(menu)
      return popover

    def right_menu__attach(self ,widget ,list__item):
      "the right button on widget drops down a menu of list__item, as menu_button's"
      popover = self.menu__popover(list__item)
      popover.set_parent(widget)
      gesture = Gtk.GestureClick(button=3)
      gesture.connect("pressed" ,lambda g ,n ,x ,y: popover.popup())
      widget.add_controller(gesture)

    def sound__matrix(self ,sound ,is__login ,end):
      """
      One of the two matrices, of the same form in every account's window.
      With end gather, the sound producers, a column for each bus's gather
      end; with end broadcast, the sound consumers, a column for each bus's
      broadcast end; the title of its panel says which, so a column is
      headed by its bus's number alone. Above the numbers, a menu for each
      bus: disable, enable, add a bus to the right, delete. The rows, from
      the top: the window account; each device for that end, a source among
      the producers and a sink among the consumers; every account below the
      window account, depth first, each named from the window account, as
      zone·Taiwan's child Signal is Taiwan·Signal in zone's window; and each
      bus's other end, its links. The grant column is first.

      Each matrix's grant column is for its own end, independent of the
      other's, and each row's box independent of every other row's: off,
      blank; on, full while the heading for the end is, gray while it is
      not. The login account's own box is its self switch. The heading for
      the matrix's end is before the matrix's title. A
      device's grant cell is hatched when the device is not on this system,
      and its settings are kept: its switch can be turned on, and is a dash
      until the device is here, then green. The right button on a grant cell
      gives a menu: grant on, grant off, and for a device not on this
      system, delete row. A permit is blue only while its
      row has the grant; held in a row without the grant, it is a dash. The
      devices, the bus rows and the bus panel are the hub's, set only in the
      login account's window.
      """
      list__bus = sound["list__bus"]
      other = "broadcast" if end == "gather" else "gather"
      map__link = {(link["from"] ,link["to"]): link for link in sound["list__bus_link"]}
      set__loop = {n for link in sound["list__bus_link"] if link["is__cycle"] for n in (link["from"] ,link["to"])}
      set__off = {bus["number"] for bus in list__bus if bus["is__off"]}
      grid = Gtk.Grid(column_spacing=PAD ,row_spacing=PAD)
      # the headings; the buses are made, enabled and deleted in the bus panel
      row_head = self.label("<b>row</b>" ,markup=True ,wrap=False)
      row_head.set_xalign(1)
      grid.attach(row_head ,0 ,1 ,1 ,1)
      head = self.label("<b>grant</b>" ,markup=True ,wrap=False)
      head.set_halign(Gtk.Align.CENTER)
      head.set_tooltip_text(f"each row's grant box for {end} ends, independent of the other matrix's and of every other"
                            " row's; green while the heading before the title is; the right button gives a menu")
      grid.attach(head ,1 ,1 ,1 ,1)
      for column ,bus in enumerate(list__bus ,2):
        is__off = bus["is__off"]
        title = self.label(f"<b>{bus['number']}</b>" ,markup=True ,wrap=False ,dim=is__off)
        title.set_halign(Gtk.Align.CENTER)
        title.set_tooltip_text(f"the {end} end of bus {bus['number']}" + (", disabled: its connections kept, nothing passes"
                                                                         " through it" if is__off else ""))
        grid.attach(title ,column ,1 ,1 ,1)

      own = sound["list__row"][0]
      kind__end = "source" if end == "gather" else "sink"
      list__row = [(own["name"] ,own)]
      list__row += [(r["description"] or r["name"] ,r) for r in sound["list__row"][1:]
                    if r["kind"] == "device" and any(m["permit"] == f"grant.{end}" and m["mark"] != "none" for m in r["list__mark"])]
      list__row += [(name__relative(r["name"] ,self.window_account.name) ,r) for r in sound["list__row"][1:] if r["kind"] == "account"]
      list__row += [(f"bus {bus['number']} {other}" ,{"kind": "bus" ,"name": bus["number"]}) for bus in list__bus]

      for i ,(text ,row) in enumerate(list__row ,2):
        is__own = i == 2
        is__absent = row["kind"] == "device" and not row["is__present"]
        # a row muted by its own volume, its broadcast strength among the
        # producers or its input weight among the consumers, says so in red
        # beside its name, so the mute is seen where the sound is routed
        is__muted = row["kind"] != "bus" and (row["is__mute"] if end == "gather" or row["kind"] == "device"
                                              else row["is__weight_mute"])
        label = self.label(f"{text} (muted)" if is__muted else text ,wrap=False
                           ,dim=is__absent or (row["kind"] == "bus" and row["name"] in set__off))
        if is__muted:
          label.add_css_class("account-tree-aware-failing")
        # right justified, so each name ends beside its row's cells
        label.set_xalign(1)
        if row["kind"] == "device":
          label.set_tooltip_text("\n".join([row["description__device"] ,row["name"]]
                                           + ([] if row["is__present"] else ["not on this system; its settings are kept"])
                                           + (["the right button names it"] if is__login else [])))
          if is__login:
            self.right_menu__attach(label ,[("name" ,True ,lambda r=row ,w=label: self.device__name_ask(r ,w))])
        if row["kind"] == "bus":
          if row["name"] in set__loop:
            label.add_css_class("account-tree-loop-label")
          grid.attach(self.row__name(label ,row ,text ,end) ,0 ,i ,1 ,1)
          grid.attach(Gtk.Label(label="") ,1 ,i ,1 ,1)
          for column ,bus in enumerate(list__bus ,2):
            # producers: this bus's broadcast to the column's gather; consumers: the column's broadcast to this bus's gather
            key = (row["name"] ,bus["number"]) if end == "gather" else (bus["number"] ,row["name"])
            link = map__link.get(key)
            mark = "blank" if link is None else ("full" if sound["has__grant"] and not set(key) & set__off else "gray")
            check = Gtk.CheckButton(halign=Gtk.Align.CENTER)
            check.add_css_class("account-tree-loop" if link is not None and link["is__cycle"] else "account-tree-permit")
            check.set_active(mark == "full")
            check.set_inconsistent(mark == "gray")
            check.set_sensitive(is__login and bus["number"] not in set__off and row["name"] not in set__off)
            loop = "; in a loop, so the hub does not make it" if link is not None and link["is__cycle"] else ""
            how = f"; click to {'unlink' if link else 'link'}" if is__login else "; set in the login account's window"
            check.set_tooltip_text(f"bus {key[0]} broadcast to bus {key[1]} gather: {'linked' if link else 'not linked'}{loop}{how}")
            check.connect("toggled" ,lambda c ,k=key ,is__on=link is None: self.sound__link_toggle(k ,is__on))
            grid.attach(check ,column ,i ,1 ,1)
          continue
        grid.attach(self.row__name(label ,row ,text ,end) ,0 ,i ,1 ,1)
        marks = {m["permit"]: m["mark"] for m in row["list__mark"]}
        list__cell = [(1 ,f"grant.{end}" ,None)] + [(column ,f"{bus['number']}.{end}" ,bus) for column ,bus in enumerate(list__bus ,2)]
        for column ,permit ,bus in list__cell:
          mark = marks.get(permit ,"none")
          if mark == "none":
            grid.attach(Gtk.Label(label="") ,column ,i ,1 ,1)
            continue
          is__grant = bus is None
          # the login account owns the tree's sound and sets every cell
          is__able = is__login
          if bus is not None and bus["is__off"]:
            is__able = False
          check = Gtk.CheckButton(halign=Gtk.Align.CENTER)
          check.add_css_class("account-tree-grant" if is__grant else "account-tree-permit")
          if is__grant and is__absent:
            check.add_css_class("account-tree-absent")
          check.set_active(mark == "full")
          check.set_inconsistent(mark == "gray")
          check.set_sensitive(is__able)
          symbol = SWITCH__SYMBOL if is__grant else MARK__SYMBOL
          verb = ("turn it on" if is__grant else "issue it") if mark == "blank" else ("turn it off" if is__grant else "revoke it")
          name = row["description"] if row["kind"] == "device" else row["name"]
          if is__own and is__grant:
            check.set_tooltip_text(f"the grant box of {row['name']} for {end} ends, its own programs alone:"
                                   f" {'off' if mark == 'blank' else 'on'}{'' if mark != 'gray' else ', and the heading not green'};"
                                   f" click to {verb}")
            toggle = lambda is__on: self.sound__own_toggle(f"self.{end}" ,is__on)
          else:
            where = ": not on this system; on, a dash until the device is here" if is__absent and is__grant else ""
            check.set_tooltip_text(f"{name}  {permit}: {symbol[mark]}{where}"
                                   + (f"; click to {verb}" if is__able else "; set in the login account's window"))
            toggle = lambda is__on ,r=row ,p=permit ,m=mark: self.sound__permit_set(r ,p ,is__on)
          check.connect("toggled" ,lambda c ,t=toggle ,m=mark: t(m == "blank"))
          if is__grant and is__able:
            self.right_menu__attach(check ,[
              ("grant on" ,mark == "blank" ,lambda t=toggle: t(True))
              ,("grant off" ,mark != "blank" ,lambda t=toggle: t(False))
            ] + ([("name" ,True ,lambda r=row ,w=check: self.device__name_ask(r ,w))] if row["kind"] == "device" else [])
              + ([("delete row" ,True ,lambda r=row: self.sound__device_delete(r))] if is__absent else []))
          grid.attach(check ,column ,i ,1 ,1)
      return grid

    def sound__bus_panel(self ,sound ,is__login):
      """
      The bus panel, right of the two matrices: at its top, renumber, which
      numbers the buses 1, 2, 3 in their order; then a row for each bus: its
      number, its green grant box, which enables the bus or disables it, its
      connections kept and nothing passing through it, a - that deletes it,
      after asking, and a + that adds a bus after it. With no bus, a + alone
      adds the first. The buses are the hub's, and set only in the login
      account's window; in another's the panel shows them and changes nothing.
      """
      holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD)
      how = "" if is__login else "; the login account's window changes the buses"
      renumber = Gtk.Button(label="renumber")
      renumber.set_tooltip_text("number the buses 1, 2, 3 in their order" + how)
      renumber.set_sensitive(is__login)
      renumber.connect("clicked" ,lambda b: self.sound__bus_renumber())
      holder.append(renumber)
      grid = Gtk.Grid(column_spacing=PAD ,row_spacing=PAD)
      for column ,title in enumerate(("bus" ,"grant")):
        head = self.label(f"<b>{title}</b>" ,markup=True ,wrap=False)
        head.set_halign(Gtk.Align.CENTER)
        grid.attach(head ,column ,0 ,1 ,1)
      list__bus = sound["list__bus"]
      for i ,bus in enumerate(list__bus ,1):
        number ,is__off = bus["number"] ,bus["is__off"]
        name = self.label(str(number) ,wrap=False ,dim=is__off)
        name.set_halign(Gtk.Align.CENTER)
        grid.attach(name ,0 ,i ,1 ,1)
        check = Gtk.CheckButton(halign=Gtk.Align.CENTER)
        check.add_css_class("account-tree-grant")
        check.set_active(not is__off)
        check.set_sensitive(is__login)
        check.set_tooltip_text(f"bus {number}: {'disabled, its connections kept, nothing passing through it' if is__off else 'enabled'}"
                               + (f"; click to {'enable' if is__off else 'disable'} it" if is__login else how))
        check.connect("toggled" ,lambda c ,n=number ,o=is__off: self.sound__bus_enable(n ,o))
        grid.attach(check ,1 ,i ,1 ,1)
        delete = Gtk.Button(label="-")
        delete.add_css_class("account-tree-compact")
        delete.set_sensitive(is__login)
        delete.set_tooltip_text(f"delete bus {number}, and every connection to it" + how)
        delete.connect("clicked" ,lambda b ,n=number: self.sound__bus_delete_ask(n))
        grid.attach(delete ,2 ,i ,1 ,1)
        add = Gtk.Button(label="+")
        add.add_css_class("account-tree-compact")
        add.set_sensitive(is__login)
        add.set_tooltip_text(f"add a bus after bus {number}" + how)
        add.connect("clicked" ,lambda b ,n=number: self.sound__bus_add(n))
        grid.attach(add ,3 ,i ,1 ,1)
      if not list__bus:
        add = Gtk.Button(label="+")
        add.add_css_class("account-tree-compact")
        add.set_sensitive(is__login)
        add.set_tooltip_text("add the first bus" + how)
        add.connect("clicked" ,lambda b: self.sound__bus_add(0))
        grid.attach(add ,3 ,1 ,1 ,1)
      holder.append(grid)
      return holder

    def sound__bus_delete_ask(self ,number):
      "delete bus number, after asking: its connections, the permits on its ends and its links, go with it"
      bus = next((b for b in (getattr(self ,"sound" ,None) or {}).get("list__bus" ,[]) if b["number"] == number) ,None)
      list__line = []
      if bus is not None:
        list__line.append(f"gather end: {', '.join(bus['list__gather']) or 'nothing'}")
        list__line.append(f"broadcast end: {', '.join(bus['list__broadcast']) or 'nothing'}")
      ConfirmWindow(self ,f"delete bus {number}" ,f"Delete bus {number}? Its connections go with it:"
                    ,list__line ,"Delete" ,lambda: self.sound__bus_delete(number)).present()

    # ---- what is known of a row

    def row__name(self ,label ,row ,text ,end):
      """
      A row's name in the patch panel: its label in a flat button, which
      opens the row's information window. The label keeps its tooltip and
      its right button menu.
      """
      button = Gtk.Button(child=label)
      button.add_css_class("flat")
      button.add_css_class("account-tree-row-name")
      button.set_halign(Gtk.Align.END)
      button.connect("clicked" ,lambda b: self.row__info_open(row ,text ,end))
      return button

    def row__info_open(self ,row ,text ,end):
      """
      The information window of a row of the patch panel: what the records
      hold for it, what the hub is to do with it and why, what this account's
      PipeWire holds for it now, and what awareness says of it, as text to
      read, select and copy whole, for a report. Read again reads it all again.
      """
      window = Gtk.Window(title=f"Account-Tree: {self.window_account.name}: {text}")
      window.set_default_size(760 ,560)
      root = self.get_root() if hasattr(self ,"get_root") else None
      if isinstance(root ,Gtk.Window): window.set_transient_for(root)
      box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL ,spacing=PAD
                    ,margin_top=PAD ,margin_bottom=PAD ,margin_start=PAD ,margin_end=PAD)
      bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      copy = Gtk.Button(label="copy")
      again = Gtk.Button(label="read again")
      bar.append(copy)
      bar.append(again)
      box.append(bar)
      view = Gtk.TextView(editable=False ,cursor_visible=False ,wrap_mode=Gtk.WrapMode.WORD_CHAR)
      view.add_css_class("account-tree-row-info")
      scroll = Gtk.ScrolledWindow(vexpand=True)
      scroll.set_child(view)
      box.append(scroll)
      window.set_child(box)
      def fill():
        view.get_buffer().set_text(self.row__info_text(row ,text ,end))
      def to_clipboard():
        buffer = view.get_buffer()
        content = buffer.get_text(buffer.get_start_iter() ,buffer.get_end_iter() ,False)
        provider = Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8" ,GLib.Bytes.new(content.encode("utf-8")))
        window.get_clipboard().set_content(provider)
        copy.set_label("copied")
        GLib.timeout_add_seconds(2 ,lambda: copy.set_label("copy") or False)
      copy.connect("clicked" ,lambda b: to_clipboard())
      again.connect("clicked" ,lambda b: fill())
      fill()
      window.present()

    def row__info_text(self ,row ,text ,end):
      """
      The text of a row's information window. Its parts:

        the row       its name in the panel and in full, the time, in UTC,
                      the version, and the account the window runs under
        patch panel   for each end the row has: its grant switch, and the
                      buses its permits put it on; its volumes, with limit
                      and mute; for a device, whether the hub mutes it, and
                      why: its own row's mute, or no grant
        PipeWire      for each node that carries the row in this account's
                      PipeWire, Sound·Inspect's lines: ids, names, state,
                      volume and mute as the node and its route have them,
                      whether it can be muted, and its links
        awareness     what the routers report of it
      """
      import Sound·Inspect as Inspect
      sound = getattr(self ,"sound" ,None) or {"list__bus": [] ,"login": "" ,"list__row": []}
      is__hub = self.window_account.name == sound.get("login")
      kind = row["kind"]
      line = [f"{text}  ({'device' if kind == 'device' else 'bus' if kind == 'bus' else 'account'})"
              ,f"as of UTC {time.strftime('%Y-%m-%d %H:%M:%S' ,time.gmtime())}; Account-Tree {Version.VERSION};"
               f" window under {self.window_account.name}"]
      if kind == "device":
        line.append(f"node name: {row['name']}")
        if row.get("description__device"): line.append(f"PipeWire's description: {row['description__device']}")
        line.append("on this system: " + ("yes" if row.get("is__present") else "no; its settings are kept"))
      elif kind == "account":
        line.append(f"account: {row['name']}")
      line += ["" ,"patch panel"]
      if kind == "bus":
        bus = next((b for b in sound["list__bus"] if b["number"] == row["name"]) ,None)
        if bus is not None:
          line.append(f"  {'disabled' if bus['is__off'] else 'enabled'}")
          line.append(f"  broadcast strength: {bus['volume__percent']}%, limit {bus['limit__percent']}%"
                      + (", muted" if bus["is__mute"] else ""))
          line.append(f"  input weight: {bus['weight__percent']}%, limit {bus['weight_limit__percent']}%"
                      + (", muted" if bus["is__weight_mute"] else ""))
          line.append(f"  gather end: {', '.join(bus['list__gather']) or 'nothing'}")
          line.append(f"  broadcast end: {', '.join(bus['list__broadcast']) or 'nothing'}")
        names = [f"Account-Tree.bus.{row['name']}" ,f"Account-Tree.bus.{row['name']}.weight"]
      else:
        marks = {m["permit"]: m["mark"] for m in row.get("list__mark") or []}
        for e in ("gather" ,"broadcast"):
          grant = marks.get(f"grant.{e}" ,"none")
          if grant == "none": continue
          on = [p.partition(".")[0] for p ,m in sorted(marks.items())
                if p.endswith(f".{e}") and not p.startswith("grant.") and m in ("full" ,"gray")]
          line.append(f"  {e} ends: grant {SWITCH__SYMBOL.get(grant ,grant)}; on "
                      + (("bus " + ", ".join(on)) if on else "no bus"))
        if kind == "device":
          is__source = marks.get("grant.gather" ,"none") != "none"
          what = "broadcast strength" if is__source else "input weight"
          line.append(f"  {what}: {row['volume__percent']}%, limit {row['limit__percent']}%"
                      + (", muted" if row["is__mute"] else ""))
          grant = marks.get(f"grant.{'gather' if is__source else 'broadcast'}" ,"blank")
          if grant != "full":
            line.append("  so the hub mutes the device: its row has no grant in force")
          elif row["is__mute"]:
            line.append(f"  so the hub mutes the device: its {what} row is muted")
          else:
            line.append(f"  so the hub sets the device to {min(row['volume__percent'] ,row['limit__percent'])}%, not muted")
          names = [row["name"]]
        else:
          line.append(f"  broadcast strength: {row['volume__percent']}%, limit {row['limit__percent']}%"
                      + (", muted" if row["is__mute"] else ""))
          line.append(f"  input weight: {row['weight__percent']}%, limit {row['weight_limit__percent']}%"
                      + (", muted" if row["is__weight_mute"] else ""))
          if row["name"] == self.window_account.name:
            names = ["Account-Tree.gasket.gather" ,"Account-Tree.gasket.broadcast"] + (
              ["Account-Tree.gasket.broadcast.weight"] if is__hub else [])
          elif is__hub:
            names = [f"Account-Tree.gather.{row['name']}" ,f"Account-Tree.broadcast.{row['name']}"]
          else:
            names = []
      line += ["" ,f"in the PipeWire of {self.window_account.name}" + (", the hub" if is__hub else "")]
      if not names:
        line.append("  its nodes are in the hub's PipeWire; the login account's window shows them")
      list__object = Inspect.list__object()
      for name in names:
        # a bus's weight node is made only while another bus feeds it
        if name.endswith(".weight") and not isinstance(list__object ,str) and Inspect.node__by_name(list__object ,name) is None:
          continue
        line.append(f"  {name}")
        line += [f"    {l}" for l in Inspect.list__fact(list__object ,name)]
      line += ["" ,"awareness"]
      list__health = self.sound__health()
      if list__health is None:
        line.append("  the routers' reports could not be read")
      else:
        found = False
        keys = [k for k in (text ,row.get("description") ,str(row["name"]) if kind != "bus" else f"bus {row['name']}") if k]
        for h in list__health:
          is__own = kind == "account" and h["account"] == row["name"]
          if is__own:
            found = True
            line.append(f"  {AccountTree.short_name(h['account'])}: {h['state']}, router {h['version'] or '-'}")
          for group in ("list__problem" ,"list__warning" ,"list__note"):
            for t in h.get(group) or []:
              if is__own or any(k in t for k in keys):
                found = True
                line.append(f"  {group.partition('__')[2]}: {t}")
        if not found:
          line.append("  nothing reported of it")
      return "\n".join(line)

    def sound__level(self ,sound ,is__login ,side):
      """
      With side weight, the input weights panel: a row for each signal
      consumer, the rows of the consumers' matrix in its order: the window
      account, each sink device, each child account, each bus's gather end.
      With side strength, the broadcast strength panel: a row for each
      signal producer, the rows of the producers' matrix: the window
      account, each source device, each child account, each bus's broadcast
      end. The connections are the matrices; the weights scale what each
      consumer takes in, and the strengths what each producer puts out, as
      the weights and the neurons' strengths of a neural network.

      Each row has mute; reset, to 100 percent, as produced or as heard, and
      the limit at the safe setting, 100 percent; the limit; the volume,
      which does not pass the limit, the part of its slider above 100
      percent, louder, shown red; and a VU bar for the signal's magnitude,
      not built yet. A change is sent a moment after the slider stops, so
      dragging does not send each step. The volume heard follows the slider
      cubically, as the desktop's do. A limit that softens peaks rather than
      cutting them is for a later day; for now it is the volume's ceiling.

      Where each is set: an account's strength on what its programs produce
      as it reaches the hub, its weight on what they hear from it; a
      device's on the device, as the desktop sets it, a source's being its
      strength and a sink's its weight; a bus's strength on its broadcast
      end, its weight on what other buses give its gather end.
      """
      is__weight = side == "weight"
      end ,kind__device = ("broadcast" ,"sink") if is__weight else ("gather" ,"source")
      grid = Gtk.Grid(column_spacing=PAD*2 ,row_spacing=2)
      for column ,text in enumerate(("signal consumer" if is__weight else "signal producer" ,"" ,"" ,"limit"
                                     ,"weight" if is__weight else "strength" ,"VU")):
        head = self.label(f"<b>{text}</b>" ,markup=True ,wrap=False)
        if column == 0: head.set_xalign(1)
        grid.attach(head ,column ,0 ,1 ,1)
      def level(r):
        "the row's weight or strength, as volume__row reads it"
        if not is__weight: return r
        return {"volume__percent": r["weight__percent"] ,"limit__percent": r["weight_limit__percent"]
                ,"is__mute": r["is__weight_mute"]}
      set__account = self.sound__account_weight_set if is__weight else self.sound__account_volume_set
      set__bus = self.sound__bus_weight_set if is__weight else self.sound__volume_set
      own = sound["list__row"][0]
      list__row = [(own["name"] ,level(own) ,True ,lambda v ,l ,m ,n=own["name"]: set__account(n ,v ,l ,m))]
      for r in sound["list__row"][1:]:
        if r["kind"] == "device" and any(m["permit"] == f"grant.{end}" and m["mark"] != "none" for m in r["list__mark"]):
          list__row.append((r["description"] ,level(r) ,is__login and r["is__present"]
                            ,lambda v ,l ,m ,n=r["name"]: self.sound__device_volume_set(n ,v ,l ,m)))
      for r in sound["list__row"][1:]:
        if r["kind"] == "account":
          list__row.append((name__relative(r["name"] ,self.window_account.name) ,level(r) ,True
                            ,lambda v ,l ,m ,n=r["name"]: set__account(n ,v ,l ,m)))
      for bus in sound["list__bus"]:
        list__row.append((f"bus {bus['number']} {'gather' if is__weight else 'broadcast'}" ,level(bus)
                          ,is__login and not bus["is__off"] ,lambda v ,l ,m ,n=bus["number"]: set__bus(n ,v ,l ,m)))
      for i ,(text ,value ,is__able ,send__to) in enumerate(list__row ,1):
        self.volume__row(grid ,i ,text ,value ,is__able ,send__to ,is__weight)
      return grid

    def volume__row(self ,grid ,i ,text ,producer ,is__able ,send__to ,is__weight=False):
      "one row of the input weights or broadcast strength panel; send__to(volume ,limit ,is__mute) records a change"
      name = self.label(text ,wrap=False ,dim=not is__able)
      name.set_xalign(1)
      grid.attach(name ,0 ,i ,1 ,1)
      as_ = "as heard" if is__weight else "as produced"
      mute = Gtk.ToggleButton(label="mute" ,active=producer["is__mute"] ,valign=Gtk.Align.CENTER)
      reset = Gtk.Button(label="reset" ,valign=Gtk.Align.CENTER)
      reset.set_tooltip_text(f"the volume {as_}, 100%, and the limit at the safe setting, 100%")
      limit = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL ,0 ,200 ,1)
      volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL ,0 ,200 ,1)
      for scale ,value in ((limit ,producer["limit__percent"]) ,(volume ,producer["volume__percent"])):
        scale.set_value(value)
        scale.set_size_request(180 ,-1)
        scale.set_draw_value(True)
        scale.set_value_pos(Gtk.PositionType.RIGHT)
        scale.add_mark(100 ,Gtk.PositionType.BOTTOM ,None)
        scale.set_valign(Gtk.Align.CENTER)
        scale.add_css_class("account-tree-compact")
      for button in (mute ,reset):
        button.add_css_class("account-tree-compact")
      volume.add_css_class("account-tree-volume")
      limit.set_tooltip_text("the limit: the volume does not pass it; a limit that softens peaks is not built yet")
      volume.set_tooltip_text(f"the {'weight' if is__weight else 'strength'}, in percent of the signal {as_};"
                              f" above 100, red, it is louder than {'heard' if is__weight else 'produced'}")
      meter = Gtk.LevelBar(min_value=0 ,max_value=1 ,value=0 ,valign=Gtk.Align.CENTER)
      meter.add_css_class("account-tree-compact")
      meter.set_size_request(120 ,-1)
      meter.set_sensitive(False)
      meter.set_tooltip_text("the signal's magnitude: not built yet")
      for w in (mute ,reset ,limit ,volume):
        w.set_sensitive(is__able)
      state = {"timer": None}
      def send():
        state["timer"] = None
        send__to(int(volume.get_value()) ,int(limit.get_value()) ,mute.get_active())
        return False
      def later():
        if state["timer"] is not None:
          GLib.source_remove(state["timer"])
        state["timer"] = GLib.timeout_add(500 ,send)
      def volume_changed(scale):
        if scale.get_value() > limit.get_value():
          scale.set_value(limit.get_value())
        later()
      def limit_changed(scale):
        if volume.get_value() > scale.get_value():
          volume.set_value(scale.get_value())
        later()
      def reset_clicked(_):
        limit.set_value(100)
        volume.set_value(100)
        later()
      volume.connect("value-changed" ,volume_changed)
      limit.connect("value-changed" ,limit_changed)
      def mute__show():
        """
        A pushed mute button reads muted, filled red; the row's name and its
        volume dimmed with it, so a muted row is seen at a glance
        """
        is__mute = mute.get_active()
        mute.set_label("muted" if is__mute else "mute")
        (mute.add_css_class if is__mute else mute.remove_css_class)("account-tree-muted")
        mute.set_tooltip_text(f"{'muted: nothing passes; click to unmute' if is__mute else 'not muted; click to mute'}")
        for w in (name ,volume):
          (w.add_css_class if is__mute or not is__able else w.remove_css_class)("dim-label")
      mute__show()
      mute.connect("toggled" ,lambda b: (mute__show() ,send()))
      reset.connect("clicked" ,reset_clicked)
      for column ,w in enumerate((mute ,reset ,limit ,volume ,meter) ,1):
        grid.attach(w ,column ,i ,1 ,1)

    def sound__link_toggle(self ,key ,is__issue):
      number__from ,number__to = key
      what = f"{'link' if is__issue else 'unlink'} bus {number__from} broadcast to bus {number__to} gather"
      self.request(what ,composer.sound_bus_link ,number__from ,number__to ,is__issue)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__permit_set(self ,row ,permit ,is__issue):
      "issue or revoke a permit or a grant switch of an account's row, or set a device row"
      name = row["name"]
      title = row["description"] if row["kind"] == "device" else name
      if permit.startswith("grant"):
        what = f"turn the {permit} switch of {title} {'on' if is__issue else 'off'}"
      else:
        what = f"{'issue' if is__issue else 'revoke'} the permit {permit} of {title}"
      if row["kind"] == "device":
        self.request(what ,composer.sound_device_issue ,name ,"grant" if permit.startswith("grant") else permit ,is__issue)
      else:
        self.request(what ,composer.sound_permit_issue ,name ,permit ,is__issue)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def device__name_ask(self ,row ,widget):
      """
      A small popover beside widget to name a device row: an entry holding
      its name now; Enter or name records it; device's own goes back to the
      description its device gives.
      """
      popover = Gtk.Popover()
      box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL ,spacing=PAD)
      entry = Gtk.Entry(text=row["description"] ,width_chars=24)
      entry.set_tooltip_text(f"its device's description: {row['description__device']}")
      button__name = Gtk.Button(label="name")
      button__own = Gtk.Button(label="device's own")
      button__own.set_tooltip_text(row["description__device"])
      def done(label):
        popover.popdown()
        GLib.idle_add(lambda: self.sound__device_name(row ,label) and False)
      entry.connect("activate" ,lambda e: done(e.get_text().strip()))
      button__name.connect("clicked" ,lambda b: done(entry.get_text().strip()))
      button__own.connect("clicked" ,lambda b: done(""))
      for w in (entry ,button__name ,button__own): box.append(w)
      popover.set_child(box)
      popover.set_parent(widget)
      popover.connect("closed" ,lambda p: GLib.idle_add(lambda: p.unparent() and False))
      popover.popup()
      entry.grab_focus()

    def sound__device_name(self ,row ,label):
      self.request(f"name the device row {row['name']}" ,composer.sound_device_label_set ,row["name"] ,label)

    def sound__device_delete(self ,row):
      self.request(f"delete the device row {row['description']}" ,composer.sound_device_delete ,row["name"])
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__bus_add(self ,after):
      self.request(f"add a bus right of bus {after}" ,composer.sound_bus_add ,after)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__bus_enable(self ,number ,is__on):
      self.request(f"{'enable' if is__on else 'disable'} bus {number}" ,composer.sound_bus_enable ,number ,is__on)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__bus_delete(self ,number):
      self.request(f"delete bus {number}" ,composer.sound_bus_remove ,number)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__bus_renumber(self):
      self.request("renumber the buses" ,composer.sound_bus_renumber)
      GLib.idle_add(lambda: self.sound__fill() and False)

    def sound__volume_set(self ,number ,volume ,limit ,is__mute):
      self.request(f"set the broadcast strength of bus {number}" ,composer.sound_bus_volume_set ,number ,volume ,limit ,is__mute)

    def sound__bus_weight_set(self ,number ,volume ,limit ,is__mute):
      self.request(f"set the input weight of bus {number}" ,composer.sound_bus_weight_set ,number ,volume ,limit ,is__mute)

    def sound__account_volume_set(self ,name ,volume ,limit ,is__mute):
      self.request(f"set the broadcast strength of {name}" ,composer.sound_account_volume_set ,name ,volume ,limit ,is__mute)

    def sound__account_weight_set(self ,name ,volume ,limit ,is__mute):
      self.request(f"set the input weight of {name}" ,composer.sound_account_weight_set ,name ,volume ,limit ,is__mute)

    def sound__device_volume_set(self ,node_name ,volume ,limit ,is__mute):
      self.request(f"set the volume of {node_name}" ,composer.sound_device_volume_set ,node_name ,volume ,limit ,is__mute)

    def sound__focus(self):
      "open the Sound window, as the Make window's sound kind asks"
      self.window__open("sound")

    # ----------------------------------------------------------------------------
    # actions

    def name__expand(self ,text):
      "an account name typed into the window, expanded as the commands expand it; None, reported, when it cannot be"
      try:
        return AccountTree.account_name__expand(self.window_account.name ,text)
      except ValueError as error:
        self.report(f"the account name {text!r}" ,[f"not done: {error}"])
        return None

    def enter(self ,child):
      name = child.name
      # When entering fails, the terminal is held open on the error until
      # Enter is pressed, rather than closing before it can be read.
      argv = terminal__argv(["/bin/sh" ,"-c" ,ENTER__SCRIPT ,"Account-Tree"
                             ,FPA__ACCOUNT_TREE ,AccountTree.account_name__specifier(name)])
      if argv is None:
        self.report(f"enter {name}" ,["not done: no terminal program found; kgx, gnome-terminal or xterm is needed"])
        return
      try:
        subprocess.Popen(argv ,stdin=subprocess.DEVNULL ,start_new_session=True)
      except OSError as error:
        self.report(f"enter {name}" ,[f"not done: {argv[0]}: {error.strerror}"]); return
      self.report(f"entered {name}" ,[f"opened {argv[0]} running Account-Tree enter"])

    def deallocate(self ,child):
      name = child.name
      def do(_):
        if self.request(f"deallocate {name}" ,composer.deallocate ,name) is not None:
          self.tree__fill()
      AskWindow(self.parent__for("account") ,f"deallocate {name}"
        ,f"Deallocating {name} ends its processes, deletes its system account, and moves its home to "
         "account-deallocated on its storage, for the administrator to remove. Type its full name to deallocate it."
        ,"deallocate" ,do ,confirm=name ,placeholder=name).present()

    def rename(self ,account):
      name = account.name
      parent ,short = AccountTree.split_name(name)
      count = len(AccountTree.list__account_below(name))
      def do(text):
        if not text or text == short: return
        if AccountTree.SEPARATOR in text:
          self.report(f"rename {name}" ,["not done: give the account's own name, without the middle dot; it keeps its parent"]); return
        if self.request(f"rename {name} to {parent}{AccountTree.SEPARATOR}{text}" ,composer.account_rename ,name ,text) is not None:
          self.tree__fill()
      with__below = "" if not count else (f" The {count} account{'' if count == 1 else 's'} below it take"
                                          f"{'s' if count == 1 else ''} the name that follows.")
      AskWindow(self.parent__for("account") ,f"rename {name}"
        ,f"The new own name of {name}, which stays below {parent}.{with__below} Programs running under"
         f" {'it' if not count else 'them'} are ended first. Files, shares, sound settings and passwords are kept."
         f" A path a program wrote into a file, as {account.home}/..., is not changed."
        ,"rename" ,do ,placeholder="name" ,text=short).present()

    def child_account__make(self ,account=None):
      "make a child of account, or of the window account, as the make resource window's child account kind asks"
      parent = (account or self.window_account).name
      def do(text):
        if not text: return
        if AccountTree.SEPARATOR in text:
          self.report(f"make a child account of {parent}" ,["not done: give the child's own name, without the middle dot"]); return
        name = parent + AccountTree.SEPARATOR + text
        if self.request(f"make {name}" ,composer.make_child_account ,name) is not None:
          self.tree__fill()
      AskWindow(self.parent__for("account") ,f"make a child account of {parent}"
        ,f"The new account's own name; it is made as {parent}·<name>." ,"make" ,do ,placeholder="name").present()

    def share__with(self ,text):
      member = self.name__expand(text) if text else None
      if member is None: return
      name = self.share__account.name
      self.request(f"share {name} with {member}" ,composer.share_with ,name ,[member])
      self.share__fill()

    def share__remove(self ,member):
      name = self.share__account.name
      self.request(f"end the share of {name} with {member}" ,composer.share_remove ,name ,[member])
      self.share__fill()

    def open_make(self ,group):
      MakeWindow(self.parent__for("make") ,group ,self).present()

    def command__run(self ,child ,command):
      "ask the request gate to run command, which settings gives, in the child"
      self.request(f"run {command} in {child.name}" ,composer.command_run ,child.name ,command)

    def window_of__open(self ,child):
      "ask the request gate to start the child's window under the child"
      self.request(f"open the window of {child.name}" ,composer.window_open ,child.name)

  return ResourceWindow


def escape(text):
  return text.replace("&" ,"&amp;").replace("<" ,"&lt;").replace(">" ,"&gt;")


def run(window_account):
  """
  Draw the window of window_account, the account this program runs under; the
  window acts with its authority.
  """
  import sys
  try:
    Gtk ,Gio ,GLib = load_gtk()
  except (ImportError ,ValueError) as error:
    print(GTK__MISSING.format(python=sys.executable ,error=error) ,file=sys.stderr ,end="")
    return 1

  ResourceWindow = build_window_class(Gtk ,GLib)
  install_css(Gtk)
  application = Gtk.Application(application_id=APPLICATION_ID,
    flags=Gio.ApplicationFlags.NON_UNIQUE)
  application.connect("activate",
    lambda app: ResourceWindow(app ,window_account).present())
  return application.run([])
