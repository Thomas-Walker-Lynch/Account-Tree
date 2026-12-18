# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
FileSystem - the Account-Tree file system: every home is a mount served by
Eanpi, Account-Tree's FUSE file system, and every group transfer between
accounts is made by Eanpi's server.

  home__mount(dirp__storage ,dirp__source ,dirp__target ,database_uid ,system_uid ,system_gid ,continuity)
                         serve the home source at target
  home__unmount(dirp__target)
                         end the mount at target
  is__served(dirp__target ,dirp__source)
                         whether the server serves source at target
  is__Eanpi_mount(dirp__target)
                         whether the mount at target is an Eanpi mount, served
                         or left dead by a server that stopped
  is__dead_mount(dirp__target)
                         whether it is one no server serves
  is__bind_mount_of(dirp__target ,dirp__source)
                         whether target is a bind mount of source, as the
                         idmapped homes of Account-Tree before Eanpi were
  storage__leaving(dirp__storage ,is__cancel)
                         before an unplug: the server ends the storage's mounts
  storage__gone(dirp__storage)
                         after a drive was pulled out
  transfer(id ,operation ,dirp__source_mount ,list__item ,dirp__destination_mount
           ,path__destination ,collision ,merge)
                         a group transfer; returns the server's reply
  status()               the server's mounts, transfer and waiting transfers

The server is a program of its own, Eanpi_server, run under root by the unit
Account-Tree_Eanpi.service. Account-Tree reaches it on its control socket,
/run/Eanpi/control.sock, which only root reaches, through the client
functions of Eanpi's Control.py. Account-Tree_install installs Eanpi beside
Account-Tree, in /usr/local/lib/Account-Tree/Eanpi/.

Control.py is loaded from that directory under the module name Eanpi·Control,
not put on the import path: Eanpi and Account-Tree each have a Kernel.py, a
Transfer.py and a Version.py, and Eanpi's modules import one another by bare
name, so the two directories on one path would give each program the other's
modules. The client side of Control.py imports the standard library alone.

