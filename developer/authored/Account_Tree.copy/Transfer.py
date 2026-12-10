# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer - copying and moving files between accounts of a tree, deleting an
account's files, and listing its directories.

An account administers the accounts below it, so it copies and moves files
between itself and them, and between them. Each side works under its own
account: the files are read under the source account and made under the
target account, which owns them as it makes them; root holds the two
processes together and writes no file. A copy can therefore do nothing that
processes under the two accounts could not do themselves.

  transfer      copy or move items from one account to another
  delete        delete items of an account, under the account
  listing__of   list a directory of an account, read under the account
  lock__holder  the transfer holding an account, which the guard checks

The steps of a transfer, run by the request interpreter with root's rights:

  1. hold and freeze: the two accounts are held, /run/Account-Tree/transfer/
     <account>, so the guard refuses to enter them, open a window or a file
     of them, or start another transfer of them, until the transfer ends;
     and, unless the option quiet is live, every process of theirs is
     frozen, Transfer·Quiet.py;
  2. the processes with a file of the source items open for writing are
     ended, so nothing writes what is read;
  3. stage: under the target account, the destination directory is found
     and a stage made in it, .Account-Tree-stage-<random>, mode 0700;
  4. read and write: a reader under the source account and a writer under
     the target account, joined by a Unix socket pair, Transfer·Journal.py.
     The writer plays into the stage from a mount namespace where nothing
     but the stage can be written. A batch the writer's checks refuse ends
     the transfer, and the stage is deleted;
  5. plan: under the target account, Transfer·Place.py; a conflict the
     options refuse ends the transfer before anything is placed;
  6. the processes attached to an entry that is to be replaced are ended,
     so none goes on with some files old and some new;
  7. place: under the target account, renames, undone all if one fails;
  8. for a move, under the source account, what was read and placed is
     deleted at the source, and each directory a merge left empty;
  9. the stage is deleted, under the target account, with what replacing put
     in it; the accounts are thawed, the holds released and the tree's
     notice written.

