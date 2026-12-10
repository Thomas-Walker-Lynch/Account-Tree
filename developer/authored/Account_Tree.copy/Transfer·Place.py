# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer·Place - moving a transfer's stage into place; for a move, deleting
at the source what was placed; and deleting items of an account.

Placement runs under the target account, once the writer has filled the
stage, a directory beside the destination's entries, on the same file
system. It works in two passes:

  plan    decides every entry under the options, against the destination as
          it is, and checks that each can be done: a directory receiving an
          entry is writable by the target account and not immutable or
          append only, and an entry replaced in a directory with the sticky
          bit is the target account's own. Nothing is changed. A conflict
          the options refuse, or an entry that cannot be done, stops the
          transfer here, with the destination untouched;
  place   carries out the plan with renameat2. A new entry goes in with
          RENAME_NOREPLACE, so one that appeared since the plan is not
          replaced: the step fails. A replaced entry trades places with the
          new one in one step, RENAME_EXCHANGE, so the old entry lands in the
          stage and is deleted with it, and a program reading it keeps
          reading it until it closes it. When a step fails, the steps done are
          undone in reverse order, and the destination is as it was.

Every step opens a directory with O_NOFOLLOW and renames entries by name,
so a link in the destination is an entry: nothing is written through one.

An entry that takes the place of one of its own kind, a file of a file, a
directory of a directory, takes that one's permission bits, not those it had
at the source: who can read and write a thing at the destination was decided
there, and a file opened to the group by a share stays open to it, and a
private one private, when its contents are replaced. A directory that
replaces a directory does so at every depth, each entry having the bits of
the one at its path, when there was one of its kind. The setuid and setgid
bits are never taken from what is replaced, as they would mark new contents
with trust given to the old. Any other entry keeps the bits it had at the
source.

The options, for an item that exists at the destination:

  refuse      the transfer stops at the plan
  replace     the new item takes its place
  rename      the new item is placed as <name> (1), or the next free number
  merge       two directories are overlaid: each entry of the new one is
              placed when the old has none of its name, merged when both are
              directories, and otherwise decided by the merge option:
                update    replaced when the new entry is newer
                clobber   replaced
                skip      left as it is
                rename    placed as <name> (1)
              An item that is not a directory on both sides is decided by the
              merge option too.

placed() lists the paths of the stage whose contents reached the
destination, for a move to delete their sources. list__settled lists those
the destination held already, with nothing to place: a directory merged into
one there, and a link there with the same text. A move deletes such a link
at the source, and such a directory once it is empty.

