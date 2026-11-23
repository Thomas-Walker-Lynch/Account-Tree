# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer·Journal - what a transfer's reader sends its writer, and how the
writer checks it and plays it.

A transfer copies files from a source account to a target account. The
reader runs under the source account and reads the files; the writer runs
under the target account and makes them; Transfer.py starts both and joins
them with a Unix socket pair. What passes between them is a Man-In-Grey
journal in the Transfer language, defined here, sent in batches: each
journal describes up to BATCH__FILE files, and the files themselves travel
beside it as open descriptors, SCM_RIGHTS, never as bytes in the journal.

  directory(path ,mode ,time)         make a directory
  file(path ,mode ,time ,size ,index) make a file with the contents of the
                                      descriptor at index among those sent
                                      with this journal
  link(path ,link ,time)              make a symbolic link holding link
  fifo(path ,mode ,time)              make a named pipe
  other(path ,kind)                   a socket or a device file, which is
                                      not made; reported

A path is relative to the stage, the directory the writer fills, and its
first part is one of the items the person named. time is the modification
time in nanoseconds; size and time are as the reader found them when it
opened the file, so the writer can tell a file changed while it was copied.

The reader is ours, walks the source without following a link, and runs in
a process the source account cannot attach to (Transfer.py). The writer
checks each journal anyway before playing it, as a guard does, because the
stream comes from the side the target is not to trust. The checks:

  - the journal is well formed against the Transfer language;
  - every path is relative, without an empty part, '.' or '..';
  - a path of one part is an item named for the transfer; a longer one
    lies in a directory an earlier instruction made, so no path passes
    through a link or a file;
  - no path comes twice;
  - each descriptor sent is used by exactly one file;
  - a link whose text leads outside the item it is in, or is absolute, is
    refused unless the option is_outside_link is on;
  - a mode with the setuid or setgid bit is refused unless is_setuid is on.

