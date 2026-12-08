# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Share·File - opening items of an account's home to the accounts it shares with

A share makes the member a member of the sharing account's own group; the
member then reaches what the sharing account gives its group. These
functions give it, or take it back, for chosen items, and run in a process
under the sharing account, through Transfer.under: they change permission
bits of files the account owns, which the account itself is allowed to do,
and nothing else.

  group__open   each item becomes readable by the group: a file read, and
                search too when its owner can execute it; a directory read
                and search, and so everything below it. Each directory from
                the home down to the item gets search alone, so a member
                can pass through to the item without listing what else is
                there.
  group__close  each item, and everything below it, loses every group bit.
                The directories above keep their search bit: a directory
                with search alone shows nothing it holds.

A link is never followed and its bits are not changed: chmod would act on
what it leads to. Group permission is not per member: an item open to the
group is readable by every account the owner shares with.

Giving a directory search lets members reach whatever in it already has
group permission, and a file made under the usual umask, 022, is readable
by its group. group__open names each such entry of a directory it gave
search to; an account that shares keeps its other files from the group
with a umask of 027 or 077, or by unsharing them.
"""

import os ,stat

def inside__problem(dirpa__home ,dirpa__item):
  """
  None when the item is below the home, reached through no link, and is
  not a link itself; otherwise what is wrong.
  """
  home = os.path.realpath(dirpa__home)
  if not dirpa__item.startswith(home + "/"):
    return f"not in the home {home}"
  if os.path.realpath(os.path.dirname(dirpa__item)) != os.path.dirname(dirpa__item):
    return "reached through a symbolic link, which is not followed"
  if os.path.islink(dirpa__item):
    return "a link; give what it leads to"
  if not os.path.lexists(dirpa__item):
    return "not there"
  return None

def list__problem(dirpa__home ,list__dirpa__item):
  "(item ,what is wrong) for each item that cannot be opened or closed; checked before any is changed"
  result = []
  for dirpa__item in list__dirpa__item:
    problem = inside__problem(dirpa__home ,dirpa__item)
    if problem:
      result.append((dirpa__item ,problem))
  return result

def mode__open(st):
  "the mode an item has once open to the group"
  mode = stat.S_IMODE(st.st_mode)
  if stat.S_ISDIR(st.st_mode):
    return mode | stat.S_IRGRP | stat.S_IXGRP
  mode |= stat.S_IRGRP
  if mode & stat.S_IXUSR:
    mode |= stat.S_IXGRP
  return mode

def tree__chmod(dirpa__item ,function__mode):
  """
  Give the item, and everything below it when it is a directory, the mode
  function__mode makes of its stat; links are passed over. Returns the
  number of entries changed.
  """
  count = 0
  st = os.lstat(dirpa__item)
  if stat.S_ISLNK(st.st_mode):
    return 0
  mode = function__mode(st)
  if mode != stat.S_IMODE(st.st_mode):
    os.chmod(dirpa__item ,mode)
    count += 1
  if stat.S_ISDIR(st.st_mode):
    for dirpa__parent ,list__dirn ,list__filen in os.walk(dirpa__item):
      for name in list__dirn + list__filen:
        fpa = os.path.join(dirpa__parent ,name)
        st = os.lstat(fpa)
        if stat.S_ISLNK(st.st_mode):
          continue
        mode = function__mode(st)
        if mode != stat.S_IMODE(st.st_mode):
          os.chmod(fpa ,mode)
          count += 1
  return count

def group__open(dirpa__home ,list__dirpa__item):
  """
  Open each item to the group. Returns a list of (item ,what was done) for
  the caller to log; an item that cannot be opened is reported, the others
  are opened.
  """
  home = os.path.realpath(dirpa__home)
  result = []
  for dirpa__item in list__dirpa__item:
    problem = inside__problem(home ,dirpa__item)
    if problem:
      result.append((dirpa__item ,"not opened: " + problem)); continue
    # search on the home and each directory between it and the item
    dirpa = home
    list__searched = []
    for part in os.path.relpath(os.path.dirname(dirpa__item) ,home).split("/"):
      if part != ".":
        dirpa = os.path.join(dirpa ,part)
      st = os.lstat(dirpa)
      if not st.st_mode & stat.S_IXGRP:
        os.chmod(dirpa ,stat.S_IMODE(st.st_mode) | stat.S_IXGRP)
        list__searched.append(dirpa)
    count = tree__chmod(dirpa__item ,mode__open)
    what = f"open to the group: {count} entries changed"
    if list__searched:
      what += ", search given to " + ", ".join(list__searched)
      list__exposed = exposed(list__searched ,dirpa__item)
      if list__exposed:
        what += ("; these had group permission already and members now reach them too: "
                 + ", ".join(list__exposed[:EXPOSED__SHOWN])
                 + (f" and {len(list__exposed) - EXPOSED__SHOWN} more" if len(list__exposed) > EXPOSED__SHOWN else ""))
    result.append((dirpa__item ,what))
  return result

# how many of the entries exposed are named in a report
EXPOSED__SHOWN = 12

def exposed(list__dirpa__searched ,dirpa__item):
  """
  The entries of the directories just given search, other than the way to
  the item, that have a group permission: a member, passing through, now
  reaches them, and below each one whatever its own group permissions let
  through. A file made under the usual umask, 022, is readable by its group,
  so a home made searchable can open more than the item asked for.
  """
  list__exposed = []
  for dirpa in list__dirpa__searched:
    try:
      list__name = sorted(os.listdir(dirpa))
    except OSError:
      continue
    for name in list__name:
      fpa = os.path.join(dirpa ,name)
      if dirpa__item == fpa or dirpa__item.startswith(fpa + "/"):
        continue
      try:
        st = os.lstat(fpa)
      except OSError:
        continue
      if not stat.S_ISLNK(st.st_mode) and st.st_mode & stat.S_IRWXG:
        list__exposed.append(fpa)
  return list__exposed

def group__close(dirpa__home ,list__dirpa__item):
  "Take every group bit from each item and everything below it; returns (item ,what was done) for each"
  home = os.path.realpath(dirpa__home)
  result = []
  for dirpa__item in list__dirpa__item:
    problem = inside__problem(home ,dirpa__item)
    if problem:
      result.append((dirpa__item ,"not closed: " + problem)); continue
    count = tree__chmod(dirpa__item ,lambda st: stat.S_IMODE(st.st_mode) & ~stat.S_IRWXG)
    result.append((dirpa__item ,f"closed to the group: {count} entries changed"))
  return result
