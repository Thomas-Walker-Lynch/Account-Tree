# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer - copying and moving files between accounts of a tree, deleting an
account's files, and listing its directories.

An account administers the accounts below it, so it copies and moves files
between itself and them, and between them. The request guard decides that
authority, from the account tree, before the interpreter runs any of this.

  transfer      copy or move items from one account to another
  delete        delete items of an account, under the account
  rename        give an item of an account a new name in its directory,
                under the account
  directory_make
                make a directory of an account, under the account
  listing__of   list a directory of an account, read under the account

A transfer is made by Eanpi's server, which serves every home: the
interpreter, under root, asks it over its control socket, FileSystem.py, and
waits for the reply. The server makes the transfer appear to happen at one
instant. It holds every request on the two homes that touches the group, from
any process of any account, while it checks the group and works; the
processes making them wait, and are not refused. When a file of the group is
held open, the server refuses the whole transfer, naming the file and the
thread and uid that opened it, and places nothing; otherwise it copies or
moves the group directly in the store, records each step on the storage so a
crash, a power cut or a pulled drive is finished or undone at the next mount,
and then answers the held requests, which act on the result. A transfer reads
with the source account's rights and writes with the target account's: the
server makes the permission checks the kernel would make for each, for the
owner of each home. The files it places are the target account's.

A name that exists at the destination is decided by the option exist:
refuse (the default), replace, rename, which places the item as
'name (1)', or merge, which overlays two directories, each entry in both
decided by the option merge: update, clobber, skip (the default) or rename.
Symbolic links are carried as links, never followed; a link whose text leads
outside the group is reported. A file with a hard link outside the group, a
named pipe, a socket, a device node, a mount point, or a file with the
immutable or append-only attribute refuses the transfer. The setuid bit is
cleared on what is placed, and the setgid bit on files.

