# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Kernel - direct calls to the Linux kernel and to libsystemd, made through
ctypes, for the work that Account-Tree does on mounts, files and sessions.

  home__unmount          unmount a home mounted idmapped, as Account-Tree mounted
                        homes before Eanpi; Eanpi's homes are made and ended
                        by its server, through FileSystem.py
  list__mount_point      every mount point, from /proc/self/mountinfo
  is__mount_point        whether a path is one
  immutable__set         set or clear a directory's immutable flag
  set__session__system_uid
                        the system uids that have a login session
  inotify__watch         a descriptor the kernel makes readable when a file is
                        written, and inotify__read, what it reports
  rename__at             renameat2: a rename that refuses to replace, or that
                        exchanges two entries in one step
  flag__of               a file's inode flags, immutable and append only

Homes are mounted by Eanpi's server, through FileSystem.py. Before Eanpi,
Account-Tree mounted each home idmapped here, with open_tree, mount_setattr
and move_mount; home__unmount remains, to end such a mount when a storage
attached by an earlier version is detached.
"""

import os ,re ,ctypes ,ctypes.util ,fcntl ,struct
from pathlib import Path

LIBC = ctypes.CDLL(None ,use_errno=True)

# system call numbers; renameat2 has its own number on each architecture
SYS_renameat2 = {"x86_64": 316 ,"aarch64": 276}.get(os.uname().machine)

AT_FDCWD = -100
MNT_DETACH = 0x00000002

RENAME_NOREPLACE = 1
RENAME_EXCHANGE = 2

FS_IOC_GETFLAGS = 0x80086601
FS_IOC_SETFLAGS = 0x40086602
FS_IMMUTABLE_FL = 0x00000010
FS_APPEND_FL = 0x00000020

IN_NONBLOCK = os.O_NONBLOCK
IN_CLOEXEC = os.O_CLOEXEC
IN_CLOSE_WRITE = 0x00000008
IN_ATTRIB = 0x00000004
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_IGNORED = 0x00008000


class KernelError(Exception):
  pass


def check(result ,what):
  if result < 0:
    number = ctypes.get_errno()
    raise KernelError(f"{what}: {os.strerror(number)}")
  return result


# --------------------------------------------------------------------------------
# mounts

def home__unmount(dirp__target):
  check(LIBC.umount2(os.fsencode(str(dirp__target)) ,0) ,f"umount2 {dirp__target}")

def list__mount_point():
  """
  Every mount point on the system, from /proc/self/mountinfo, where a space
  and a few other characters in a path are written as three-digit octal escapes.
  """
  result = []
  for line in Path("/proc/self/mountinfo").read_bytes().split(b"\n"):
    field = line.split(b" ")
    if len(field) > 4:
      raw = re.sub(rb"\\([0-7]{3})" ,lambda m: bytes([int(m.group(1) ,8)]) ,field[4])
      result.append(raw.decode("utf-8" ,"replace"))
  return result

def is__mount_point(dirp__checked):
  return os.path.abspath(str(dirp__checked)) in set(list__mount_point())


# --------------------------------------------------------------------------------
# files

def immutable__set(dirp__flagged ,on):
  """
  Set or clear the immutable flag of a file or directory, as chattr +i and
  chattr -i do: an immutable file cannot be changed, renamed or deleted, even
  by root, until the flag is cleared.
  """
  fd = os.open(str(dirp__flagged) ,os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
  try:
    buffer = bytearray(struct.pack("i" ,0))
    fcntl.ioctl(fd ,FS_IOC_GETFLAGS ,buffer)
    flag = struct.unpack("i" ,buffer)[0]
    flag = (flag | FS_IMMUTABLE_FL) if on else (flag & ~FS_IMMUTABLE_FL)
    fcntl.ioctl(fd ,FS_IOC_SETFLAGS ,struct.pack("i" ,flag))
  finally:
    os.close(fd)


# --------------------------------------------------------------------------------
# sessions

def set__session__system_uid():
  """
  The system uids that have a login session, from systemd-logind through
  sd_get_uids in libsystemd. Empty where logind is not running.
  """
  name = ctypes.util.find_library("systemd") or "libsystemd.so.0"
  try:
    libsystemd = ctypes.CDLL(name)
  except OSError:
    raise KernelError("libsystemd is not available, so login sessions cannot be read")
  pointer = ctypes.POINTER(ctypes.c_uint32)()
  count = libsystemd.sd_get_uids(ctypes.byref(pointer))
  if count < 0:
    return set()
  try:
    return {pointer[i] for i in range(count)}
  finally:
    LIBC.free(pointer)


# --------------------------------------------------------------------------------
# file change notices

def inotify__watch(fpa__watched):
  """
  A descriptor on which the kernel reports changes to the file fpa__watched:
  it becomes readable once the file has been written and closed, or has
  gone. Nothing is polled: the kernel keeps the watch on the file's inode and
  queues an event on the descriptor when the file changes, so a program
  waiting on it, in select or in GLib's main loop, sleeps until then. The
  file need only be readable by the caller; its directory is not listed.
  """
  fd = check(LIBC.inotify_init1(IN_NONBLOCK | IN_CLOEXEC) ,"inotify_init1")
  try:
    check(LIBC.inotify_add_watch(fd ,os.fsencode(fpa__watched)
                                 ,IN_CLOSE_WRITE | IN_ATTRIB | IN_DELETE_SELF | IN_MOVE_SELF)
          ,f"inotify_add_watch {fpa__watched}")
  except KernelError:
    os.close(fd)
    raise
  return fd

def inotify__read(fd):
  """
  (whether the file was written ,whether the watch has ended, the file gone
  or moved) from the events queued on fd, read until none is left. An event
  is a struct inotify_event: wd, mask, cookie and len, four 32-bit words, then
  len bytes of name, which a watch on a file leaves empty.
  """
  is__written = is__ended = False
  while True:
    try:
      data = os.read(fd ,4096)
    except BlockingIOError:
      break
    if not data:
      break
    i = 0
    while i + 16 <= len(data):
      _ ,mask ,_ ,length = struct.unpack_from("iIII" ,data ,i)
      i += 16 + length
      if mask & (IN_CLOSE_WRITE | IN_ATTRIB): is__written = True
      if mask & (IN_DELETE_SELF | IN_MOVE_SELF | IN_IGNORED): is__ended = True
  return is__written ,is__ended


# --------------------------------------------------------------------------------
# renames and flags

def rename__at(dirfd__from ,name__from ,dirfd__to ,name__to ,flag):
  """
  renameat2 on entries named relative to directory descriptors. With
  RENAME_NOREPLACE it fails, EEXIST, when name__to exists, where rename would
  silently replace it; with RENAME_EXCHANGE the two entries trade places in
  one step, whatever each is, and both must exist. Neither follows a link at
  either name: a link is moved as an entry.
  """
  if SYS_renameat2 is None:
    raise KernelError(f"renameat2: no system call number known for {os.uname().machine}")
  check(LIBC.syscall(SYS_renameat2 ,dirfd__from ,os.fsencode(name__from) ,dirfd__to ,os.fsencode(name__to) ,flag)
        ,f"renameat2 {name__from} {name__to}")

def flag__of(fd):
  """
  The inode flags of an open file, as lsattr shows them; FS_IMMUTABLE_FL and
  FS_APPEND_FL are the ones that refuse a change even to the file's owner. 0
  where the file system keeps none.
  """
  buffer = bytearray(struct.pack("i" ,0))
  try:
    fcntl.ioctl(fd ,FS_IOC_GETFLAGS ,buffer)
  except OSError:
    return 0
  return struct.unpack("i" ,buffer)[0]

