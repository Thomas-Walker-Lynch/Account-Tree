# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer·Delete - deleting items of an account, for good, under the account.

  item__delete(list__fpa__item ,dirpa__home)
                     under the account: delete each item and everything below
                     it, following no link; every item is checked first, and
                     nothing is deleted when one is refused
  tree__delete(fd__parent ,name)
                     delete one entry and everything below it

Run by Transfer.delete in a process under the account, so nothing is deleted
that the account could not delete itself. A deletion goes through the
account's home, which Eanpi serves, so a transfer holding an item waits for
the deletion's requests, and the deletion for the transfer's.
"""

import os ,stat ,posixpath

import Kernel

O_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

def lstat__at(fd ,name):
  try:
    return os.stat(name ,dir_fd=fd ,follow_symlinks=False)
  except FileNotFoundError:
    return None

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