Deleting and listing run in a process forked from the interpreter, which
gives up root's uid and gids for the account's and runs the step's code
without starting another program. A process that changes its uid this way
is marked not dumpable by the kernel, and stays so as it starts nothing new,
so no process of the account can attach to it and change what it does.
"""

import os ,posixpath ,pwd ,secrets ,stat ,time

import cbor2

import Kernel
import Notice
import Collation
import FileSystem
import Transfer·Delete as TD

PR_SET_DUMPABLE = 4

LIST__EXIST = ("refuse" ,"replace" ,"rename" ,"merge")
LIST__MERGE = ("update" ,"clobber" ,"skip" ,"rename")

OPTION__DEFAULT = {"exist": "refuse" ,"merge": "skip" ,"is__move": False}

# how the server's refusals are shown
MAP__REFUSAL_TEXT = {
  "attached": "held open"
  ,"not_found": "not there"
  ,"ownership": "not owned by the source account"
  ,"permission": "the account could not do this itself"
  ,"link_outside": "has a hard link outside the group"
  ,"special_file": "a named pipe, socket or device is not transferred"
  ,"mount_point": "a file system is mounted there"
  ,"immutable": "immutable or append only"
  ,"collision": "the name is taken at the destination"
  ,"into_itself": "the destination is inside it"
  ,"space": "not enough space at the destination"
}


# how the server's sanity checks' warnings are shown, when it gives no detail;
# a warning names an entry the transfer carried as it is, for a person to repair
MAP__WARNING_TEXT = {
  "time_future": "its time is in the future"
  ,"time_early": "its time is before 1980"
  ,"name_encoding": "its name is not UTF-8"
  ,"name_control": "its name holds a control character"
}


class TransferError(Exception):
  """A transfer, a deletion or a listing cannot be carried out."""


# --------------------------------------------------------------------------------
# a step under an account

def account__become(entry):
  "give up root's ids for the account's; the kernel then marks the process not dumpable"
  os.setgroups(os.getgrouplist(entry.pw_name ,entry.pw_gid))
  os.setresgid(entry.pw_gid ,entry.pw_gid ,entry.pw_gid)
  os.setresuid(entry.pw_uid ,entry.pw_uid ,entry.pw_uid)
  Kernel.LIBC.prctl(PR_SET_DUMPABLE ,0 ,0 ,0 ,0)
  os.chdir("/")

def under(entry ,function ,*argument):
  """
  Run function(*argument) in a forked process under the account of the pwd
  entry, and return what it returns, which is to be CBOR's to carry.
  Returns (pid ,descriptor) for collect.
  """
  fd__read ,fd__write = os.pipe()
  pid = os.fork()
  if pid == 0:
    os.close(fd__read)
    try:
      account__become(entry)
      value = {"value": function(*argument)}
    except BaseException as error:
      value = {"error": error__text(error)}
    try:
      data = cbor2.dumps(value)
      view = memoryview(data)
      while view:
        view = view[os.write(fd__write ,view):]
    finally:
      os._exit(0)
  os.close(fd__write)
  return pid ,fd__read

def error__text(error):
  """
  What a step's failure says to a person: an OSError, the path and the
  kernel's words; a TransferError, its own; any other, its type as well.
  """
  if isinstance(error ,OSError) and error.strerror:
    return f"{error.filename}: {error.strerror}" if error.filename else error.strerror
  if isinstance(error ,TransferError):
    return str(error)
  return f"{type(error).__name__}: {error}"

def collect(pid ,fd__read):
  "the value of a step started by under, once its process has ended"
  data = b""
  with os.fdopen(fd__read ,"rb") as reader:
    data = reader.read()
  os.waitpid(pid ,0)
  if not data:
    raise TransferError("a step ended without a word")
  value = cbor2.loads(data)
  if "error" in value:
    raise TransferError(value["error"])
  return value["value"]

def run_under(entry ,function ,*argument):
  return collect(*under(entry ,function ,*argument))

def path__absolute(entry ,path):
  "a path given for an account: absolute as it is, or from the account's home"
  if path.startswith("/"):
    return posixpath.normpath(path)
  return posixpath.normpath(posixpath.join(entry.pw_dir ,path)) if path else entry.pw_dir

def path__in_home(entry ,path):
  """
  A path given for an account, as a path from the root of its home, which is
  the root of the home's Eanpi mount; "" for the home itself. A path outside
  the home is refused: the server reaches nothing beyond a home's store.
  """
  fpa = path__absolute(entry ,path)
  home = posixpath.normpath(entry.pw_dir)
  if fpa == home:
    return ""
  if not fpa.startswith(home + "/"):
    raise TransferError(f"{path} is not in the home of {entry.pw_name}, {home}")
  return fpa[len(home) + 1:]

def kind__of(mode):
  if stat.S_ISDIR(mode): return "directory"
  if stat.S_ISREG(mode): return "file"
  if stat.S_ISLNK(mode): return "link"
  if stat.S_ISFIFO(mode): return "fifo"
  if stat.S_ISSOCK(mode): return "socket"
  if stat.S_ISCHR(mode): return "character device"
  if stat.S_ISBLK(mode): return "block device"
  return "unknown"


# --------------------------------------------------------------------------------
# transfer

def id__new():
  "a transfer's id: when it was asked for, in UTC, and a random part; letters, digits, '_' and '-'"
  return time.strftime("UTC_%Y-%m-%d_%H%M%S" ,time.gmtime()) + "_" + secrets.token_hex(4)

def home__served__problem(entry ,reply__status):
  "why the home of the pwd entry is not one the server serves, or None"
  home = posixpath.normpath(entry.pw_dir)
  if any(posixpath.normpath(m["target"]) == home for m in reply__status.get("mount" ,[])):
    return None
  return f"the home of {entry.pw_name}, {home}, is not served by Eanpi; attach its storage"

def transfer(asking ,source_name ,list__path ,target_name ,path__target ,option ,log ,transfer__ask=None):
  """
  Copy, or with option is__move move, the items list__path of the account
  source_name into the directory path__target of the account target_name,
  through Eanpi's server. Each path is from the account's home, unless
  absolute, and is in the home. Returns True when the server did the whole
  transfer; reports through log. transfer__ask, a test argument, stands in
  for FileSystem.transfer, the call to the server.
  """
  source = pwd.getpwnam(source_name)
  target = pwd.getpwnam(target_name)
  operation = "move" if option["is__move"] else "copy"
  list__item = []
  for path in list__path:
    item = path__in_home(source ,path)
    if item == "":
      raise TransferError(f"{path} is the home of {source_name}, which is not an item")
    list__item.append(item)
  path__destination = path__in_home(target ,path__target)

  if transfer__ask is None:
    try:
      reply__status = FileSystem.status()
    except FileSystem.FileSystemError as error:
      raise TransferError(str(error))
    for entry in dict.fromkeys([source ,target]):
      problem = home__served__problem(entry ,reply__status)
      if problem: raise TransferError(problem)
    transfer__ask = FileSystem.transfer

  id = id__new()
  try:
    reply = transfer__ask(id ,operation ,source.pw_dir ,list__item ,target.pw_dir ,path__destination
                          ,collision=option["exist"] ,merge=option["merge"])
  except FileSystem.FileSystemError as error:
    raise TransferError(str(error))
  is__done = result__report(reply ,source ,target ,operation ,id ,log)
  if is__done:
    Notice.notice__give(Notice.login__of_name(target.pw_name) ,log ,False)
  return is__done

# The gate takes at most 2000 lines from an interpreter, and stops one that
# writes more, so a report never lists more than this many lines of one kind:
# a tree of thousands of links would otherwise stop the interpreter after
# the transfer was done, before it could say so.
REPORT__EACH_MAX = 20

def report__each(list__item ,write ,write__rest):
  "write(item) for the first REPORT__EACH_MAX items; write__rest(count) once for the rest, when there are more"
  for item in list__item[:REPORT__EACH_MAX]:
    write(item)
  if len(list__item) > REPORT__EACH_MAX:
    write__rest(len(list__item) - REPORT__EACH_MAX)

def path__placed(path ,list__placed):
  """Where a source path of the group landed: below the destination of the
  placement whose source it is or is below; None when no placement holds it."""
  for p in list__placed:
    source = p["source"]
    if path == source: return p["destination"]
    if path.startswith(source + "/"): return p["destination"] + path[len(source):]
  return None

def result__report(reply ,source ,target ,operation ,id ,log):
  """
  Report the server's reply to a transfer through log: what was placed, from
  where to where; the items dropped, as being below another item; what a
  merge left at the source; the links reported; the bits cleared; or, when
  refused, each refusal. Whatever the outcome, the sanity checks' warnings
  follow, each naming an entry whose time or name looks damaged: where it
  landed when the transfer was done, where it is when not. Of each kind, at
  most REPORT__EACH_MAX are named, and a line counts the rest. Returns
  whether the transfer was done.
  """
  def at_source(path): return f"{source.pw_name}:{path or '.'}"
  def at_target(path): return f"{target.pw_name}:{path or '.'}"
  def rest(tag ,what):
    return lambda count: log.line(tag ,f"and {count} more" ,what)
  outcome = reply.get("status")
  def warning__report():
    list__placed = reply.get("placed" ,[]) if outcome == "done" else []
    def warning(w):
      landed = path__placed(w["entry"] ,list__placed)
      where = at_target(landed) if landed is not None else at_source(w["entry"])
      log.warning(where ,w.get("detail") or MAP__WARNING_TEXT.get(w["reason"] ,w["reason"]))
    report__each(reply.get("warning" ,[]) ,warning
                 ,lambda count: log.warning(f"and {count} more" ,"warnings, not each named"))
  if outcome == "done":
    report__each(reply.get("placed" ,[])
                 ,lambda p: log.line("replaced" if p.get("replaced") else "placed" ,at_target(p["destination"])
                                     ,f"from {at_source(p['source'])}")
                 ,rest("placed" ,"items, not each named"))
    report__each(reply.get("dropped" ,[])
                 ,lambda path: log.line("dropped" ,at_source(path) ,"below another item of the group, so it went with that one")
                 ,rest("dropped" ,"items below others of the group, not each named"))
    report__each(reply.get("skipped" ,[])
                 ,lambda path: log.line("left" ,at_source(path) ,"the merge kept what was at the destination")
                 ,rest("left" ,"entries the merge kept at the destination, not each named"))
    report__each(reply.get("link" ,[])
                 ,lambda link: log.line("link" ,at_target(link["path"]) ,f"leads to {link['text']}: {link['why']}")
                 ,rest("link" ,f"links reported, not each named; find <directory> -lname '/*' in {target.pw_name}"
                               " lists those that lead by an absolute path"))
    report__each(reply.get("bit" ,[])
                 ,lambda bit: log.line("cleared" ,at_target(bit["path"]) ,f"the {bit['bit']} bit")
                 ,rest("cleared" ,"bits cleared, not each named"))
    warning__report()
    log.line("done" ,f"the {operation}" ,f"transfer {id}")
    return True
  if outcome == "refused":
    def refusal(r):
      reason = MAP__REFUSAL_TEXT.get(r["reason"] ,r["reason"])
      # a detail saying by whom continues the reason: held open by nautilus, pid ...
      detail = r.get("detail") or ""
      detail = (" " if detail.startswith("by ") else "; ") + detail if detail else ""
      log.error(r["reason"] ,f"{r['entry'] or '.'}: {reason}{detail}")
    report__each(reply.get("refusal" ,[]) ,refusal
                 ,lambda count: log.error("more" ,f"{count} more refusals, not each named"))
    warning__report()
    log.line("placed nothing" ,f"the {operation}" ,"refused; both accounts are as they were")
    return False
  if outcome == "cancelled":
    warning__report()
    log.line("placed nothing" ,f"the {operation}" ,"cancelled, and undone")
    return False
  log.error(f"the {operation}" ,f"{reply.get('error')}: {reply.get('message')}")
  return False


# --------------------------------------------------------------------------------
# deleting

def delete(account_name ,list__path ,log):
  """
  Delete the items list__path of an account, and everything below them, for
  good, under the account, so nothing is deleted that the account could not
  delete itself. Returns True when all was deleted; reports through log.
  """
  entry = pwd.getpwnam(account_name)
  list__fpa = []
  for path in list__path:
    fpa = path__absolute(entry ,path)
    if fpa == "/":
      raise TransferError(f"{path} names no item")
    if fpa not in list__fpa:
      list__fpa.append(fpa)
  # an item below another goes with it
  list__fpa = [f for f in list__fpa if not any(f.startswith(other + "/") for other in list__fpa)]
  result = run_under(entry ,TD.item__delete ,list__fpa ,entry.pw_dir)
  if result["list__problem"]:
    report__each(result["list__problem"] ,lambda fp: log.error(fp[0] ,fp[1])
                 ,lambda count: log.error("more" ,f"{count} more problems, not each named"))
    log.line("deleted nothing" ,f"of {account_name}")
    return False
  def deleted(item):
    fpa ,count ,is__gone = item
    if is__gone:
      log.line("deleted" ,fpa ,None if count == 1 else f"{count} entries")
    elif count:
      log.line("deleted in part" ,fpa ,f"{count} entries")
  report__each(result["list__deleted"] ,deleted ,lambda count: log.line("deleted" ,f"and {count} more items"))
  report__each(result["list__left"] ,lambda fr: log.error(fr[0] ,f"not deleted: {fr[1]}")
               ,lambda count: log.error("more" ,f"{count} more entries not deleted, not each named"))
  return not result["list__left"]


# --------------------------------------------------------------------------------
# renaming

def file_name__problem(name):
  "why name cannot be an entry's name, or None: one component, not . or .., at most 255 bytes"
  if not name:
    return "the new name is empty"
  if name in ("." ,".."):
    return f"{name} is not a name an entry can have"
  if "/" in name:
    return "a name holds no /; it names an entry in the item's own directory"
  if "\0" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
    return "the new name holds a control character"
  if len(os.fsencode(name)) > 255:
    return "a name is at most 255 bytes"
  return None

def item__rename(fpa__item ,name ,dirpa__home):
  """
  Under the account: give the item the name name in its own directory, with
  RENAME_NOREPLACE, so an entry already of that name is never replaced. The
  directory, links in its path resolved, is to be in the home. Returns the
  item's new path.
  """
  home = os.path.realpath(dirpa__home)
  dirpa = os.path.realpath(posixpath.dirname(fpa__item))
  if dirpa != home and not dirpa.startswith(home + "/"):
    raise TransferError(f"{fpa__item} is not in the home, {dirpa__home}")
  old = posixpath.basename(fpa__item)
  fd = directory__open(dirpa)
  try:
    if not lstat__exists(fd ,old):
      raise TransferError(f"{fpa__item} is not there")
    if lstat__exists(fd ,name):
      raise TransferError(f"the name {name} is taken in {dirpa}")
    try:
      Kernel.rename__at(fd ,old ,fd ,name ,Kernel.RENAME_NOREPLACE)
    except Kernel.KernelError as error:
      raise TransferError(str(error))
  finally:
    os.close(fd)
  return posixpath.join(dirpa ,name)

def directory__open(dirpa):
  "open the directory an item is in; its not being there, or not a directory, refused in words"
  try:
    return os.open(dirpa ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
  except FileNotFoundError:
    raise TransferError(f"the directory {dirpa} is not there")
  except NotADirectoryError:
    raise TransferError(f"{dirpa} is not a directory")
  except PermissionError:
    raise TransferError(f"the account cannot open the directory {dirpa}")

def lstat__exists(fd ,name):
  try:
    os.stat(name ,dir_fd=fd ,follow_symlinks=False)
    return True
  except FileNotFoundError:
    return False

def rename(account_name ,path ,name ,log):
  """
  Give the item path of an account the name name in its own directory, under
  the account, so the rename is one the account could make itself, made
  through its home, which Eanpi serves. Reports through log.
  """
  problem = file_name__problem(name)
  if problem:
    raise TransferError(problem)
  entry = pwd.getpwnam(account_name)
  path__in_home(entry ,path)
  fpa = path__absolute(entry ,path)
  if fpa == posixpath.normpath(entry.pw_dir):
    raise TransferError("the home itself is not renamed")
  fpa__new = run_under(entry ,item__rename ,fpa ,name ,entry.pw_dir)
  log.line("renamed" ,fpa ,f"now {posixpath.basename(fpa__new)}")


# --------------------------------------------------------------------------------
# making a directory

def directory__make(fpa__directory ,dirpa__home):
  """
  Under the account: make the directory fpa__directory, whose directory, links
  in its path resolved, is to be in the home. It takes the permission bits
  of the directory it is made in, given after it is made, as mkdir's are cut
  by the account's umask; a setgid bit there is the kernel's to pass on.
  Returns the new directory's path.
  """
  home = os.path.realpath(dirpa__home)
  dirpa = os.path.realpath(posixpath.dirname(fpa__directory))
  if dirpa != home and not dirpa.startswith(home + "/"):
    raise TransferError(f"{fpa__directory} is not in the home, {dirpa__home}")
  name = posixpath.basename(fpa__directory)
  fd = directory__open(dirpa)
  try:
    if lstat__exists(fd ,name):
      raise TransferError(f"the name {name} is taken in {dirpa}")
    mode = os.fstat(fd).st_mode & 0o777
    try:
      os.mkdir(name ,0o700 ,dir_fd=fd)
    except OSError as error:
      raise TransferError(f"{fpa__directory}: {error.strerror}")
    os.chmod(name ,mode ,dir_fd=fd ,follow_symlinks=False)
  finally:
    os.close(fd)
  return posixpath.join(dirpa ,name)

def directory_make(account_name ,path ,log):
  """
  Make the directory path of an account, its last component a new name in a
  directory that is there, under the account, so the directory is one the
  account could make itself, made through its home, which Eanpi serves.
  Reports through log.
  """
  path = path.rstrip("/")
  problem = file_name__problem(posixpath.basename(path))
  if problem:
    raise TransferError(problem)
  entry = pwd.getpwnam(account_name)
  path__in_home(entry ,path)
  fpa = path__absolute(entry ,path)
  fpa__made = run_under(entry ,directory__make ,fpa ,entry.pw_dir)
  log.line("made" ,fpa__made ,"a directory")


# --------------------------------------------------------------------------------
# listing

def listing__read(dirpa):
  list__entry = []
  fd = os.open(dirpa ,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
  try:
    for name in os.listdir(fd):
      try:
        st = os.stat(name ,dir_fd=fd ,follow_symlinks=False)
      except OSError:
        continue
      kind = kind__of(st.st_mode)
      link = ""
      if kind == "link":
        try:
          link = os.readlink(name ,dir_fd=fd)
        except OSError:
          pass
      list__entry.append({"name": name ,"kind": kind ,"size": st.st_size ,"mtime": int(st.st_mtime)
                          ,"mode": st.st_mode & 0o7777 ,"link": link ,"is__reach": is__reach(fd ,name ,st)})
  finally:
    os.close(fd)
  list__entry.sort(key=lambda e: Collation.library_order(e["name"]))
  return list__entry

def is__reach(fd ,name ,st):
  """
  Under the account listing: whether the entry is within its reach, which is
  that it owns the entry, or can read it, and for a directory also pass
  through it. A link is within reach: it is the account's to rename or
  delete, whatever it leads to. What is out of reach is shown gray in the
  files window, and cannot be chosen there.
  """
  if stat.S_ISLNK(st.st_mode) or st.st_uid == os.geteuid():
    return True
  mode = os.R_OK | (os.X_OK if stat.S_ISDIR(st.st_mode) else 0)
  try:
    return os.access(name ,mode ,dir_fd=fd ,follow_symlinks=False)
  except OSError:
    return False

def listing__of(account_name ,path):
  """
  The entries of a directory in the account's home, read under it: {path
  ,list__entry}. A directory outside the home is refused: what is listed is
  what a transfer can move, and a transfer reaches only the homes Eanpi serves.
  """
  entry = pwd.getpwnam(account_name)
  path__in_home(entry ,path)
  dirpa = path__absolute(entry ,path)
  return {"path": dirpa ,"list__entry": run_under(entry ,listing__read ,dirpa)}
