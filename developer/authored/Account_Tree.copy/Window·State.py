# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Window·State - what the resource window keeps between one opening and the next

The window keeps a small SQLite database in the top of its account's home,
the part of the home that belongs to the system and the programs, beside
the dot files, as Account-Tree_window.sqlite3. The window runs under its
account, so the account owns the file. It holds:

  request        each request the window made: when, and what was asked
  request_line   the lines of the interpreter's report of a request, or why
                 it was refused
  window_size    the size each of the window's windows had when it closed
  window_open    the windows that were open beside the main one when the
                 main one closed; they open again with it
  file_pane      the account and directory each panel of the files window
                 showed: side 0 the source, 1 the destination
  transfer_option
                 the choices of the files window: what to do with an item
                 that exists, and merge's choice. It replaces file_option,
                 whose three check boxes went with the transfer Eanpi
                 replaced; that table is dropped
  setting_command
                 the program a files window opens with, under the account of
                 the panel: name open, for a file, and name browse, for a
                 directory; the path is added after the command. None kept
                 is xdg-open
  setting_shift_click
                 the command the account window's run button runs in an
                 account, empty for none. Named for what gave it before pass
                 74, a click with Shift held on a child account's button,
                 which ran it, for kind command, or opened a terminal, for
                 kind terminal; the command given then is kept, and kind is
                 read no more

A database that cannot be opened, as on a home not mounted, leaves the
window without its memory and nothing else: is__open says so, and every
function does nothing.
"""

import os ,sqlite3 ,time

FILEN__STATE = "Account-Tree_window.sqlite3"
SCHEMA_VERSION = 1
# the requests kept; older ones are deleted as new ones are added
REQUEST__KEPT = 2000

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS request(
  id INTEGER PRIMARY KEY,
  time TEXT NOT NULL,
  what TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS request_line(
  request_id INTEGER NOT NULL REFERENCES request(id) ON DELETE CASCADE,
  number INTEGER NOT NULL,
  line TEXT NOT NULL,
  PRIMARY KEY(request_id ,number));
CREATE TABLE IF NOT EXISTS window_size(
  window TEXT PRIMARY KEY,
  width INTEGER NOT NULL,
  height INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS window_open(
  window TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS file_pane(
  side INTEGER PRIMARY KEY,
  account TEXT NOT NULL,
  path TEXT NOT NULL);
DROP TABLE IF EXISTS file_option;
CREATE TABLE IF NOT EXISTS transfer_option(
  id INTEGER PRIMARY KEY CHECK (id = 1),
  exist TEXT NOT NULL,
  merge TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS setting_command(
  name TEXT PRIMARY KEY CHECK (name IN ('open' ,'browse')),
  command TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS setting_shift_click(
  id INTEGER PRIMARY KEY CHECK (id = 1),
  kind TEXT NOT NULL CHECK (kind IN ('terminal' ,'command')),
  command TEXT NOT NULL);
"""

def now():
  return time.strftime("%Y-%m-%dT%H:%M:%SZ" ,time.gmtime())


# what a files window opens a file or a directory with when Settings gives nothing
COMMAND__DEFAULT = "xdg-open"