How an Eanpi home differs from the idmapped mount it replaces. The idmapped
mount was kernel state with no process behind it; an Eanpi mount is served
by the server, every operation on it a request the server answers, which is
what lets a transfer hold the requests that touch its group. To the accounts
the two look the same: owners translated from database uids to system uids,
nosuid, nodev, the kernel checking permission. To Account-Tree the server
has to be running before a home is mounted, and a server that stops leaves
every home answering ENOTCONN until attach mounts it again.
"""

import os ,sys ,time ,errno ,importlib.util
from pathlib import Path

FILEN__CONTROL = "Control.py"
SECOND__SERVER_WAIT = 15
FSTYPE__EANPI = "fuse.Eanpi"


class FileSystemError(OSError):
  "the server refused, or no server answered; an OSError, so that Common.act logs it as it logs a system call that failed"
  pass


# --------------------------------------------------------------------------------
# the client

def dirpa__Eanpi():
  """
  Where Eanpi is: beside this module in the installation, Eanpi/; in a
  project checkout, run from consumer/Account_Tree, the project's dependency
  link shared/project-dependency/Eanpi, which names Eanpi's consumer/.
  """
  here = Path(os.path.realpath(__file__)).parent
  installed = here / "Eanpi"
  if (installed / FILEN__CONTROL).is_file(): return installed
  return here.parent.parent / "shared" / "project-dependency" / "Eanpi" / "Eanpi"

def trusted_owner__problem(fsnodp__checked):
  "None when path is owned by root or the effective uid's account and writable by no other account"
  import stat
  try:
    st = os.lstat(fsnodp__checked)
  except OSError as error:
    return f"{fsnodp__checked}: {error.strerror}"
  if st.st_uid not in (0 ,os.geteuid()):
    return f"{fsnodp__checked} is owned by uid {st.st_uid}, neither root nor the effective uid's account"
  if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
    return f"{fsnodp__checked} is writable by group or other accounts"
  return None

_control = None

def control():
  "Eanpi's Control module, loaded once under the name Eanpi·Control"
  global _control
  if _control is None:
    filepa = dirpa__Eanpi() / FILEN__CONTROL
    if not filepa.is_file():
      raise FileSystemError(f"no {filepa}: Eanpi is not installed beside Account-Tree; run Account-Tree_install")
    # code root runs is code no other account can change, as the request
    # gate's guard and interpreter check of their own directories
    for each in (filepa.parent ,filepa):
      problem = trusted_owner__problem(each)
      if problem:
        raise FileSystemError(f"Eanpi's Control.py is not loaded: {problem}")
    spec = importlib.util.spec_from_file_location("Eanpi·Control" ,filepa)
    module = importlib.util.module_from_spec(spec)
    sys.modules["Eanpi·Control"] = module
    spec.loader.exec_module(module)
    _control = module
  return _control

def request(function ,*argument ,**option):
  """
  Call a client function of Control, waiting up to SECOND__SERVER_WAIT for a
  server that is starting; returns the reply when its status is not error,
  and raises FileSystemError with the server's message otherwise.
  """
  c = control()
  deadline = time.monotonic() + SECOND__SERVER_WAIT
  while True:
    try:
      reply = getattr(c ,function)(*argument ,**option)
      break
    except (FileNotFoundError ,ConnectionRefusedError):
      if time.monotonic() > deadline:
        raise FileSystemError(f"no Eanpi server answers on {c.FILEPA_SOCKET_DEFAULT}; is Account-Tree_Eanpi.service running?"
                              " systemctl status Account-Tree_Eanpi")
      time.sleep(0.25)
    except OSError as error:
      raise FileSystemError(f"the Eanpi server: {error}")
  if reply.get("status") == "error":
    raise FileSystemError(f"the Eanpi server refused: {reply.get('error')}: {reply.get('message')}")
  return reply

def status():
  return request("status")


# --------------------------------------------------------------------------------
# homes

def home__mount(dirp__storage ,dirp__source ,dirp__target ,database_uid ,system_uid ,system_gid ,continuity):
  """
  Have the server serve the home source at target. The account's files carry
  its database uid on disk, and its own group's gid is the same number; the
  server presents them as its system uid and gid. continuity is what attach
  found of the storage's line: new, forward, backwards, sideways or
  unrelated; the server recovers alone a transfer left unfinished only on
  new or forward. Returns the server's lines on what it recovered.
  """
  reply = request("mount" ,str(dirp__source) ,str(dirp__target) ,[database_uid ,database_uid]
                  ,[[database_uid ,system_uid ,1]] ,[[database_uid ,system_gid ,1]] ,str(dirp__storage)
                  ,continuity=continuity)
  return reply.get("recovery") or []

def home__unmount(dirp__target):
  request("unmount" ,str(dirp__target))

def list__mount_line():
  "each line of /proc/self/mountinfo, split into its fields"
  return [line.split(" ") for line in Path("/proc/self/mountinfo").read_text().splitlines()]

def mountinfo__unescape(text):
  import re
  return re.sub(r"\\([0-7]{3})" ,lambda m: chr(int(m.group(1) ,8)) ,text)

def fstype__of(dirp__target):
  "the file system type of the topmost mount at target, or None"
  dirpa = os.path.abspath(str(dirp__target))
  found = None
  for field in list__mount_line():
    if len(field) > 4 and mountinfo__unescape(field[4]) == dirpa and "-" in field:
      found = field[field.index("-") + 1]
  return found

def is__Eanpi_mount(dirp__target):
  return fstype__of(dirp__target) == FSTYPE__EANPI

def is__dead_mount(dirp__target):
  """
  Whether the mount at target is an Eanpi mount that no server serves: one
  left by a server that stopped, which answers ENOTCONN to everything, and
  which the server ends when it is asked to mount there again.
  """
  if not is__Eanpi_mount(dirp__target): return False
  try:
    s = status()
  except FileSystemError:
    return True
  target = os.path.abspath(str(dirp__target))
  return not any(os.path.abspath(m["target"]) == target for m in s.get("mount" ,[]))

def is__served(dirp__target ,dirp__source ,reply__status=None):
  """
  Whether the server serves the store source at target. reply__status, the
  server's status already read, saves asking again.
  """
  try:
    s = reply__status if reply__status is not None else status()
  except FileSystemError:
    return False
  target = os.path.abspath(str(dirp__target))
  source = os.path.realpath(str(dirp__source))
  return any(os.path.abspath(m["target"]) == target and os.path.realpath(m["store"]) == source for m in s.get("mount" ,[]))

def is__bind_mount_of(dirp__target ,dirp__source):
  """
  Whether target is a bind mount of source, idmapped or not: its root is the
  source directory itself, with the same device and inode. The homes of
  Account-Tree before Eanpi were such mounts.
  """
  if is__Eanpi_mount(dirp__target): return False
  try:
    a ,b = os.stat(dirp__target) ,os.stat(dirp__source)
  except OSError:
    return False
  return (a.st_dev ,a.st_ino) == (b.st_dev ,b.st_ino) and os.path.ismount(str(dirp__target))


# --------------------------------------------------------------------------------
# storage

def storage__leaving(dirp__storage ,is__cancel=True):
  """
  Before an unplug: the server undoes a transfer involving the storage, with
  is__cancel, and ends the storage's mounts. Returns the mount points ended.
  """
  return request("storage_leaving" ,str(dirp__storage) ,is__cancel=is__cancel).get("unmounted" ,[])

def storage__gone(dirp__storage):
  "After the drive was pulled out: the server ends the storage's mounts lazily. Returns them."
  return request("storage_gone" ,str(dirp__storage)).get("unmounted" ,[])


# --------------------------------------------------------------------------------
# transfer

def transfer(id ,operation ,dirp__source_mount ,list__item ,dirp__destination_mount ,path__destination
             ,collision="refuse" ,merge="skip"):
  """
  A group transfer between two homes the server serves. list__item are
  paths relative to the source mount's root, path__destination relative to
  the destination mount's root. Returns the server's reply: status done,
  refused or cancelled, with what was placed, dropped and skipped, the links
  reported, the bits cleared and the refusals.
  """
  return request("transfer" ,id ,operation ,str(dirp__source_mount) ,[str(i) for i in list__item]
                 ,str(dirp__destination_mount) ,str(path__destination) ,collision=collision ,merge=merge)

def cancel(id):
  request("cancel" ,id)
