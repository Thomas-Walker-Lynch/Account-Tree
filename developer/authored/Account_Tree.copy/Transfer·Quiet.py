# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer·Quiet - holding the two sides of a transfer still while it runs.

A file being written while it is copied arrives as a mix of old and new, and
a program reading several files of a tree that is replaced beneath it can
end up with some old and some new. So, unless the option live is given, a
transfer:

  1. freezes every process of the source and target accounts, through the
     cgroup freezer: systemd keeps an account's sessions and services in its
     slice, /sys/fs/cgroup/user.slice/user-<uid>.slice, and writing 1 to the
     slice's cgroup.freeze stops every process in it, and every process that
     starts in it afterwards, until 0 is written. The request gate moved out
     of the asking account's cgroup before the interpreter started
     (Man-In-Grey's gate, isolation), and the transfer's own processes start
     from the interpreter, so freezing the asking account does not freeze
     the transfer. A login account frozen is its desktop paused, for the
     length of the transfer;
  2. ends the processes attached to what the transfer changes: before the
     copy, each process with a file of the source items open for writing,
     or mapped writable; before placing, each process with an entry that is
     to be replaced open, mapped, or as its working or root directory. A
     process of any account is looked at, as a share lets another account's
     programs reach a tree. A frozen process cannot run its handler for
     SIGTERM, which is what lets it save and close its files, so it is first
     moved into a cgroup of its own that is not frozen, which thaws it, then
     sent SIGTERM, and SIGKILL if it has not ended a few seconds later;
  3. thaws the accounts when the transfer ends, however it ends. A process
     forked at the freeze waits on a pipe from the interpreter; when the
     interpreter's end of the pipe closes, as it does when the interpreter
     exits for any reason, SIGKILL included, the waiting process thaws the
     slices and ends, so an account is never left frozen.

A process of an account that runs outside its slice, as one started by root
with runuser, is not frozen; it is still looked at in step 2.
"""

import os ,signal ,time
from pathlib import Path

DIRPA__CGROUP = Path("/sys/fs/cgroup")
SECOND__TERM = 5.0
SECOND__FREEZE = 3.0


def is__cgroup2():
  "whether the unified hierarchy is at /sys/fs/cgroup"
  return (DIRPA__CGROUP / "cgroup.procs").is_file()

def slice__of(uid):
  return DIRPA__CGROUP / "user.slice" / f"user-{uid}.slice"

def count__process(dirpa__cgroup):
  "the processes in a cgroup and below it"
  count = 0
  for dirpath ,_ ,list__name in os.walk(dirpa__cgroup):
    if "cgroup.procs" in list__name:
      try:
        count += len([l for l in (Path(dirpath) / "cgroup.procs").read_text().split() if l])
      except OSError:
        pass
  return count


# --------------------------------------------------------------------------------
# freeze and thaw

def freeze__set(dirpa__cgroup ,is__frozen):
  (dirpa__cgroup / "cgroup.freeze").write_text("1\n" if is__frozen else "0\n")

def is__frozen(dirpa__cgroup):
  try:
    for line in (dirpa__cgroup / "cgroup.events").read_text().splitlines():
      if line.startswith("frozen "):
        return line.split()[1] == "1"
  except OSError:
    pass
  return False

def thaw(list__dirpa):
  for dirpa in list__dirpa:
    try:
      freeze__set(dirpa ,False)
    except OSError:
      pass

def guard__start(list__dirpa):
  """
  Fork the process that thaws list__dirpa when the interpreter's end of a
  pipe closes. Returns (its pid ,that end), to close when the transfer is
  over.
  """
  fd__read ,fd__write = os.pipe()
  pid = os.fork()
  if pid == 0:
    try:
      os.setsid()
      signal.signal(signal.SIGTERM ,signal.SIG_IGN)
      signal.signal(signal.SIGINT ,signal.SIG_IGN)
      signal.signal(signal.SIGHUP ,signal.SIG_IGN)
      os.closerange(0 ,fd__read)
      os.closerange(fd__read + 1 ,os.sysconf("SC_OPEN_MAX") if os.sysconf("SC_OPEN_MAX") > 0 else 1024)
      while os.read(fd__read ,1):
        pass
      thaw(list__dirpa)
    finally:
      os._exit(0)
  os.close(fd__read)
  return pid ,fd__write

def freeze(list__entry ,log):
  """
  Freeze the slice of each account of the pwd entries. Returns the
  freeze: (pairs of an entry and its slice ,the guard's pid and pipe end),
  for unfreeze.
  """
  if not is__cgroup2():
    log.line("not frozen" ,", ".join(e.pw_name for e in list__entry) ,"this system has no unified cgroup hierarchy")
    return [] ,None
  list__pair = []
  for entry in list__entry:
    dirpa = slice__of(entry.pw_uid)
    if not dirpa.is_dir():
      log.line("not frozen" ,entry.pw_name ,"it has no session or service running")
      continue
    list__pair.append((entry ,dirpa))
  if not list__pair:
    return [] ,None
  guard = guard__start([dirpa for _ ,dirpa in list__pair])
  for entry ,dirpa in list__pair:
    freeze__set(dirpa ,True)
    deadline = time.monotonic() + SECOND__FREEZE
    while not is__frozen(dirpa) and time.monotonic() < deadline:
      time.sleep(0.02)
    if is__frozen(dirpa):
      log.line("frozen" ,entry.pw_name ,f"{count__process(dirpa)} processes, until the transfer ends")
    else:
      log.line("frozen" ,entry.pw_name ,"the freeze is not yet complete; processes in the kernel stop when they return")
  return list__pair ,guard

def unfreeze(frozen ,log):
  list__pair ,guard = frozen
  thaw([dirpa for _ ,dirpa in list__pair])
  if guard is not None:
    pid ,fd = guard
    os.close(fd)
    os.waitpid(pid ,0)
  for entry ,_ in list__pair:
    log.line("thawed" ,entry.pw_name)


# --------------------------------------------------------------------------------
# what is attached

def is__under(path ,list__tree):
  if path.endswith(" (deleted)"):
    path = path[:-len(" (deleted)")]
  return any(path == tree or path.startswith(tree + "/") for tree in list__tree)

def is__fd_writing(pid ,fd):
  try:
    for line in Path(f"/proc/{pid}/fdinfo/{fd}").read_text().splitlines():
      if line.startswith("flags:"):
        return int(line.split()[1] ,8) & os.O_ACCMODE != os.O_RDONLY
  except (OSError ,ValueError):
    pass
  return False

def attached(list__tree ,is__writing_only ,list__pid__ignore=()):
  """
  The processes attached to a file under list__tree: {pid: reason}. With
  is__writing_only, only a file open for writing, or a shared writable
  mapping, counts; otherwise any open file, mapping, working directory or
  root directory does.
  """
  map__reason = {}
  ignore = set(list__pid__ignore) | {os.getpid() ,os.getppid()}
  for text in os.listdir("/proc"):
    if not text.isdigit():
      continue
    pid = int(text)
    if pid in ignore:
      continue
    reason = None
    try:
      for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
          target = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
          continue
        if is__under(target ,list__tree) and (not is__writing_only or is__fd_writing(pid ,fd)):
          reason = f"has {target} open" + (" for writing" if is__writing_only else ""); break
      if reason is None and not is__writing_only:
        for what in ("cwd" ,"root"):
          try:
            target = os.readlink(f"/proc/{pid}/{what}")
          except OSError:
            continue
          if is__under(target ,list__tree):
            reason = f"works in {target}"; break
      if reason is None:
        for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
          part = line.split(None ,5)
          if len(part) < 6 or not part[5].startswith("/"):
            continue
          if is__under(part[5] ,list__tree) and (not is__writing_only or ("w" in part[1] and "s" in part[1])):
            reason = f"maps {part[5]}"; break
    except (OSError ,ProcessLookupError):
      continue
    if reason is not None:
      map__reason[pid] = reason
  return map__reason

def name__of(pid):
  try:
    comm = Path(f"/proc/{pid}/comm").read_text().strip()
    uid = os.stat(f"/proc/{pid}").st_uid
  except OSError:
    return f"process {pid}"
  try:
    import pwd
    account = pwd.getpwuid(uid).pw_name
  except KeyError:
    account = str(uid)
  return f"{comm} ({pid}) of {account}"

def is__alive(pid):
  try:
    state = Path(f"/proc/{pid}/stat").read_text().rsplit(")" ,1)[1].split()[0]
  except (OSError ,IndexError):
    return False
  return state != "Z"

def end(map__reason ,log):
  """
  End the processes of map__reason: each is moved into a cgroup of its own,
  which thaws it if it was frozen, then sent SIGTERM, and SIGKILL after
  SECOND__TERM seconds if it is still there.
  """
  if not map__reason:
    return
  dirpa__thawed = None
  if is__cgroup2():
    dirpa__thawed = DIRPA__CGROUP / f"Account-Tree.transfer.{os.getpid()}"
    try:
      dirpa__thawed.mkdir(exist_ok=True)
    except OSError:
      dirpa__thawed = None
  for pid ,reason in map__reason.items():
    log.line("ending" ,name__of(pid) ,reason)
    if dirpa__thawed is not None:
      try:
        (dirpa__thawed / "cgroup.procs").write_text(f"{pid}\n")
      except OSError:
        pass
    try:
      os.kill(pid ,signal.SIGTERM)
    except ProcessLookupError:
      pass
  deadline = time.monotonic() + SECOND__TERM
  while time.monotonic() < deadline and any(is__alive(p) for p in map__reason):
    time.sleep(0.05)
  for pid in map__reason:
    if is__alive(pid):
      log.line("killed" ,name__of(pid) ,f"it did not end within {SECOND__TERM:.0f} seconds of SIGTERM")
      try:
        os.kill(pid ,signal.SIGKILL)
      except ProcessLookupError:
        pass
  deadline = time.monotonic() + SECOND__TERM
  while time.monotonic() < deadline and any(is__alive(p) for p in map__reason):
    time.sleep(0.05)
  if dirpa__thawed is not None:
    try:
      dirpa__thawed.rmdir()
    except OSError:
      pass