A batch that fails a check refuses the transfer whole: nothing of it reaches
the target, as everything is written to the stage first. The writer plays
into the stage from a mount namespace in which every mount but the stage is
read-only (Kernel.mount__writable_only), so no path in a journal, nor a link
made under the stage by any process, can lead a write elsewhere.
"""

import os ,posixpath ,socket ,stat ,struct

import Journal
import Language
import Guard·WellFormed as WellFormed
import Journal·Interface

NAME = "Transfer"

DEFINITION = {
  "list__type": [
    ["path" ,"text"]
    ,["mode" ,"integer"]
    ,["time" ,"integer"]
    ,["size" ,"integer"]
    ,["index" ,"integer"]
    ,["link" ,"text"]
    ,["kind" ,"text"]
  ]
  ,"list__format": [
    ["format__directory" ,["in" ,"path"] ,["in" ,"mode"] ,["in" ,"time"]]
    ,["format__file" ,["in" ,"path"] ,["in" ,"mode"] ,["in" ,"time"] ,["in" ,"size"] ,["in" ,"index"]]
    ,["format__link" ,["in" ,"path"] ,["in" ,"link"] ,["in" ,"time"]]
    ,["format__fifo" ,["in" ,"path"] ,["in" ,"mode"] ,["in" ,"time"]]
    ,["format__other" ,["in" ,"path"] ,["in" ,"kind"]]
  ]
  ,"list__result": []
  ,"map__instruction": {
    "directory": "format__directory"
    ,"file": "format__file"
    ,"link": "format__link"
    ,"fifo": "format__fifo"
    ,"other": "format__other"
  }
}

BATCH__FILE = 250            # descriptors in one message; the kernel takes at most 253
BATCH__INSTRUCTION = 4000
PATH__MAX = 4096
MODE__SETID = stat.S_ISUID | stat.S_ISGID

# a message on the socket: its kind, J a journal or E the end, the length of
# what follows, and the number of descriptors sent with it
HEADER = struct.Struct("!cII")

_definition = None

def definition():
  global _definition
  if _definition is None:
    _definition = Language.Definition(NAME ,DEFINITION)
  return _definition


class TransferError(Exception):
  """A transfer cannot be carried out."""


# --------------------------------------------------------------------------------
# the socket

def message__send(sock ,kind ,body=b"" ,list__fd=()):
  "send one message: its header, with the descriptors, then its body"
  socket.send_fds(sock ,[HEADER.pack(kind ,len(body) ,len(list__fd))] ,list(list__fd))
  if body:
    sock.sendall(body)

def exactly(sock ,length):
  data = b""
  while len(data) < length:
    part = sock.recv(length - len(data))
    if not part:
      raise TransferError("the reader's stream ended partway through a message")
    data += part
  return data

def message__receive(sock):
  "(kind ,body ,list__fd) of the next message"
  data ,list__fd ,_ ,_ = socket.recv_fds(sock ,HEADER.size ,BATCH__FILE + 3)
  if not data:
    raise TransferError("the reader's stream ended without its end message")
  if len(data) < HEADER.size:
    data += exactly(sock ,HEADER.size - len(data))
  kind ,length ,count_of__fd = HEADER.unpack(data)
  if len(list__fd) != count_of__fd:
    for fd in list__fd: os.close(fd)
    raise TransferError(f"a message announced {count_of__fd} descriptors and carried {len(list__fd)}")
  if length > 64 * 1024 * 1024:
    for fd in list__fd: os.close(fd)
    raise TransferError("a message is longer than any journal of a batch")
  return kind ,exactly(sock ,length) if length else b"" ,list__fd


# --------------------------------------------------------------------------------
# the reader, under the source account

def kind__of(mode):
  if stat.S_ISDIR(mode): return "directory"
  if stat.S_ISREG(mode): return "file"
  if stat.S_ISLNK(mode): return "link"
  if stat.S_ISFIFO(mode): return "fifo"
  if stat.S_ISSOCK(mode): return "socket"
  if stat.S_ISCHR(mode): return "character device"
  if stat.S_ISBLK(mode): return "block device"
  return "unknown"


class Reader:
  """
  Walks the items named, under the source account, and sends the journals.
  Each item is given as its parent directory's path, which is opened as any
  path is, and its name, which is not followed: a link named is sent as a
  link. Nothing below an item is followed either: a directory is opened with
  O_NOFOLLOW, its entries are looked at with lstat, and a file is opened
  with O_NOFOLLOW and checked again with fstat, so a link swapped in
  between is caught. What it read is kept in list__read, (path ,kind ,device
  ,inode), for a move to delete only what was read; what it could not read,
  in list__problem.
  """

  def __init__(self ,sock):
    self.sock = sock
    self.list__read = []
    self.list__problem = []
    self._start()

  def _start(self):
    self.journal = Journal·Interface.JournalComposed(definition())
    self.interface = Journal·Interface.JournalInterface(self.journal)
    self.list__fd = []

  def _flush(self):
    if not self.journal.list__instruction:
      return
    try:
      message__send(self.sock ,b"J" ,self.journal.encode() ,self.list__fd)
    finally:
      for fd in self.list__fd: os.close(fd)
    self._start()

  def _place(self ,operation ,*argument):
    getattr(self.interface ,operation)(*argument)
    if len(self.list__fd) >= BATCH__FILE or len(self.journal.list__instruction) >= BATCH__INSTRUCTION:
      self._flush()

  def read(self ,list__item):
    "list__item: (parent directory path ,name) for each item named"
    for dirpa__parent ,name in list__item:
      try:
        fd__parent = os.open(dirpa__parent ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
      except OSError as error:
        self.list__problem.append(f"{dirpa__parent}: {error.strerror}"); continue
      try:
        self._entry(fd__parent ,name ,name)
      finally:
        os.close(fd__parent)
    self._flush()
    message__send(self.sock ,b"E")

  def _entry(self ,fd__dir ,name ,path):
    try:
      st = os.stat(name ,dir_fd=fd__dir ,follow_symlinks=False)
    except OSError as error:
      self.list__problem.append(f"{path}: {error.strerror}"); return
    kind = kind__of(st.st_mode)
    mode = stat.S_IMODE(st.st_mode)
    if kind == "directory":
      try:
        fd = os.open(name ,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC ,dir_fd=fd__dir)
      except OSError as error:
        self.list__problem.append(f"{path}: {error.strerror}"); return
      try:
        self._place("directory" ,path ,mode ,st.st_mtime_ns)
        self.list__read.append([path ,kind ,st.st_dev ,st.st_ino])
        for entry in sorted(os.listdir(fd)):
          self._entry(fd ,entry ,f"{path}/{entry}")
      finally:
        os.close(fd)
    elif kind == "file":
      try:
        fd = os.open(name ,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC ,dir_fd=fd__dir)
      except OSError as error:
        self.list__problem.append(f"{path}: {error.strerror}"); return
      st = os.fstat(fd)
      if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        self.list__problem.append(f"{path}: changed from a file to a {kind__of(st.st_mode)} while it was read"); return
      self.list__fd.append(fd)
      self._place("file" ,path ,stat.S_IMODE(st.st_mode) ,st.st_mtime_ns ,st.st_size ,len(self.list__fd) - 1)
      self.list__read.append([path ,kind ,st.st_dev ,st.st_ino])
    elif kind == "link":
      try:
        text = os.readlink(name ,dir_fd=fd__dir)
      except OSError as error:
        self.list__problem.append(f"{path}: {error.strerror}"); return
      self._place("link" ,path ,text ,st.st_mtime_ns)
      self.list__read.append([path ,kind ,st.st_dev ,st.st_ino])
    elif kind == "fifo":
      self._place("fifo" ,path ,mode ,st.st_mtime_ns)
      self.list__read.append([path ,kind ,st.st_dev ,st.st_ino])
    else:
      self._place("other" ,path ,kind)


# --------------------------------------------------------------------------------
# the guard, in the writer

def is__outside(path ,text):
  """
  Whether the link at path, holding text, leads outside the item it is in:
  an absolute link does, and a relative one whose text, read from the link's
  directory, climbs above the item's top.
  """
  if text.startswith("/"):
    return True
  top = path.split("/" ,1)[0]
  resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path) ,text))
  return resolved == ".." or resolved.startswith("../") or resolved.split("/" ,1)[0] != top

def path__problem(path):
  if type(path) is not str or not path:
    return "a path is not empty"
  if len(path) > PATH__MAX:
    return f"a path is at most {PATH__MAX} characters"
  if "\0" in path or Journal.has__control(path):
    return f"{Journal.clean(path)} holds a control character"
  if path.startswith("/"):
    return f"{Journal.clean(path)} is absolute"
  for part in path.split("/"):
    if part in ("" ,"." ,".."):
      return f"{Journal.clean(path)} has an empty part, '.' or '..'"
  return None


class Guard:
  """
  The checks on each journal, with what earlier journals of the transfer
  made: the directories, so a path's parent can be checked, and the paths,
  so none comes twice.
  """

  def __init__(self ,set__top ,option):
    self.set__top = set(set__top)
    self.option = option
    self.set__directory = set()
    self.set__path = set()

  def check(self ,data ,count_of__fd):
    "the problems with one decoded journal; empty when it passes"
    list__problem = []
    if not WellFormed.is__well_formed_journal(data ,definition() ,lambda tag ,message: list__problem.append(message)):
      return list__problem
    list__view = WellFormed.make__list__instruction_view(data ,definition())
    set__index = set()
    for view in list__view:
      argument = [a.value for a in view.list__argument]
      path = argument[0]
      problem = path__problem(path)
      if problem:
        list__problem.append(problem); continue
      clean = Journal.clean(path)
      parent = posixpath.dirname(path)
      if not parent:
        if path not in self.set__top:
          list__problem.append(f"{clean} is not an item named for the transfer")
      elif parent not in self.set__directory:
        list__problem.append(f"{clean} is not in a directory the journal made")
      if path in self.set__path:
        list__problem.append(f"{clean} comes twice")
      self.set__path.add(path)
      if view.operation == "directory":
        self.set__directory.add(path)
      if view.operation == "link" and argument[2] < 0:
        list__problem.append(f"{clean}: a time before 1970")
      if view.operation in ("directory" ,"file" ,"fifo"):
        mode ,time = argument[1] ,argument[2]
        if not 0 <= mode <= 0o7777:
          list__problem.append(f"{clean}: the mode {mode} is not a permission mode")
        elif mode & MODE__SETID and not self.option["is__setuid"]:
          list__problem.append(f"{clean} has the setuid or setgid bit; the option to keep them is off")
        if time < 0:
          list__problem.append(f"{clean}: a time before 1970")
      if view.operation == "file":
        size ,index = argument[3] ,argument[4]
        if size < 0:
          list__problem.append(f"{clean}: a negative size")
        if not 0 <= index < count_of__fd or index in set__index:
          list__problem.append(f"{clean}: the descriptor {index} is not one sent, or is used twice")
        set__index.add(index)
      if view.operation == "link":
        text = argument[1]
        if type(text) is not str or not text or "\0" in text or len(text) > PATH__MAX:
          list__problem.append(f"{clean}: the link's text is empty, too long, or holds NUL")
        elif is__outside(path ,text) and not self.option["is__outside_link"]:
          list__problem.append(f"{clean} is a link to {Journal.clean(text)}, outside what is copied;"
                               " the option to copy such links is off")
    if len(set__index) != count_of__fd:
      list__problem.append(f"{count_of__fd} descriptors were sent and {len(set__index)} used")
    return list__problem


# --------------------------------------------------------------------------------
# the writer, under the target account, in the namespace

def copy__fd(fd__from ,fd__to):
  "copy every byte of fd__from, from its start, to fd__to"
  offset = 0
  while True:
    try:
      count = os.copy_file_range(fd__from ,fd__to ,1 << 24 ,offset)
    except OSError:
      count = None
    if count is None:
      break
    if count == 0:
      return
    offset += count
  # copy_file_range is refused across some file systems; read and write then
  os.lseek(fd__from ,offset ,os.SEEK_SET)
  while True:
    data = os.read(fd__from ,1 << 20)
    if not data:
      return
    view = memoryview(data)
    while view:
      view = view[os.write(fd__to ,view):]


class Writer:
  """
  Receives the journals, checks each with Guard, and plays it into the stage,
  given as an open directory. Reports, as a dictionary: is__refused,
  list__problem, list__written (path ,kind), list__changed, the files whose
  size or time differed after the copy from the reader's, and list__skipped
  (path ,kind), the sockets and devices not made.
  """

  def __init__(self ,sock ,fd__stage ,set__top ,option):
    self.sock = sock
    self.fd__stage = fd__stage
    self.option = option
    self.guard = Guard(set__top ,option)
    self.list__directory = []          # (path ,mode ,time), set once their contents are made
    self.report = {"is__refused": False ,"list__problem": [] ,"list__written": [] ,"list__changed": [] ,"list__skipped": []}

  def run(self):
    while True:
      kind ,body ,list__fd = message__receive(self.sock)
      try:
        if kind == b"E":
          break
        if kind != b"J":
          raise TransferError(f"a message of the unknown kind {kind!r}")
        try:
          data = Journal.decode(body)
        except Journal.JournalError as error:
          raise TransferError(f"a journal: {error}")
        list__problem = self.guard.check(data ,len(list__fd))
        if list__problem:
          self.report["is__refused"] = True
          self.report["list__problem"] += list__problem
          return self.report
        for view in WellFormed.make__list__instruction_view(data ,definition()):
          self.play(view.operation ,[a.value for a in view.list__argument] ,list__fd)
      finally:
        for fd in list__fd: os.close(fd)
    # a directory's mode and time are set after its contents, deepest first:
    # making an entry changes a directory's time, and a mode without write
    # permission would refuse the entries
    for path ,mode ,time in reversed(self.list__directory):
      os.chmod(path ,mode & ~(0 if self.option["is__setuid"] else MODE__SETID) ,dir_fd=self.fd__stage)
      os.utime(path ,ns=(time ,time) ,dir_fd=self.fd__stage ,follow_symlinks=False)
    return self.report

  def mode__kept(self ,mode):
    return mode if self.option["is__setuid"] else mode & ~MODE__SETID

  def play(self ,operation ,argument ,list__fd):
    path = argument[0]
    fd__stage = self.fd__stage
    if operation == "directory":
      os.mkdir(path ,0o700 ,dir_fd=fd__stage)
      self.list__directory.append((path ,argument[1] ,argument[2]))
    elif operation == "file":
      mode ,time ,size ,index = argument[1:]
      fd__from = list__fd[index]
      fd__to = os.open(path ,os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC ,0o600 ,dir_fd=fd__stage)
      try:
        copy__fd(fd__from ,fd__to)
        os.fchmod(fd__to ,self.mode__kept(mode))
        os.utime(fd__to ,ns=(time ,time))
      finally:
        os.close(fd__to)
      st = os.fstat(fd__from)
      if st.st_size != size or st.st_mtime_ns != time:
        self.report["list__changed"].append(path)
    elif operation == "link":
      os.symlink(argument[1] ,path ,dir_fd=fd__stage)
      os.utime(path ,ns=(argument[2] ,argument[2]) ,dir_fd=fd__stage ,follow_symlinks=False)
    elif operation == "fifo":
      os.mkfifo(path ,0o600 ,dir_fd=fd__stage)
      os.chmod(path ,self.mode__kept(argument[1]) ,dir_fd=fd__stage)
      os.utime(path ,ns=(argument[2] ,argument[2]) ,dir_fd=fd__stage ,follow_symlinks=False)
    elif operation == "other":
      self.report["list__skipped"].append([path ,argument[1]])
      return
    self.report["list__written"].append([path ,operation])