Each step under an account runs in a process forked from the interpreter,
which gives up root's uid and gids for the account's and runs the step's
code without starting another program. A process that changes its uid this
way is marked not dumpable by the kernel, and stays so as it starts nothing
new, so no process of the account can attach to it and change what it
sends or writes.
"""

import os ,posixpath ,pwd ,secrets ,socket ,stat
from pathlib import Path

import cbor2

import Kernel
import Notice
import Transfer·Journal as TJ
import Transfer·Place as TP
import Transfer·Quiet as TQ

DIRPA__LOCK = Path("/run/Account-Tree/transfer")
STAGE__PREFIX = ".Account-Tree-stage-"
PR_SET_DUMPABLE = 4

LIST__QUIET = ("freeze" ,"live")
LIST__EXIST = TP.LIST__EXIST
LIST__MERGE = TP.LIST__MERGE

TransferError = TJ.TransferError

# how each step of a placement is reported
MAP__ACTION_TAG = {"new": "placed" ,"replaced": "replaced" ,"renamed": "placed"}

OPTION__DEFAULT = {"exist": "refuse" ,"merge": "skip" ,"is__move": False
                   ,"is__outside_link": False ,"is__setuid": False ,"quiet": "freeze"}


# --------------------------------------------------------------------------------
# a step under an account

def account__become(entry):
  "give up root's ids for the account's; the kernel then marks the process not dumpable"
  os.setgroups(os.getgrouplist(entry.pw_name ,entry.pw_gid))
  os.setresgid(entry.pw_gid ,entry.pw_gid ,entry.pw_gid)
  os.setresuid(entry.pw_uid ,entry.pw_uid ,entry.pw_uid)
  Kernel.LIBC.prctl(PR_SET_DUMPABLE ,0 ,0 ,0 ,0)
  os.chdir("/")

def under(entry ,function ,*argument ,dirpa__writable=None ,list__fd__close=()):
  """
  Run function(*argument) in a forked process under the account of the pwd
  entry, and return what it returns, which is to be CBOR's to carry. With
  dirpa__writable, the process first enters a mount namespace in which that
  directory alone can be written. The child closes the descriptors in
  list__fd__close, which it is not to hold, such as the other end of a socket
  pair: a reader holding the writer's end would keep the stream open after
  the writer stopped. Returns (pid ,descriptor) for collect.
  """
  fd__read ,fd__write = os.pipe()
  pid = os.fork()
  if pid == 0:
    os.close(fd__read)
    for fd in list__fd__close:
      os.close(fd)
    try:
      if dirpa__writable is not None:
        Kernel.mount__writable_only(dirpa__writable)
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

def run_under(entry ,function ,*argument ,**option):
  return collect(*under(entry ,function ,*argument ,**option))


# --------------------------------------------------------------------------------
# holds

def fpa__lock(name):
  return DIRPA__LOCK / name

def lock__holder(name):
  "the pid of the transfer holding the account, or None; a hold whose process ended holds nothing"
  try:
    pid = int(fpa__lock(name).read_text().strip())
  except (OSError ,ValueError):
    return None
  try:
    os.kill(pid ,0)
  except ProcessLookupError:
    return None
  except PermissionError:
    pass
  return pid

def lock__take(name):
  for dirpa in (DIRPA__LOCK.parent ,DIRPA__LOCK):
    if not dirpa.is_dir():
      os.mkdir(dirpa ,0o711)
    os.chmod(dirpa ,0o711)
  fpa = fpa__lock(name)
  fpa.write_text(f"{os.getpid()}\n")
  os.chmod(fpa ,0o644)

def lock__release(name):
  try:
    fpa__lock(name).unlink()
  except FileNotFoundError:
    pass


# --------------------------------------------------------------------------------
# steps

def path__absolute(entry ,path):
  "a path given for an account: absolute as it is, or from the account's home"
  if path.startswith("/"):
    return posixpath.normpath(path)
  return posixpath.normpath(posixpath.join(entry.pw_dir ,path)) if path else entry.pw_dir

def stage__make(dirpa__target ,list__name):
  """
  Under the target account: the destination directory and the name of each
  item there. dirpa__target names an existing directory the items go in, or,
  for one item, the name it is to have, in an existing directory. Makes the
  stage in the destination directory.
  """
  if os.path.isdir(dirpa__target):
    dirpa__destination = os.path.realpath(dirpa__target)
    list__destination = list(list__name)
  elif len(list__name) == 1 and os.path.isdir(posixpath.dirname(dirpa__target)):
    dirpa__destination = os.path.realpath(posixpath.dirname(dirpa__target))
    list__destination = [posixpath.basename(dirpa__target)]
  else:
    raise TransferError(f"{dirpa__target} is not a directory" + (
      "" if len(list__name) == 1 else "; several items go into a directory"))
  name__stage = STAGE__PREFIX + secrets.token_hex(8)
  os.mkdir(posixpath.join(dirpa__destination ,name__stage) ,0o700)
  return {"destination": dirpa__destination ,"stage": name__stage ,"list__destination": list__destination}

def reader__run(sock__fd ,list__item):
  sock = socket.socket(fileno=sock__fd)
  reader = TJ.Reader(sock)
  try:
    reader.read(list__item)
  except (BrokenPipeError ,ConnectionResetError):
    reader.list__problem.append("the writer stopped reading; a refused batch ends the transfer")
  return {"list__read": reader.list__read ,"list__problem": reader.list__problem}

def writer__run(sock__fd ,dirpa__stage ,list__top ,option):
  sock = socket.socket(fileno=sock__fd)
  fd__stage = os.open(dirpa__stage ,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
  try:
    return TJ.Writer(sock ,fd__stage ,set(list__top) ,option).run()
  finally:
    os.close(fd__stage)
    sock.close()

def stage__check(dirpa__stage ,uid):
  "the stage as made: a directory of the target account's, mode 0700, reached through no link"
  st = os.lstat(dirpa__stage)
  if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700:
    raise TransferError(f"the stage {dirpa__stage} changed since it was made")


def hold(list__entry):
  "hold each account; returns the names held, to release"
  list__held = []
  for entry in list__entry:
    if entry.pw_name in list__held:
      continue
    holder = lock__holder(entry.pw_name)
    if holder is not None:
      for name in list__held: lock__release(name)
      raise TransferError(f"{entry.pw_name} is held by another transfer, process {holder}")
    lock__take(entry.pw_name)
    list__held.append(entry.pw_name)
  return list__held


def transfer(asking ,source_name ,list__path ,target_name ,path__target ,option ,log):
  """
  Copy, or with option is__move move, the items list__path of the account
  source_name into path__target of the account target_name. Returns True when
  everything named was placed; reports through log.
  """
  source = pwd.getpwnam(source_name)
  target = pwd.getpwnam(target_name)
  verb = "move" if option["is__move"] else "copy"

  # the items: (parent directory ,name) each, and its name in the stage
  list__item ,list__top = [] ,[]
  for path in list__path:
    full = path__absolute(source ,path)
    parent ,name = posixpath.split(full)
    if name in ("" ,"." ,".."):
      raise TransferError(f"{path} names no item")
    if name in list__top:
      raise TransferError(f"two items are named {name}; each item keeps its name in the destination")
    list__item.append((parent ,name))
    list__top.append(name)
  dirpa__target = path__absolute(target ,path__target)

  list__entry = [source] if source.pw_uid == target.pw_uid else [source ,target]
  list__held = hold(list__entry)
  frozen = ([] ,None)
  stage = None
  try:
    if option["quiet"] == "freeze":
      frozen = TQ.freeze(list__entry ,log)
      list__tree = [posixpath.join(os.path.realpath(parent) ,name) for parent ,name in list__item]
      TQ.end(TQ.attached(list__tree ,True) ,log)
    stage = run_under(target ,stage__make ,dirpa__target ,list__top)
    dirpa__stage = posixpath.join(stage["destination"] ,stage["stage"])
    stage__check(dirpa__stage ,target.pw_uid)

    sock__read ,sock__write = socket.socketpair(socket.AF_UNIX ,socket.SOCK_STREAM)
    try:
      reading = under(source ,reader__run ,sock__read.fileno() ,list__item ,list__fd__close=[sock__write.fileno()])
      writing = under(target ,writer__run ,sock__write.fileno() ,dirpa__stage ,list__top ,option
                      ,dirpa__writable=dirpa__stage ,list__fd__close=[sock__read.fileno()])
    finally:
      sock__read.close(); sock__write.close()
    written = collect(*writing)
    read = collect(*reading)

    for problem in read["list__problem"]:
      log.line("not read" ,problem)
    for path ,kind in written["list__skipped"]:
      log.line("not copied" ,path ,f"a {kind} is not made by a copy")
    if written["is__refused"]:
      for problem in written["list__problem"]:
        log.error("refused" ,problem)
      log.line("placed nothing" ,f"the {verb}" ,"the writer refused it")
      return False

    planned = run_under(target ,TP.plan ,stage["destination"] ,stage["stage"]
                        ,list(zip(list__top ,stage["list__destination"])) ,option ,target.pw_uid)
    if not planned["is__planned"]:
      for problem in planned["list__problem"]:
        log.error("not placed" ,problem)
      log.line("placed nothing" ,f"the {verb}" ,"the destination is as it was")
      return False
    if option["quiet"] == "freeze":
      list__replaced = [posixpath.join(stage["destination"] ,d) for a ,_ ,d in planned["list__step"] if a == "replaced"]
      if list__replaced:
        TQ.end(TQ.attached(list__replaced ,False) ,log)
    placement = run_under(target ,TP.place ,stage["destination"] ,stage["stage"] ,planned["list__step"])
    placement["list__note"] = planned["list__note"]
    placement["list__step"] = planned["list__step"]
    placement["list__settled"] = planned["list__settled"]
    if not placement["is__placed"]:
      for problem in placement["list__problem"]:
        log.error("not placed" ,problem)
      log.line("placed nothing" ,f"the {verb}" ,"the destination is as it was")
      return False
    for path in written["list__changed"]:
      log.line("changed while copied" ,path ,"the source changed while it was read; the copy holds a mix")
    for tag ,path ,reason in placement["list__note"]:
      log.line(tag ,posixpath.join(stage["destination"] ,path) ,reason)
    for action ,path__stage ,path__destination in placement["list__step"]:
      shown = posixpath.join(stage["destination"] ,path__destination)
      name__from = path__stage.split("/")[-1]
      log.line(MAP__ACTION_TAG[action] ,shown ,None if name__from == path__destination.split("/")[-1] else f"{name__from} renamed")

    if option["is__move"]:
      list__item_source = [(top ,parent ,name) for top ,(parent ,name) in zip(list__top ,list__item)]
      list__note = run_under(source ,TP.source__delete ,list__item_source ,read["list__read"] ,placement["list__placed"]
                             ,placement["list__settled"])
      for tag ,path ,reason in list__note:
        log.line(tag ,f"{source.pw_name}: {path}" ,reason)
      log.line("deleted" ,f"what was moved, at {source.pw_name}")
    return not read["list__problem"]
  finally:
    if stage is not None:
      try:
        list__left = run_under(target ,TP.stage__delete ,stage["destination"] ,stage["stage"])
        for path ,reason in list__left:
          log.line("left" ,posixpath.join(stage["destination"] ,path) ,reason)
      except TransferError as error:
        log.error("stage" ,f"{stage['stage']} in {stage['destination']} was not deleted: {error}")
    TQ.unfreeze(frozen ,log)
    for name in list__held:
      lock__release(name)
    Notice.notice__give(Notice.login__of_name(target.pw_name) ,log ,False)


# --------------------------------------------------------------------------------
# deleting

def delete(account_name ,list__path ,log):
  """
  Delete the items list__path of an account, and everything below them, for
  good, under the account, so nothing is deleted that the account could not
  delete itself. The account is held, so no transfer of it starts meanwhile;
  it is not frozen, as a program with a deleted file open keeps it until it
  closes it. Returns True when all was deleted; reports through log.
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
  list__held = hold([entry])
  try:
    result = run_under(entry ,TP.item__delete ,list__fpa ,entry.pw_dir)
    if result["list__problem"]:
      for fpa ,problem in result["list__problem"]:
        log.error(fpa ,problem)
      log.line("deleted nothing" ,f"of {account_name}")
      return False
    for fpa ,count ,is__gone in result["list__deleted"]:
      if is__gone:
        log.line("deleted" ,fpa ,None if count == 1 else f"{count} entries")
      elif count:
        log.line("deleted in part" ,fpa ,f"{count} entries")
    for fpa ,reason in result["list__left"]:
      log.error(fpa ,f"not deleted: {reason}")
    return not result["list__left"]
  finally:
    for name in list__held:
      lock__release(name)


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
      kind = TJ.kind__of(st.st_mode)
      link = ""
      if kind == "link":
        try:
          link = os.readlink(name ,dir_fd=fd)
        except OSError:
          pass
      list__entry.append({"name": name ,"kind": kind ,"size": st.st_size ,"mtime": int(st.st_mtime)
                          ,"mode": st.st_mode & 0o7777 ,"link": link})
  finally:
    os.close(fd)
  # library order: one list, directories among the rest; a capital before the
  # small letter of the same letter, not before another letter
  list__entry.sort(key=lambda e: (e["name"].casefold() ,[c.islower() for c in e["name"]]))
  return list__entry

def listing__of(account_name ,path):
  "the entries of a directory of the account, read under it: {path ,list__entry}"
  entry = pwd.getpwnam(account_name)
  dirpa = path__absolute(entry ,path)
  return {"path": dirpa ,"list__entry": run_under(entry ,listing__read ,dirpa)}