item__delete deletes items of an account, under the account, for the request
file_delete; it has nothing to do with a stage.
"""

import errno ,os ,posixpath ,stat

import Kernel
from Kernel import KernelError, RENAME_NOREPLACE, RENAME_EXCHANGE

O_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

LIST__EXIST = ("refuse" ,"replace" ,"rename" ,"merge")
LIST__MERGE = ("update" ,"clobber" ,"skip" ,"rename")


# what an entry takes from the one it replaces: the permission bits, and the
# sticky bit, but not setuid and setgid
MODE__TAKEN = 0o1777

def name__numbered(name ,number):
  "photo.png -> photo (1).png; a name without a suffix, or a dot file, takes the number at its end"
  stem ,suffix = posixpath.splitext(name)
  if not stem or not suffix:
    return f"{name} ({number})"
  return f"{stem} ({number}){suffix}"

def lstat__at(fd ,name):
  try:
    return os.stat(name ,dir_fd=fd ,follow_symlinks=False)
  except FileNotFoundError:
    return None


class Placement:
  """
  The plan and its steps. dirpa__destination is the directory the items go
  in, name__stage the stage's name in it, list__item the (stage name
  ,destination name) of each item.
  """

  def __init__(self ,dirpa__destination ,name__stage ,list__item ,option ,uid):
    self.option = option
    self.uid = uid
    self.fd__destination = os.open(dirpa__destination ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    self.fd__stage = os.open(name__stage ,O_DIRECTORY ,dir_fd=self.fd__destination)
    self.list__item = list__item
    self.list__step = []          # (action ,stage path ,destination path)
    self.list__problem = []       # stops the transfer at the plan
    self.list__note = []          # (tag ,path ,reason) reported
    self.list__settled = []       # stage paths with nothing to place: merged directories, links already there
    self.set__receiving = set()   # destination directories an entry goes in, "" for the destination
    self.map__mode__replaced = {} # destination path -> the mode of a directory replaced there, when it was changed

  def close(self):
    os.close(self.fd__stage)
    os.close(self.fd__destination)

  def open__dir(self ,fd__base ,path):
    "a directory below fd__base, every part opened without following a link"
    fd = os.dup(fd__base)
    for part in [p for p in path.split("/") if p]:
      try:
        fd__next = os.open(part ,O_DIRECTORY ,dir_fd=fd)
      finally:
        os.close(fd)
      fd = fd__next
    return fd

  # ------------------------------------------------------------------------------
  # plan

  def plan(self):
    for name__stage ,name__destination in self.list__item:
      st__new = lstat__at(self.fd__stage ,name__stage)
      if st__new is None:
        continue                    # nothing of it was written
      st__old = lstat__at(self.fd__destination ,name__destination)
      if st__old is None:
        self.step("new" ,name__stage ,name__destination)
        continue
      exist = self.option["exist"]
      if exist == "refuse":
        self.list__problem.append(f"{name__destination} exists at the destination; the option is to refuse")
      elif exist == "replace":
        self.replace(name__stage ,name__destination ,st__old)
      elif exist == "rename":
        self.step("renamed" ,name__stage ,self.name__free(self.fd__destination ,"" ,name__destination))
      else:
        self.merge(name__stage ,name__destination ,st__new ,st__old)
    self.check()
    return not self.list__problem

  def step(self ,action ,path__stage ,path__destination):
    self.list__step.append((action ,path__stage ,path__destination))
    self.set__receiving.add(posixpath.dirname(path__destination))

  def replace(self ,path__stage ,path__destination ,st__old):
    self.step("replaced" ,path__stage ,path__destination)
    self.check__sticky(path__destination ,st__old)

  def name__free(self ,fd__base ,dirp ,name):
    fd = self.open__dir(fd__base ,dirp)
    try:
      number = 1
      while lstat__at(fd ,name__numbered(name ,number)) is not None:
        number += 1
      chosen = name__numbered(name ,number)
    finally:
      os.close(fd)
    # an entry planned under the same name earlier in this plan
    while any(s[2] == posixpath.join(dirp ,chosen) for s in self.list__step):
      number += 1
      chosen = name__numbered(name ,number)
    return posixpath.join(dirp ,chosen)

  def merge(self ,path__stage ,path__destination ,st__new ,st__old):
    if stat.S_ISDIR(st__new.st_mode) and stat.S_ISDIR(st__old.st_mode):
      self.list__settled.append(path__stage)
      fd__new = self.open__dir(self.fd__stage ,path__stage)
      fd__old = self.open__dir(self.fd__destination ,path__destination)
      try:
        for name in sorted(os.listdir(fd__new)):
          s__new = lstat__at(fd__new ,name)
          s__old = lstat__at(fd__old ,name)
          p__stage ,p__dest = posixpath.join(path__stage ,name) ,posixpath.join(path__destination ,name)
          if s__old is None:
            self.step("new" ,p__stage ,p__dest)
          else:
            self.merge(p__stage ,p__dest ,s__new ,s__old)
      finally:
        os.close(fd__old)
        os.close(fd__new)
      return
    if stat.S_ISLNK(st__new.st_mode) and stat.S_ISLNK(st__old.st_mode) \
       and self.readlink(self.fd__stage ,path__stage) == self.readlink(self.fd__destination ,path__destination):
      self.list__settled.append(path__stage)
      return                        # the same link: nothing to place
    how = self.option["merge"]
    if how == "skip":
      self.list__note.append(("skipped" ,path__destination ,"it exists at the destination"))
    elif how == "clobber":
      self.replace(path__stage ,path__destination ,st__old)
    elif how == "update":
      if st__new.st_mtime_ns > st__old.st_mtime_ns:
        self.replace(path__stage ,path__destination ,st__old)
      else:
        self.list__note.append(("skipped" ,path__destination ,"the destination's is as new or newer"))
    else:
      dirp ,name = posixpath.split(path__destination)
      self.step("renamed" ,path__stage ,self.name__free(self.fd__destination ,dirp ,name))

  def readlink(self ,fd__base ,path):
    dirp ,name = posixpath.split(path)
    fd = self.open__dir(fd__base ,dirp)
    try:
      return os.readlink(name ,dir_fd=fd)
    finally:
      os.close(fd)

  def check__sticky(self ,path__destination ,st__old):
    "in a directory with the sticky bit, only an entry's owner can replace it"
    dirp = posixpath.dirname(path__destination)
    fd = self.open__dir(self.fd__destination ,dirp)
    try:
      st__dir = os.fstat(fd)
    finally:
      os.close(fd)
    if st__dir.st_mode & stat.S_ISVTX and st__old.st_uid != self.uid and st__dir.st_uid != self.uid:
      self.list__problem.append(f"{path__destination} is another account's, in a directory with the sticky bit;"
                                " it cannot be replaced")

  def check(self):
    "each receiving directory writable, not immutable or append only"
    for dirp in sorted(self.set__receiving):
      try:
        fd = self.open__dir(self.fd__destination ,dirp)
      except OSError as error:
        self.list__problem.append(f"{dirp or '.'}: {error.strerror}"); continue
      try:
        flag = Kernel.flag__of(fd)
        if flag & (Kernel.FS_IMMUTABLE_FL | Kernel.FS_APPEND_FL):
          self.list__problem.append(f"{dirp or 'the destination'} is immutable or append only")
        elif not os.access(f"/proc/self/fd/{fd}" ,os.W_OK | os.X_OK):
          self.list__problem.append(f"{dirp or 'the destination'} is not writable by the target account")
      finally:
        os.close(fd)

  # ------------------------------------------------------------------------------
  # place

  def place(self):
    """
    Carry out the plan. Returns True; on a failed step, undoes the steps
    done, reports the failure in list__problem, and returns False.
    """
    list__done = []
    for action ,path__stage ,path__destination in self.list__step:
      try:
        self.rename(action ,path__stage ,path__destination)
      except (OSError ,KernelError) as error:
        self.list__problem.append(f"{path__destination}: {error}")
        for done in reversed(list__done):
          try:
            self.undo(*done)
          except (OSError ,KernelError) as undo_error:
            self.list__problem.append(f"undoing {done[2]}: {undo_error}")
        return False
      list__done.append((action ,path__stage ,path__destination))
    return True

  def mode__take(self ,fd__s ,name__s ,fd__d ,name__d):
    """
    Give the staged entry the permission bits of the destination's entry it
    is to replace, when the two are of one kind, and, for directories, each
    entry below it those of the one at its path. Done in the stage, before
    the exchange, so the entry is never at the destination with other bits. A
    directory at the destination that the target account cannot read keeps
    nothing to compare with: the entries below keep the bits they had.
    """
    st__new ,st__old = lstat__at(fd__s ,name__s) ,lstat__at(fd__d ,name__d)
    if st__new is None or st__old is None \
       or stat.S_IFMT(st__new.st_mode) != stat.S_IFMT(st__old.st_mode) or stat.S_ISLNK(st__new.st_mode):
      return
    if stat.S_ISDIR(st__new.st_mode):
      try:
        fd__old = os.open(name__d ,O_DIRECTORY ,dir_fd=fd__d)
      except PermissionError:
        fd__old = None
      if fd__old is not None:
        try:
          fd__new = os.open(name__s ,O_DIRECTORY ,dir_fd=fd__s)
          try:
            for name in os.listdir(fd__new):
              try:
                self.mode__take(fd__new ,name ,fd__old ,name)
              except PermissionError:
                break                 # the old directory cannot be searched
          finally:
            os.close(fd__new)
        finally:
          os.close(fd__old)
    mode = stat.S_IMODE(st__new.st_mode)
    taken = mode & ~MODE__TAKEN | stat.S_IMODE(st__old.st_mode) & MODE__TAKEN
    if taken != mode:
      os.chmod(name__s ,taken ,dir_fd=fd__s)

  def directory__open(self ,fd ,name):
    """
    Moving a directory to another parent rewrites its '..', for which the
    kernel needs write permission on it, so one without it is given it for
    the rename. Returns the mode to put back, None when nothing was changed.
    """
    st = lstat__at(fd ,name)
    if st is None or not stat.S_ISDIR(st.st_mode) or st.st_mode & stat.S_IWUSR or st.st_uid != os.geteuid():
      return None
    mode = stat.S_IMODE(st.st_mode)
    os.chmod(name ,mode | stat.S_IWUSR ,dir_fd=fd)
    return mode

  def rename(self ,action ,path__stage ,path__destination):
    dirp__s ,name__s = posixpath.split(path__stage)
    dirp__d ,name__d = posixpath.split(path__destination)
    fd__s = self.open__dir(self.fd__stage ,dirp__s)
    try:
      # a directory of the stage that is merged keeps its copied mode, which
      # can lack the write permission an entry's leaving it needs; the
      # directory itself is not placed, so the permission is added
      st = os.fstat(fd__s)
      if dirp__s and not st.st_mode & stat.S_IWUSR:
        os.fchmod(fd__s ,stat.S_IMODE(st.st_mode) | stat.S_IWUSR)
      fd__d = self.open__dir(self.fd__destination ,dirp__d)
      try:
        if action != "replaced":
          mode__new = self.directory__open(fd__s ,name__s)
          Kernel.rename__at(fd__s ,name__s ,fd__d ,name__d ,RENAME_NOREPLACE)
        else:
          self.mode__take(fd__s ,name__s ,fd__d ,name__d)
          mode__new = self.directory__open(fd__s ,name__s)
          mode__old = self.directory__open(fd__d ,name__d)
          try:
            Kernel.rename__at(fd__s ,name__s ,fd__d ,name__d ,RENAME_EXCHANGE)
          except BaseException:
            if mode__old is not None: os.chmod(name__d ,mode__old ,dir_fd=fd__d)
            raise
          if mode__old is not None:
            self.map__mode__replaced[path__destination] = mode__old
        if mode__new is not None:
          os.chmod(name__d ,mode__new ,dir_fd=fd__d)
      finally:
        os.close(fd__d)
    finally:
      os.close(fd__s)

  def undo(self ,action ,path__stage ,path__destination):
    "put a step back: a replaced entry is exchanged again, with the mode it had; a placed one returns to the stage"
    dirp__s ,name__s = posixpath.split(path__stage)
    dirp__d ,name__d = posixpath.split(path__destination)
    fd__s = self.open__dir(self.fd__stage ,dirp__s)
    try:
      fd__d = self.open__dir(self.fd__destination ,dirp__d)
      try:
        self.directory__open(fd__d ,name__d)
        if action == "replaced":
          Kernel.rename__at(fd__s ,name__s ,fd__d ,name__d ,RENAME_EXCHANGE)
          mode = self.map__mode__replaced.pop(path__destination ,None)
          if mode is not None: os.chmod(name__d ,mode ,dir_fd=fd__d)
        else:
          Kernel.rename__at(fd__d ,name__d ,fd__s ,name__s ,RENAME_NOREPLACE)
      finally:
        os.close(fd__d)
    finally:
      os.close(fd__s)

  def placed(self):
    "the stage paths whose contents reached the destination, each standing for itself and what is below it"
    return [path__stage for _ ,path__stage ,_ in self.list__step]


def plan(dirpa__destination ,name__stage ,list__item ,option ,uid):
  """
  Under the target account: the plan. Returns a dictionary: is__planned,
  list__problem, list__note (tag ,path ,reason), list__step (action
  ,stage path ,destination path) and list__settled (stage path). Changes
  nothing.
  """
  placement = Placement(dirpa__destination ,name__stage ,list__item ,option ,uid)
  try:
    is__planned = placement.plan()
    return {"is__planned": is__planned ,"list__problem": placement.list__problem
            ,"list__note": [list(n) for n in placement.list__note]
            ,"list__step": [list(s) for s in placement.list__step]
            ,"list__settled": placement.list__settled}
  finally:
    placement.close()

def place(dirpa__destination ,name__stage ,list__step):
  """
  Under the target account: carry out the steps of a plan, undoing them all
  when one fails. Returns a dictionary: is__placed, list__problem, and
  list__placed, the stage paths whose contents reached the destination.
  """
  placement = Placement(dirpa__destination ,name__stage ,[] ,None ,None)
  placement.list__step = [tuple(s) for s in list__step]
  try:
    is__placed = placement.place()
    return {"is__placed": is__placed ,"list__problem": placement.list__problem
            ,"list__placed": placement.placed() if is__placed else []}
  finally:
    placement.close()


def is__placed_path(path ,list__placed):
  return any(path == p or path.startswith(p + "/") for p in list__placed)

def source__delete(list__item_source ,list__read ,list__placed ,list__settled=()):
  """
  For a move, under the source account: delete what was read and placed, and
  what the destination held already, list__settled, deepest first.
  list__item_source maps each item's stage name to the (parent directory
  ,name) it was read from. A file, link or named pipe is deleted only when it
  is still the one read, the same device and inode; a directory only when it
  is empty, so an entry made in it during the copy, or one a merge skipped,
  stays, with the directory. A directory of the items without its owner's
  write permission is given it, as its entries cannot be deleted otherwise,
  and has its mode put back when it stays. Returns list__note (tag ,path
  ,reason).
  """
  map__item = {name: (dirpa ,real) for name ,dirpa ,real in list__item_source}
  set__settled = set(list__settled)
  def is__gone(path):
    return path in set__settled or is__placed_path(path ,list__placed)
  list__note = []
  map__mode = {}                    # stage path -> the mode of a directory given write permission
  for path ,kind ,device ,inode in sorted(list__read ,key=lambda r: r[0].count("/") ,reverse=True):
    if not is__gone(path):
      continue
    top ,_ ,rest = path.partition("/")
    if top not in map__item:
      continue
    dirpa__parent ,name__top = map__item[top]
    full = posixpath.join(name__top ,rest) if rest else name__top
    dirp ,name = posixpath.split(full)
    path__parent = posixpath.dirname(path)
    try:
      fd__parent = os.open(dirpa__parent ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
      try:
        fd = os.dup(fd__parent)
        for part in [p for p in dirp.split("/") if p]:
          fd__next = os.open(part ,O_DIRECTORY ,dir_fd=fd)
          os.close(fd)
          fd = fd__next
      finally:
        os.close(fd__parent)
      try:
        st = lstat__at(fd ,name)
        if st is None:
          continue
        if path__parent and is__gone(path__parent) and path__parent not in map__mode:
          mode = stat.S_IMODE(os.fstat(fd).st_mode)
          if not mode & stat.S_IWUSR:
            os.fchmod(fd ,mode | stat.S_IWUSR)
            map__mode[path__parent] = mode
        if kind == "directory":
          try:
            os.rmdir(name ,dir_fd=fd)
          except OSError as error:
            if path in map__mode:
              os.chmod(name ,map__mode[path] ,dir_fd=fd)
            if error.errno in (errno.ENOTEMPTY ,errno.EEXIST):
              list__note.append(("kept" ,path ,"an entry not moved is in it"))
            else:
              raise
        elif (st.st_dev ,st.st_ino) == (device ,inode):
          os.unlink(name ,dir_fd=fd)
        else:
          list__note.append(("kept" ,path ,"it changed after it was read"))
      finally:
        os.close(fd)
    except OSError as error:
      list__note.append(("kept" ,path ,error.strerror))
  return list__note


def tree__delete(fd__parent ,name):
  """
  Delete name in the directory fd__parent and everything below it, following
  no link. A directory without its owner's read, write or search permission
  is given it first, as its entries cannot be deleted otherwise; an entry
  that still cannot be deleted, as one in another account's directory, is
  reported and left. Returns the number of entries deleted, and the list of
  (path ,reason) left.
  """
  st = lstat__at(fd__parent ,name)
  if st is None:
    return 0 ,[]
  if not stat.S_ISDIR(st.st_mode):
    try:
      os.unlink(name ,dir_fd=fd__parent)
    except OSError as error:
      return 0 ,[(name ,error.strerror)]
    return 1 ,[]
  count ,list__left = 0 ,[]
  try:
    if st.st_mode & stat.S_IRWXU != stat.S_IRWXU and st.st_uid == os.geteuid():
      os.chmod(name ,stat.S_IMODE(st.st_mode) | stat.S_IRWXU ,dir_fd=fd__parent)
    fd = os.open(name ,O_DIRECTORY ,dir_fd=fd__parent)
  except OSError as error:
    return 0 ,[(name ,error.strerror)]
  try:
    for entry in sorted(os.listdir(fd)):
      count__entry ,list__left__entry = tree__delete(fd ,entry)
      count += count__entry
      list__left += [(f"{name}/{p}" ,r) for p ,r in list__left__entry]
  finally:
    os.close(fd)
  if list__left:
    return count ,list__left        # it holds what could not be deleted
  try:
    os.rmdir(name ,dir_fd=fd__parent)
  except OSError as error:
    return count ,[(name ,error.strerror)]
  return count + 1 ,[]

def stage__delete(dirpa__destination ,name__stage):
  "under the target account: delete the stage, and what replacing put in it"
  fd = os.open(dirpa__destination ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
  try:
    return [list(x) for x in tree__delete(fd ,name__stage)[1]]
  finally:
    os.close(fd)


# --------------------------------------------------------------------------------
# deleting items of an account

def delete__problem(fpa__item ,dirpa__home ,list__mount_point):
  """
  Why an item is not deleted, or None. An item that is the account's home, or
  holds it, is refused, and so is one that is a mount point, or holds one:
  what is mounted there is another file system, or another account's home.
  """
  if not os.path.lexists(fpa__item):
    return "not there"
  real = posixpath.join(os.path.realpath(posixpath.dirname(fpa__item)) ,posixpath.basename(fpa__item))
  home = os.path.realpath(dirpa__home)
  if home == real or home.startswith(real + "/"):
    return "it is the account's home" if home == real else "the account's home is in it"
  if os.path.islink(real):
    return None                     # the link is deleted, not what it leads to
  for mount_point in list__mount_point:
    if mount_point == real:
      return "a file system is mounted on it"
    if mount_point.startswith(real + "/"):
      return f"a file system is mounted in it, at {mount_point}"
  return None

def item__delete(list__fpa__item ,dirpa__home):
  """
  Under the account: delete each item and everything below it, for good,
  following no link. Every item is checked first, and nothing is deleted when
  one is refused. Returns a dictionary: list__problem (path ,why), and when
  it is empty, list__deleted (path ,the number of entries deleted ,whether
  all of it is gone) and list__left (path ,reason).
  """
  list__mount_point = Kernel.list__mount_point()
  result = {"list__problem": [] ,"list__deleted": [] ,"list__left": []}
  for fpa in list__fpa__item:
    problem = delete__problem(fpa ,dirpa__home ,list__mount_point)
    if problem:
      result["list__problem"].append([fpa ,problem])
  if result["list__problem"]:
    return result
  for fpa in list__fpa__item:
    dirpa ,name = posixpath.split(fpa)
    try:
      fd = os.open(dirpa ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as error:
      result["list__left"].append([fpa ,error.strerror]); continue
    try:
      count ,list__left = tree__delete(fd ,name)
    finally:
      os.close(fd)
    result["list__deleted"].append([fpa ,count ,not list__left])
    result["list__left"] += [[posixpath.join(dirpa ,path) ,reason] for path ,reason in list__left]
  return result
