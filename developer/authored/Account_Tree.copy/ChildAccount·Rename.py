# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
ChildAccount·Rename - giving a child account another short name, and with it
every account below it, whose names begin with its own.

  child__rename   rename an account and the accounts below it, on its storage
                  and on this system
  rename__finish  bring the homes of a storage, and this system's accounts for
                  it, to the names the storage records; run by child__rename
                  and, for what another system renamed or an interruption
                  left, by attach

An account's name is the name of its home in account-data/, of its system
account, of that account's own group and of its mount point, /home/<name>. The
storage database is the authority: child__rename records the new names there
first, with a row of account_rename for each account saying which name it had,
and everything else follows from that record. So:

  another system    keeps the old name in its system map until the storage is
                    attached there; attach finds the old name in
                    account_rename and gives the system account the new one.
  an interruption   leaves some accounts brought to the new name and some not;
                    the next attach brings the rest.
  a failure         is taken back by recording the old names again, and
                    bringing everything to those in the same way.

A name an administrator gave a system account on purpose, unlike its storage
account's, is not one the storage account had since the two were mapped, so it
is left as it is.

What is not renamed: an absolute path a program wrote into a file, such as
/home/<old name>/workspace in a program's settings. The person is told so
before the rename is asked for.
"""

import os

import AccountsService
from AccountsService import AccountsServiceError
import Database
import FileSystem
import Kernel
import Notice
import SameAccount
import Storage
import StoragePlug
import SystemAccount as sa
from Common import SEPARATOR ,DIRPA__HOME ,act ,valid_name ,dirpa__Account_Tree ,delete_mount_point
import ChildAccount


# --------------------------------------------------------------------------------
# names

def name__after(name ,name__old ,name__new):
  "the name an account named name has once name__old, it or an account above it, is named name__new"
  return name__new + name[len(name__old):]

def list__account_with_below(storage_db ,account):
  "account and every account below it that is not deallocated, each before those below it"
  result = [account]
  for child in storage_db.rows("SELECT * FROM account WHERE parent__database_uid = ? AND state != 'deallocated' ORDER BY name"
                               ,(account["database_uid"],)):
    result += list__account_with_below(storage_db ,child)
  return result

def list__name_before(storage_db ,database_uid ,since=""):
  "the names a storage account had before a rename made at since or later, the last first"
  return [r["name__before"] for r in storage_db.rows(
    "SELECT name__before FROM account_rename WHERE database_uid = ? AND renamed >= ? ORDER BY id DESC" ,(database_uid ,since))]


# --------------------------------------------------------------------------------
# the checks

def rename__problem(system_db ,storage_db ,dirpa__Account_Tree_ ,account ,name__new):
  """
  Everything that keeps account and the accounts below it from being given
  name__new in place of its name, as a list of messages; empty when nothing
  does. Reads, and changes nothing.
  """
  name__old = account["name"]
  list__problem = []
  if name__new == name__old:
    return [f"{name__old} has that name already"]
  if account["parent__database_uid"] is None:
    return [f"{name__old} is a login account, or its parent is on another storage; it is not renamed here"]
  list__account = list__account_with_below(storage_db ,account)
  set__uid = {a["database_uid"] for a in list__account}
  for a in list__account:
    old ,new = a["name"] ,name__after(a["name"] ,name__old ,name__new)
    problem = valid_name(new)
    if problem:
      list__problem.append(f"{new}: {problem}"); continue
    if storage_db.row("SELECT 1 FROM account WHERE name = ?" ,(new,)) or (Database.dirp__account_data(dirpa__Account_Tree_) / new).exists():
      list__problem.append(f"{new} is on the storage already")
    if sa.system_account(new) or sa.system_group(new) or os.path.lexists(DIRPA__HOME / new) or system_db.row(
        "SELECT 1 FROM system_map WHERE system_account__name = ? AND state IN ('in use' ,'unplugged')" ,(new,)):
      list__problem.append(f"{new} is on this system already")
    row = system_db.row("SELECT * FROM system_map WHERE database_uuid = ? AND database_uid = ? AND state = 'in use'"
                        ,(storage_db.uuid() ,a["database_uid"]))
    if row is None: continue
    if row["system_account__name"] != old:
      list__problem.append(f"{old} has the name {row['system_account__name']} on this system;"
                           " only an account whose two names are the same is renamed"); continue
    dirpa__target = DIRPA__HOME / old
    if a["state"] == "active" and not FileSystem.is__served(dirpa__target ,Database.dirp__account_data(dirpa__Account_Tree_) / old):
      list__problem.append(f"the home of {old} is not mounted, served by Eanpi, so it is not known to be at rest")
  # an account below it that is kept elsewhere would be left with no parent
  for entry in sa.list__system_account():
    if not entry.pw_name.startswith(name__old + SEPARATOR): continue
    row = system_db.row("SELECT * FROM system_map WHERE system_account__name = ? AND state = 'in use'" ,(entry.pw_name,))
    if row is None or row["database_uuid"] != storage_db.uuid() or row["database_uid"] not in set__uid:
      list__problem.append(f"{entry.pw_name} is below it by name, and is not an account of its storage")
  return list__problem


# --------------------------------------------------------------------------------
# rename

def child__rename(name ,short_name ,log ,preview):
  """
  Give the account name the short name short_name, and every account below
  it the name that follows. The processes of each are ended first, as a
  running program holds its home and knows it by its path. Returns True when
  it was done, or would be; when a step fails, what was done is taken back,
  the homes are mounted again, and False is returned.
  """
  if SEPARATOR in short_name:
    log.error(short_name ,f"a short name holds no '{SEPARATOR}'"); return False
  with StoragePlug.Lock():
    found = ChildAccount.account__in_use(name ,log)
    if found is None: return False
    system_db ,_ ,dirpa__root ,storage_db ,account = found
    if account["name"] != name:
      log.error(name ,f"its storage account is named {account['name']}; only an account whose two names are the same is renamed"); return False
    if account["state"] != "active":
      log.error(name ,f"is {account['state']}"); return False
    name__new = name.rsplit(SEPARATOR ,1)[0] + SEPARATOR + short_name
    dirpa__Account_Tree_ = dirpa__Account_Tree(dirpa__root)
    list__problem = rename__problem(system_db ,storage_db ,dirpa__Account_Tree_ ,account ,name__new)
    if list__problem:
      for problem in list__problem: log.error(name ,problem)
      return False

    list__account = list__account_with_below(storage_db ,account)
    list__row = [r for r in (system_db.row("SELECT * FROM system_map WHERE database_uuid = ? AND database_uid = ? AND state = 'in use'"
                                           ,(storage_db.uuid() ,a["database_uid"])) for a in list__account) if r is not None]
    import Sound   # here, as Sound imports ChildAccount
    login = Sound.login__of(storage_db ,account)

    count_of__error = log.count_of__error
    StoragePlug.process__end([r["system_uid"] for r in list__row] ,log ,preview)
    is__done = log.count_of__error == count_of__error
    # each account after those below it, so no mount point goes before what is in it
    for r in reversed(list__row):
      if not is__done: break
      is__done = Sound.fifo__remove(r["system_account__name"] ,log ,preview) and home__release(r ,dirpa__Account_Tree_ ,log ,preview)
    if preview:
      for a in list__account:
        log.line("renamed" ,a["name"] ,f"to {name__after(a['name'] ,name ,name__new)}: its home, its system account and its group")
      return is__done

    is__recorded = False
    if is__done:
      name__record(storage_db ,list__account ,name ,name__new)
      is__recorded = True
      is__done = rename__finish(system_db ,storage_db ,dirpa__Account_Tree_ ,log ,False)
    if is__recorded and not is__done:
      # the same record and the same function, to the names of before
      log.line("undoing" ,name__new ,f"a step failed; the accounts are given their names of before")
      name__record(storage_db ,list__account_with_below(storage_db ,storage_db.row(
        "SELECT * FROM account WHERE database_uid = ?" ,(account["database_uid"],))) ,name__new ,name)
      if not rename__finish(system_db ,storage_db ,dirpa__Account_Tree_ ,log ,False):
        log.error(name ,"not everything could be taken back; Account-Tree_admin attach finishes it")

    # mount every home again, under the name it now has
    for r in list__row:
      row = system_db.row("SELECT * FROM system_map WHERE id = ?" ,(r["id"],))
      Storage.attach_account(dirpa__Account_Tree_ ,storage_db ,row ,log ,False)
    if login is not None and Sound.is__configured(storage_db ,login):
      Sound.fifo__sync(system_db ,storage_db ,login ,log ,False)     # and gives the notice
    else:
      Notice.notice__give(Notice.login__of_name(name) ,log ,False)
    if not is__done: return False
    log.line("renamed" ,name ,f"to {name__new}" + ("" if len(list__account) == 1 else
             f", and the {len(list__account) - 1} below it with it"))
    # renamed all the same: what is wrong now, such as a home that would not mount, was logged
    return True

def home__release(row ,dirpa__Account_Tree_ ,log ,preview):
  "unmount the home of a system map row, and delete its mount point; False when it could not be"
  name = row["system_account__name"]
  dirpa__target = DIRPA__HOME / name
  dirpa__source = Database.dirp__account_data(dirpa__Account_Tree_) / name
  if SameAccount.is__home_mounted(dirpa__target ,dirpa__source):
    if not act(log ,preview ,str(dirpa__target) ,SameAccount.home__unmount ,dirpa__target ,dirpa__source): return False
    log.line("unmounted" ,str(dirpa__target))
  delete_mount_point(dirpa__target ,log ,preview)
  return True

def name__record(storage_db ,list__account ,name__old ,name__new):
  """
  Record in one transaction the names list__account has once name__old, the
  first of them, is named name__new, the names of their parents, and what
  each was named before.
  """
  stamp = Database.now()
  with storage_db.transaction(f"rename {name__old} to {name__new}, with the {len(list__account) - 1} accounts below it") as t:
    for a in list__account:
      new = name__after(a["name"] ,name__old ,name__new)
      parent_name = a["parent_name"]
      if a["name"] != name__old: parent_name = name__after(parent_name ,name__old ,name__new)
      t.execute("UPDATE account SET name = ? ,parent_name = ? ,changed = ? WHERE database_uid = ?"
                ,(new ,parent_name ,stamp ,a["database_uid"]))
      t.execute("INSERT INTO account_rename(database_uid ,name__before ,name ,renamed) VALUES (? ,? ,? ,?)"
                ,(a["database_uid"] ,a["name"] ,new ,stamp))


# --------------------------------------------------------------------------------
# bringing the homes and this system to the names the storage records

def rename__finish(system_db ,storage_db ,dirpa__Account_Tree_ ,log ,preview):
  """
  For each account of the storage that was renamed: move its home in
  account-data/ to its name, when it is still under one it had before; and
  when this system's account for it carries such a name, rename the system
  account and its group, or, for a storage's accounts not made again yet
  after an unplug, the row of the system map they are made from. Nothing is
  done for an account already brought to its name. Returns False when one
  could not be, having logged why; the others are done.
  """
  is__done = True
  list__pending = []
  for a in storage_db.rows("SELECT * FROM account WHERE state != 'deallocated' AND database_uid IN"
                           " (SELECT database_uid FROM account_rename) ORDER BY name"):
    is__done = home__finish(storage_db ,dirpa__Account_Tree_ ,a ,log ,preview) and is__done
    row = system_db.row("SELECT * FROM system_map WHERE database_uuid = ? AND database_uid = ? AND state IN ('in use' ,'unplugged')"
                        ,(storage_db.uuid() ,a["database_uid"]))
    if row is None: continue
    name__here = row["system_account__name"]
    if row["state"] == "in use":
      # interrupted between the two, /etc/passwd is ahead of the system map
      entry = sa.system_account__by_system_uid(row["system_uid"])
      if entry is not None and name__here == a["name"]: name__here = entry.pw_name
    if name__here != a["name"] and name__here in list__name_before(storage_db ,a["database_uid"] ,row["mapped"]):
      list__pending.append((row ,a["name"]))
  # one whose name is held by another still to be renamed waits for it
  while list__pending:
    ready = next(((row ,new) for row ,new in list__pending if name__taken_by(system_db ,row ,new) is None) ,None)
    if ready is None:
      for row ,new in list__pending:
        log.error(row["system_account__name"] ,f"renamed {new} on its storage, and keeps its name on this system: "
                  + name__taken_by(system_db ,row ,new))
      return False
    list__pending.remove(ready)
    is__done = system_side__rename(system_db ,*ready ,log ,preview) and is__done
  return is__done

def home__finish(storage_db ,dirpa__Account_Tree_ ,account ,log ,preview):
  "move the home of a renamed account from the name it had to the one it has; True when it is there, or was never here"
  dirpa__data = Database.dirp__account_data(dirpa__Account_Tree_)
  dirpa__home = dirpa__data / account["name"]
  if os.path.lexists(dirpa__home): return True
  for name__before in list__name_before(storage_db ,account["database_uid"]):
    dirpa__before = dirpa__data / name__before
    # the name can have been given to another account since, with a home of its own
    if storage_db.row("SELECT 1 FROM account WHERE name = ?" ,(name__before,)) or not dirpa__before.is_dir(): continue
    if not act(log ,preview ,str(dirpa__before) ,os.rename ,dirpa__before ,dirpa__home): return False
    log.line("moved" ,str(dirpa__before) ,f"to {dirpa__home}")
    return True
  return True

def name__taken_by(system_db ,row ,name__new):
  "what on this system has name__new and is not the account of row, or None"
  entry = sa.system_account(name__new)
  if entry is not None and entry.pw_uid != row["system_uid"]:
    return f"there is a system account {name__new} here"
  group = sa.system_group(name__new)
  if group is not None and group.gr_gid != row["system_gid"]:
    return f"there is a system group {name__new} here"
  if system_db.row("SELECT 1 FROM system_map WHERE system_account__name = ? AND state IN ('in use' ,'unplugged') AND id != ?"
                   ,(name__new ,row["id"])):
    return f"the system map has another account named {name__new}"
  return None

def system_side__rename(system_db ,row ,name__new ,log ,preview):
  """
  Give the system account of row, its group, the files named for it, and
  what the system database keeps by its name, the name name__new. For a row
  unplugged there is no system account: only the database is changed.
  """
  name__old = row["system_account__name"]
  if row["state"] == "in use":
    if Kernel.is__mount_point(DIRPA__HOME / name__old):
      log.error(name__old ,f"renamed {name__new} on its storage, and its home is mounted here under its old name;"
                " detach the storage and attach it again to rename it here"); return False
    delete_mount_point(DIRPA__HOME / name__old ,log ,preview)
    # accounts-daemon reads the file as it loads the account, so it is there first
    named_file__rename(name__old ,name__new ,log ,preview)
    if not preview:
      try:
        AccountsService.is__hidden__set(name__new ,SameAccount.is__child_account(name__new))
      except AccountsServiceError as error:
        log.line("warning" ,name__new ,f"{error}; the login screen may not show it as it should")
    if sa.system_account(name__old) is not None:
      if not act(log ,preview ,name__old ,sa.system_account__rename ,name__old ,name__new):
        named_file__rename(name__new ,name__old ,log ,preview)
        return False
    group = sa.system_group(name__old)
    if group is not None and group.gr_gid == row["system_gid"]:
      if not act(log ,preview ,name__old ,sa.own_name__rename ,name__old ,name__new): return False
    log.line("renamed system account" ,name__old ,f"to {name__new}, with its group and its home, {DIRPA__HOME / name__new}")
  with system_db.transaction(f"{name__old} is named {name__new}" ,preview) as t:
    t.execute("UPDATE system_map SET system_account__name = ? WHERE id = ?" ,(name__new ,row["id"]))
    if system_db.row("SELECT 1 FROM account_limit WHERE system_account__name = ?" ,(name__old,)):
      t.execute("DELETE FROM account_limit WHERE system_account__name = ?" ,(name__new,))
      t.execute("UPDATE account_limit SET system_account__name = ? WHERE system_account__name = ?" ,(name__new ,name__old))
    # its group, where another account's saved groups name it
    t.execute("UPDATE OR REPLACE system_account__saved_group SET group_name = ? WHERE group_name = ?" ,(name__new ,name__old))
  if row["state"] == "unplugged":
    log.line("renamed" ,name__old ,f"to {name__new} in the system map, as its storage records")
  return True

def named_file__rename(name__old ,name__new ,log ,preview):
  "rename the files this system names for the account, which SameAccount.local_file__delete lists; one not renamed is logged"
  list__dirpa = list(SameAccount.LIST__DIRPA__BY_NAME + SameAccount.DIRPA__ACCOUNTS_SERVICE__ICON)
  dirpa__user = AccountsService.dirp__user()
  if dirpa__user is not None: list__dirpa.append(dirpa__user)
  for dirpa in list__dirpa:
    if os.path.lexists(dirpa / name__old) and not os.path.lexists(dirpa / name__new):
      act(log ,preview ,str(dirpa / name__old) ,os.rename ,dirpa / name__old ,dirpa / name__new)
