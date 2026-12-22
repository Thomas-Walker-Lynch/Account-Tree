#!/usr/bin/env -S python3 -B
# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
ChildAccount·Rename_0

Tests of renaming an account, on a storage database, a system database and
an account-data directory made in a temporary directory from the project's own
schemas. They need no gate, no Eanpi and no privilege: the rows of the system
map are those of a storage unplugged and plugged in again, for which the
rename changes the databases and the homes, and no system account.

  name__record     the new names of an account and of those below it, and of
                   their parents, with the name each had; no other account's
  rename__finish   the homes and the system map brought to those names, with
                   the limits and saved groups; run again, nothing left to do;
                   both databases' records still verify
  back             the old names recorded again and everything back to them
  other names      a name the administrator chose, and one given to a new
                   account since, are left as they are
  taken            a new name another account of the system map has: refused,
                   the old name kept

Run from the tester role: ChildAccount·Rename_0.py run.
"""

import sys ,os ,tempfile
from pathlib import Path

sys.path.insert(0 ,os.path.join(os.environ.get("REPO_HOME" ,os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"../../.."))
                                ,"consumer" ,"Account_Tree"))

import Mosaic
from Mosaic import Quantifier
import Database
import ChildAccount·Rename as Rename

# names no system account of the tester's machine has
LOGIN = "Rename-test"
TIME = "2026-12-22 00:00:00Z"
# name -> (database uid ,parent's name)
TREE = {
  LOGIN: (1999999999 ,None)
  ,f"{LOGIN}·zone": (1999999998 ,LOGIN)
  ,f"{LOGIN}·zone·Taiwan": (1999999997 ,f"{LOGIN}·zone")
  ,f"{LOGIN}·zone-other": (1999999996 ,LOGIN)
}
OLD ,NEW = f"{LOGIN}·zone" ,f"{LOGIN}·Zone"


class LogSilent:
  "a log that keeps its errors and prints nothing"
  def __init__(self): self.count_of__error = 0; self.list__tag = []
  def line(self ,tag ,subject ,reason=None): self.list__tag.append(tag)
  def error(self ,subject ,reason): self.count_of__error += 1


def database__make(dirpa ,map__name=None):
  "(system_db ,storage_db ,the Account-Tree directory) holding TREE, its homes made; map__name gives a system account another name"
  dirpa__Account_Tree = Path(dirpa) / "home" / "Account-Tree"
  dirpa__data = Database.dirp__account_data(dirpa__Account_Tree)
  dirpa__data.mkdir(parents=True)
  storage_db = Database.Database.make(dirpa__Account_Tree / "database.sqlite3" ,"storage")
  system_db = Database.Database.make(Path(dirpa) / "system.sqlite3" ,"system")
  with storage_db.transaction("make the tree") as t:
    for name ,(uid ,parent) in TREE.items():
      t.execute("INSERT INTO account VALUES (? ,? ,? ,? ,'active' ,? ,?)"
                ,(uid ,name ,TREE[parent][0] if parent else None ,parent ,TIME ,TIME))
  with system_db.transaction("map the tree") as t:
    for name ,(uid ,_) in TREE.items():
      t.execute("INSERT INTO system_map(system_account__name ,database_uuid ,database_uid ,origin ,state ,mapped)"
                " VALUES (? ,? ,? ,'made' ,'unplugged' ,?)" ,((map__name or {}).get(name ,name) ,storage_db.uuid() ,uid ,TIME))
    t.execute("INSERT INTO account_limit VALUES (? ,7)" ,(OLD,))
    t.execute("INSERT INTO system_account__saved_group VALUES (? ,? ,?)" ,(storage_db.uuid() ,TREE[f"{LOGIN}·zone-other"][0] ,OLD))
  for name in TREE:
    (dirpa__data / name).mkdir()
    (dirpa__data / name / "mark").write_text(name)
  return system_db ,storage_db ,dirpa__Account_Tree

def branch(storage_db ,name):
  return Rename.list__account_with_below(storage_db ,storage_db.row("SELECT * FROM account WHERE name = ?" ,(name,)))

def map__storage(storage_db):
  return {r["database_uid"]: (r["name"] ,r["parent_name"]) for r in storage_db.rows("SELECT * FROM account")}

def map__system(system_db):
  return {r["database_uid"]: r["system_account__name"] for r in system_db.rows("SELECT * FROM system_map")}

def map__home(dirpa__Account_Tree):
  "the name each home has now -> the name it was made under"
  return {p.name: (p / "mark").read_text() for p in Database.dirp__account_data(dirpa__Account_Tree).iterdir()}

RENAMED = {1999999999: LOGIN ,1999999998: NEW ,1999999997: f"{NEW}·Taiwan" ,1999999996: f"{LOGIN}·zone-other"}
SAME = {uid: name for name ,(uid ,_) in TREE.items()}


def test_name__record_0(io):
  with tempfile.TemporaryDirectory() as dirpa:
    _ ,storage_db ,_ = database__make(dirpa)
    Rename.name__record(storage_db ,branch(storage_db ,OLD) ,OLD ,NEW)
    return Quantifier.all([
      map__storage(storage_db) == {1999999999: (LOGIN ,None) ,1999999998: (NEW ,LOGIN) ,1999999997: (f"{NEW}·Taiwan" ,NEW)
                                   ,1999999996: (f"{LOGIN}·zone-other" ,LOGIN)}
      ,Rename.list__name_before(storage_db ,1999999997) == [f"{OLD}·Taiwan"]
      ,Rename.list__name_before(storage_db ,1999999996) == []
      ,storage_db.verify() == []
    ])

def test_rename__finish_0(io):
  with tempfile.TemporaryDirectory() as dirpa:
    system_db ,storage_db ,dirpa__Account_Tree = database__make(dirpa)
    Rename.name__record(storage_db ,branch(storage_db ,OLD) ,OLD ,NEW)
    log ,log__again = LogSilent() ,LogSilent()
    is__done = Rename.rename__finish(system_db ,storage_db ,dirpa__Account_Tree ,log ,False)
    is__again = Rename.rename__finish(system_db ,storage_db ,dirpa__Account_Tree ,log__again ,False)
    return Quantifier.all([
      is__done is True ,is__again is True ,log.count_of__error == 0
      ,map__system(system_db) == RENAMED
      ,map__home(dirpa__Account_Tree) == {LOGIN: LOGIN ,NEW: OLD ,f"{NEW}·Taiwan": f"{OLD}·Taiwan" ,f"{LOGIN}·zone-other": f"{LOGIN}·zone-other"}
      ,[tuple(r) for r in system_db.rows("SELECT * FROM account_limit")] == [(NEW ,7)]
      ,[r["group_name"] for r in system_db.rows("SELECT group_name FROM system_account__saved_group")] == [NEW]
      ,log__again.list__tag == []
      ,system_db.verify() == [] ,storage_db.verify() == []
    ])

def test_back_0(io):
  with tempfile.TemporaryDirectory() as dirpa:
    system_db ,storage_db ,dirpa__Account_Tree = database__make(dirpa)
    for name ,name__new in ((OLD ,NEW) ,(NEW ,OLD)):
      Rename.name__record(storage_db ,branch(storage_db ,name) ,name ,name__new)
      Rename.rename__finish(system_db ,storage_db ,dirpa__Account_Tree ,LogSilent() ,False)
    return Quantifier.all([
      map__system(system_db) == SAME
      ,map__home(dirpa__Account_Tree) == {name: name for name in TREE}
      ,{uid: name for uid ,(name ,_) in map__storage(storage_db).items()} == SAME
    ])

def test_other_name_0(io):
  "zone·Taiwan is Rename-test-own here by the administrator's choice; and zone's old name goes to a new account"
  with tempfile.TemporaryDirectory() as dirpa:
    system_db ,storage_db ,dirpa__Account_Tree = database__make(dirpa ,{f"{OLD}·Taiwan": f"{LOGIN}-own"})
    Rename.name__record(storage_db ,branch(storage_db ,OLD) ,OLD ,NEW)
    is__done = Rename.rename__finish(system_db ,storage_db ,dirpa__Account_Tree ,LogSilent() ,False)
    # a new account given the old name, with a home of its own
    with storage_db.transaction("make another") as t:
      t.execute("INSERT INTO account VALUES (1999999995 ,? ,1999999999 ,? ,'active' ,? ,?)" ,(OLD ,LOGIN ,TIME ,TIME))
    (Database.dirp__account_data(dirpa__Account_Tree) / OLD).mkdir()
    (Database.dirp__account_data(dirpa__Account_Tree) / OLD / "mark").write_text("another")
    is__again = Rename.rename__finish(system_db ,storage_db ,dirpa__Account_Tree ,LogSilent() ,False)
    home = map__home(dirpa__Account_Tree)
    return Quantifier.all([
      is__done is True ,is__again is True
      ,map__system(system_db) == {**RENAMED ,1999999997: f"{LOGIN}-own"}
      ,home[OLD] == "another" ,home[NEW] == OLD
    ])

def test_taken_0(io):
  "the login account's row stands in for an account of another storage that has the new name here already"
  with tempfile.TemporaryDirectory() as dirpa:
    system_db ,storage_db ,dirpa__Account_Tree = database__make(dirpa ,{LOGIN: NEW})
    Rename.name__record(storage_db ,branch(storage_db ,OLD) ,OLD ,NEW)
    log = LogSilent()
    is__done = Rename.rename__finish(system_db ,storage_db ,dirpa__Account_Tree ,log ,False)
    name = map__system(system_db)
    return Quantifier.all([
      is__done is False ,log.count_of__error == 1
      ,name[1999999998] == OLD                       # keeps the name it has here
      ,name[1999999997] == f"{NEW}·Taiwan"           # the others are done
      ,name[1999999999] == NEW
    ])


if __name__ == "__main__":
  sys.exit(Mosaic.Testbench.CLI(sys.modules[__name__]))