class WindowState:

  def __init__(self ,dirpa__home):
    self.fpa = os.path.join(dirpa__home ,FILEN__STATE)
    self.connection = None
    self.problem = None
    try:
      # made readable by the account alone: it holds what the account asked for;
      # SQLite gives its journal the same mode
      fd = os.open(self.fpa ,os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW ,0o600)
      try:
        os.fchmod(fd ,0o600)
      finally:
        os.close(fd)
      connection = sqlite3.connect(self.fpa ,timeout=2)
      connection.execute("PRAGMA foreign_keys = ON")
      connection.executescript(SCHEMA)
      row = connection.execute("SELECT version FROM schema_version").fetchone()
      if row is None:
        connection.execute("INSERT INTO schema_version(version) VALUES (?)" ,(SCHEMA_VERSION,))
        connection.commit()
      elif row[0] != SCHEMA_VERSION:
        raise sqlite3.DatabaseError(f"schema version {row[0]}, not {SCHEMA_VERSION}")
      self.connection = connection
    except (OSError ,sqlite3.Error) as error:
      self.problem = f"{self.fpa}: {error}"

  @property
  def is__open(self):
    return self.connection is not None

  def write(self ,statement ,*parameter):
    "run a statement that changes the database, committed at once; a failure closes the database for this window"
    if self.connection is None: return None
    try:
      cursor = self.connection.execute(statement ,parameter)
      self.connection.commit()
      return cursor
    except sqlite3.Error as error:
      self.problem = f"{self.fpa}: {error}"
      self.connection = None
      return None

  def rows(self ,statement ,*parameter):
    if self.connection is None: return []
    try:
      return self.connection.execute(statement ,parameter).fetchall()
    except sqlite3.Error as error:
      self.problem = f"{self.fpa}: {error}"
      self.connection = None
      return []

  # ------------------------------------------------------------------------------
  # requests

  def request__add(self ,what ,list__line):
    cursor = self.write("INSERT INTO request(time ,what) VALUES (? ,?)" ,now() ,what)
    if cursor is None: return
    request_id = cursor.lastrowid
    for number ,line in enumerate(list__line):
      self.write("INSERT INTO request_line(request_id ,number ,line) VALUES (? ,? ,?)" ,request_id ,number ,line)
    self.write("DELETE FROM request WHERE id <= ?" ,request_id - REQUEST__KEPT)

  def list__request(self ,count):
    "the last count requests, oldest first: (time ,what ,list__line)"
    result = []
    for request_id ,stamp ,what in reversed(self.rows("SELECT id ,time ,what FROM request ORDER BY id DESC LIMIT ?" ,count)):
      list__line = [r[0] for r in self.rows("SELECT line FROM request_line WHERE request_id = ? ORDER BY number" ,request_id)]
      result.append((stamp ,what ,list__line))
    return result

  # ------------------------------------------------------------------------------
  # windows

  def size__of(self ,window):
    "(width ,height) the window had when it last closed, or None"
    list__row = self.rows("SELECT width ,height FROM window_size WHERE window = ?" ,window)
    return tuple(list__row[0]) if list__row else None

  def size__set(self ,window ,width ,height):
    if width > 0 and height > 0:
      self.write("INSERT INTO window_size(window ,width ,height) VALUES (? ,? ,?)"
                 " ON CONFLICT(window) DO UPDATE SET width = excluded.width ,height = excluded.height" ,window ,width ,height)

  def list__open(self):
    return [r[0] for r in self.rows("SELECT window FROM window_open ORDER BY window")]

  def open__set(self ,list__window):
    self.write("DELETE FROM window_open")
    for window in list__window:
      self.write("INSERT INTO window_open(window) VALUES (?)" ,window)

  # ------------------------------------------------------------------------------
  # the files window

  def pane__of(self ,side):
    "(account ,path) the side showed, or None"
    list__row = self.rows("SELECT account ,path FROM file_pane WHERE side = ?" ,side)
    return tuple(list__row[0]) if list__row else None

  def pane__set(self ,side ,account ,path):
    self.write("INSERT INTO file_pane(side ,account ,path) VALUES (? ,? ,?)"
               " ON CONFLICT(side) DO UPDATE SET account = excluded.account ,path = excluded.path" ,side ,account ,path)

  def option__of(self):
    "{exist ,merge}, or None"
    list__row = self.rows("SELECT exist ,merge FROM transfer_option WHERE id = 1")
    if not list__row: return None
    exist ,merge = list__row[0]
    return {"exist": exist ,"merge": merge}

  def command__of(self ,name):
    "the command a files window opens with, name open or browse; xdg-open when none is kept"
    list__row = self.rows("SELECT command FROM setting_command WHERE name = ?" ,name)
    return list__row[0][0] if list__row and list__row[0][0].strip() else COMMAND__DEFAULT

  def command__set(self ,name ,command):
    self.write("INSERT INTO setting_command(name ,command) VALUES (? ,?)"
               " ON CONFLICT(name) DO UPDATE SET command = excluded.command" ,name ,command.strip())

  def run_command__of(self):
    "the command the account window's run button runs in an account; empty when none is kept"
    list__row = self.rows("SELECT command FROM setting_shift_click WHERE id = 1")
    return list__row[0][0].strip() if list__row else ""

  def run_command__set(self ,command):
    self.write("INSERT INTO setting_shift_click(id ,kind ,command) VALUES (1 ,'command' ,?)"
               " ON CONFLICT(id) DO UPDATE SET command = excluded.command" ,command.strip())

  def option__set(self ,option):
    self.write("INSERT INTO transfer_option(id ,exist ,merge) VALUES (1 ,? ,?)"
               " ON CONFLICT(id) DO UPDATE SET exist = excluded.exist ,merge = excluded.merge"
               ,option["exist"] ,option["merge"])
