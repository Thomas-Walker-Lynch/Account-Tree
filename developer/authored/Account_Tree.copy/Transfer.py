# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer - copying and moving files between accounts of a tree, and listing
an account's directory.

An account administers the accounts below it, so it copies and moves files
between itself and them, and between them. Each side works under its own
account: the files are read under the source account and made under the
target account, which owns them as it makes them; root holds the two
processes together and writes no file. A copy can therefore do nothing that
processes under the two accounts could not do themselves.

  transfer      copy or move items from one account to another
  listing__of   list a directory of an account, read under the account
  lock__holder  the transfer holding an account, which the guard checks

The steps of a transfer, run by the request interpreter with root's rights:

  1. quiet: unless the option quiet is live, every process of each side
     that is a child account, neither the asking account nor a login
     account, is ended, and the account held, /run/Account-Tree/transfer/
     <account>, so the guard refuses to enter it or open its window until
     the transfer ends; programs that write files the transfer reads or
     replaces are not running then, and a program reading several files
     starts again on a consistent set;
  2. stage: under the target account, the destination directory is found
     and a stage made in it, .Account-Tree-stage-<random>, mode 0700;
  3. read and write: a reader under the source account and a writer under
     the target account, joined by a Unix socket pair, Transfer·Journal.py.
     The writer plays into the stage from a mount namespace where nothing
     but the stage can be written. A batch the writer's checks refuse ends
     the transfer, and the stage is deleted;
  4. place: under the target account, Transfer·Place.py; a conflict the
     options refuse ends the transfer before anything is placed;
  5. for a move, under the source account, what was read and placed is
     deleted at the source;
  6. the stage is deleted, under the target account, with what replacing put
     in it; the holds are released and the tree's notice written.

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
import StoragePlug
import Transfer·Journal as TJ
import Transfer·Place as TP
from Common import SEPARATOR

DIRPA__LOCK = Path("/run/Account-Tree/transfer")
STAGE__PREFIX = ".Account-Tree-stage-"
PR_SET_DUMPABLE = 4

LIST__QUIET = ("logout" ,"live")
LIST__EXIST = TP.LIST__EXIST
LIST__MERGE = TP.LIST__MERGE

TransferError = TJ.TransferError

# how each step of a placement is reported
MAP__ACTION_TAG = {"new": "placed" ,"replaced": "replaced" ,"renamed": "placed"}

OPTION__DEFAULT = {"exist": "refuse" ,"merge": "skip" ,"is__move": False
                   ,"is__outside_link": False ,"is__setuid": False ,"quiet": "logout"}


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
      value = {"error": f"{type(error).__name__}: {error}"}
    try:
      data = cbor2.dumps(value)
      view = memoryview(data)
      while view:
        view = view[os.write(fd__write ,view):]
    finally:
      os._exit(0)
  os.close(fd__write)
  return pid ,fd__read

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


def is__login(entry):
  return SEPARATOR not in entry.pw_name

def quiet(list__entry ,asking ,option ,log):
  """
  End the processes of each side that can be held, and hold it. Returns the
  names held, to release.
  """
  list__held = []
  if option["quiet"] == "live":
    return list__held
  for entry in list__entry:
    if entry.pw_name in list__held:
      continue
    if entry.pw_name == asking or is__login(entry):
      log.line("kept running" ,entry.pw_name ,"the asking account and a login account are copied live")
      continue
    holder = lock__holder(entry.pw_name)
    if holder is not None:
      raise TransferError(f"{entry.pw_name} is held by another transfer, process {holder}")
    lock__take(entry.pw_name)
    list__held.append(entry.pw_name)
    StoragePlug.process__end([entry.pw_uid] ,log ,False)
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

  list__held = quiet([source ,target] ,asking ,option ,log)
  stage = None
  try:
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

    placement = run_under(target ,TP.place ,stage["destination"] ,stage["stage"]
                          ,list(zip(list__top ,stage["list__destination"])) ,option ,target.pw_uid)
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
      list__note = run_under(source ,TP.source__delete ,list__item_source ,read["list__read"] ,placement["list__placed"])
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
    for name in list__held:
      lock__release(name)
      log.line("released" ,name ,"it can be entered again")
    Notice.notice__give(Notice.login__of_name(target.pw_name) ,log ,False)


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
  list__entry.sort(key=lambda e: (e["kind"] != "directory" ,e["name"].lower()))
  return list__entry

def listing__of(account_name ,path):
  "the entries of a directory of the account, read under it: {path ,list__entry}"
  entry = pwd.getpwnam(account_name)
  dirpa = path__absolute(entry ,path)
  return {"path": dirpa ,"list__entry": run_under(entry ,listing__read ,dirpa)}
