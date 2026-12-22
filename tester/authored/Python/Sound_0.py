#!/usr/bin/env -S python3 -B
# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Sound_0

Tests of Sound.py's sound records, on a storage database and a system
database made in memory from the project's own schemas. They need no
PipeWire, no router, no gate and no privilege.

The login account owns its tree's sound. Each account has one grant box
for each end, independent of every other account's; the tree's heading for
an end is the login account's switch over the system's grant; a box on is
green, its row active, only while the heading is.

  list__below        every account below an account, depth first, each child
                     in library order followed by its own, deallocated ones
                     left out
  sound__show        the login account's rows: its own, the devices, then
                     every account of the tree; the heading is the tree's,
                     whichever account is asked for
  box independent    an account's box on is green though the boxes of the
                     accounts above it are off: no grant passes down
  heading            every box on is a dash while the heading is off, or the
                     system's grant not held, and green again with both
  owner              the login account alone changes the records: boxes,
                     permits, its own switches, volumes; another account of
                     the tree, even one above, is refused; and an account
                     other than the login account has no own switch
  device absent      a device's switch can be on while the device is not on
                     this system: a dash, full once it is here
  upgrade 7          a version 6 tree brought to version 7: each account
                     sounds as it did, the grant switch rows those its old
                     chain gave, and the old master and self switches of the
                     accounts other than the login account gone

Run from the tester role: Sound_0.py run.
"""

import sys ,os ,sqlite3
from pathlib import Path

sys.path.insert(0 ,os.path.join(os.environ.get("REPO_HOME" ,os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"../../.."))
                                ,"consumer" ,"Account_Tree"))

import Mosaic
from Mosaic import Quantifier
import Sound
import Database

UUID = "00000000-0000-4000-8000-000000000001"
LOGIN = "Thomas"
TIME = "UTC 2026-12-20 00:00:00"

# name -> (database uid ,parent name or None ,state)
TREE = {
  "Thomas": (1999999999 ,None ,"active")
  ,"Thomas·zone": (1999999998 ,"Thomas" ,"active")
  ,"Thomas·alpha": (1999999997 ,"Thomas" ,"active")
  ,"Thomas·zone·Taiwan": (1999999996 ,"Thomas·zone" ,"active")
  ,"Thomas·zone·Taiwan·Signal": (1999999995 ,"Thomas·zone·Taiwan" ,"active")
  ,"Thomas·zone·Taiwan·Claude": (1999999994 ,"Thomas·zone·Taiwan" ,"active")
  ,"Thomas·gone": (1999999993 ,"Thomas" ,"deallocated")
}
LIST__ACTIVE = [n for n ,(_ ,_ ,state) in TREE.items() if state == "active"]
SINK = "alsa_output.usb-Logitech_H390-00.analog-stereo"


def schema(name):
  with open(os.path.join(os.path.dirname(os.path.realpath(Sound.__file__)) ,name) ,encoding="utf-8") as file:
    return file.read()

def database__make(version=Sound.TREE_VERSION):
  """
  (system_db ,storage_db) in memory, holding TREE, each account mapped to a
  system account of its name, the tree configured for sound at version;
  storage_db a Database.Database, so the work functions' transactions run.
  """
  connection = sqlite3.connect(":memory:" ,isolation_level=None)
  connection.row_factory = sqlite3.Row
  connection.executescript(schema("schema_storage.sql"))
  connection.execute("INSERT INTO identity VALUES (? ,? ,NULL ,NULL ,NULL ,0 ,'' ,?)" ,(UUID ,UUID ,TIME))
  for name ,(uid ,parent ,state) in TREE.items():
    connection.execute("INSERT INTO account VALUES (? ,? ,? ,? ,? ,? ,?)"
                       ,(uid ,name ,TREE[parent][0] if parent else None ,parent ,state ,TIME ,TIME))
  connection.execute("INSERT INTO sound_tree_version(login__database_uid ,version ,made) VALUES (? ,? ,?)"
                     ,(TREE[LOGIN][0] ,version ,TIME))
  storage_db = Database.Database(connection ,Path(":memory:") ,"storage")
  system_db = sqlite3.connect(":memory:")
  system_db.row_factory = sqlite3.Row
  system_db.executescript(schema("schema_system.sql"))
  for i ,name in enumerate(LIST__ACTIVE):
    system_db.execute("INSERT INTO system_map VALUES (? ,? ,? ,? ,? ,? ,'made' ,'in use' ,? ,NULL)"
                      ,(i + 1 ,2000 + i ,2000 + i ,name ,UUID ,TREE[name][0] ,TIME))
  return system_db ,storage_db

def account(storage_db ,name):
  return Sound.row(storage_db ,"SELECT * FROM account WHERE name = ?" ,(name,))

def grant__issue(system_db):
  system_db.execute("INSERT INTO resource_grant VALUES (? ,? ,?)" ,(Sound.RESOURCE ,LOGIN ,TIME))

def execute(storage_db ,statement ,parameter=()):
  storage_db.connection.execute(statement ,list(parameter))

def box__on(storage_db ,name ,end):
  "a child account's grant box for an end, on, as permit__issue records it"
  execute(storage_db ,"INSERT INTO sound_grant_switch_end VALUES (? ,? ,?)" ,(TREE[name][0] ,end ,TIME))

def own__off(storage_db ,name ,kind ,end):
  execute(storage_db ,f"INSERT INTO sound_{kind}_off VALUES (? ,? ,?)" ,(TREE[name][0] ,end ,TIME))

def mark__grant(sound ,name ,end):
  r = next(r for r in sound["list__row"] if r["name"] == name)
  return next(m["mark"] for m in r["list__mark"] if m["permit"] == f"grant.{end}")

def is__active(system_db ,storage_db ,name ,end):
  return Sound.is__active(system_db ,storage_db ,account(storage_db ,name) ,LOGIN ,end)


def test_list__below_0(io):
  system_db ,storage_db = database__make()
  below = [a["name"] for a in Sound.list__below(storage_db ,account(storage_db ,"Thomas"))]
  below_zone = [a["name"] for a in Sound.list__below(storage_db ,account(storage_db ,"Thomas·zone"))]
  return Quantifier.all([
    below == ["Thomas·alpha" ,"Thomas·zone" ,"Thomas·zone·Taiwan" ,"Thomas·zone·Taiwan·Claude" ,"Thomas·zone·Taiwan·Signal"]
    ,below_zone == ["Thomas·zone·Taiwan" ,"Thomas·zone·Taiwan·Claude" ,"Thomas·zone·Taiwan·Signal"]
    ,Sound.list__below(storage_db ,account(storage_db ,"Thomas·alpha")) == []
  ])

def test_sound__show_0(io):
  "the login account's rows are the whole tree; the heading is the tree's, whoever is asked for"
  system_db ,storage_db = database__make()
  grant__issue(system_db)
  own__off(storage_db ,LOGIN ,"master" ,"gather")
  execute(storage_db ,"INSERT INTO sound_device_row VALUES (? ,? ,'sink' ,'H390 headset' ,?)" ,(TREE[LOGIN][0] ,SINK ,TIME))
  sound = Sound.sound__show(system_db ,storage_db ,account(storage_db ,LOGIN))
  sound_zone = Sound.sound__show(system_db ,storage_db ,account(storage_db ,"Thomas·zone"))
  heading = {"gather": {"end": "gather" ,"is__reached": True ,"is__on": False}
             ,"broadcast": {"end": "broadcast" ,"is__reached": True ,"is__on": True}}
  return Quantifier.all([
    [(r["kind"] ,r["name"]) for r in sound["list__row"]] == [
      ("account" ,"Thomas") ,("device" ,SINK) ,("account" ,"Thomas·alpha") ,("account" ,"Thomas·zone")
      ,("account" ,"Thomas·zone·Taiwan") ,("account" ,"Thomas·zone·Taiwan·Claude") ,("account" ,"Thomas·zone·Taiwan·Signal")
    ]
    ,{m["end"]: m for m in sound["list__master"]} == heading
    ,{m["end"]: m for m in sound_zone["list__master"]} == heading
  ])

def test_box_independent_0(io):
  """
  Signal's box on, with zone's and Taiwan's off: Signal is green and active;
  no grant passes down, so zone's box on or off changes nothing below it.
  """
  system_db ,storage_db = database__make()
  grant__issue(system_db)
  box__on(storage_db ,"Thomas·zone·Taiwan·Signal" ,"broadcast")
  before = Sound.sound__show(system_db ,storage_db ,account(storage_db ,LOGIN))
  box__on(storage_db ,"Thomas·zone" ,"broadcast")
  after = Sound.sound__show(system_db ,storage_db ,account(storage_db ,LOGIN))
  return Quantifier.all([
    mark__grant(before ,"Thomas·zone·Taiwan·Signal" ,"broadcast") == Sound.MARK__FULL
    ,mark__grant(before ,"Thomas·zone" ,"broadcast") == Sound.MARK__BLANK
    ,mark__grant(before ,"Thomas·zone·Taiwan" ,"broadcast") == Sound.MARK__BLANK
    ,is__active(system_db ,storage_db ,"Thomas·zone·Taiwan·Signal" ,"broadcast")
    ,not is__active(system_db ,storage_db ,"Thomas·zone·Taiwan·Signal" ,"gather")
    ,mark__grant(after ,"Thomas·zone·Taiwan·Signal" ,"broadcast") == Sound.MARK__FULL
    ,mark__grant(after ,"Thomas·zone" ,"broadcast") == Sound.MARK__FULL
    # the login account's own box is its self switch, on until turned off
    ,mark__grant(before ,LOGIN ,"broadcast") == Sound.MARK__FULL
  ])

def test_heading_0(io):
  """
  Every box on is a dash while the heading for its end is off, or while
  the system's grant is not held; green again with both. The other end is
  not touched. A permit held is a dash with its row's box.
  """
  system_db ,storage_db = database__make()
  grant__issue(system_db)
  for name in ("Thomas·zone" ,"Thomas·alpha"):
    box__on(storage_db ,name ,"gather")
    box__on(storage_db ,name ,"broadcast")
  execute(storage_db ,"INSERT INTO sound_bus(login__database_uid ,bus__number ,name ,made) VALUES (? ,1 ,'1' ,?)"
          ,(TREE[LOGIN][0] ,TIME))
  execute(storage_db ,"INSERT INTO sound_permit_bus_end VALUES (? ,1 ,'gather' ,?)" ,(TREE["Thomas·zone"][0] ,TIME))
  def show(): return Sound.sound__show(system_db ,storage_db ,account(storage_db ,LOGIN))
  def mark__permit(sound):
    r = next(r for r in sound["list__row"] if r["name"] == "Thomas·zone")
    return next(m["mark"] for m in r["list__mark"] if m["permit"] == "1.gather")
  on = show()
  own__off(storage_db ,LOGIN ,"master" ,"gather")
  heading_off = show()
  execute(storage_db ,"DELETE FROM sound_master_off")
  system_db.execute("DELETE FROM resource_grant")
  grant_none = show()
  return Quantifier.all([
    all(mark__grant(on ,n ,e) == Sound.MARK__FULL for n in (LOGIN ,"Thomas·zone" ,"Thomas·alpha") for e in Sound.LIST__END)
    ,mark__permit(on) == Sound.MARK__FULL
    ,all(mark__grant(heading_off ,n ,"gather") == Sound.MARK__GRAY for n in (LOGIN ,"Thomas·zone" ,"Thomas·alpha"))
    ,all(mark__grant(heading_off ,n ,"broadcast") == Sound.MARK__FULL for n in (LOGIN ,"Thomas·zone" ,"Thomas·alpha"))
    ,mark__permit(heading_off) == Sound.MARK__GRAY
    ,all(mark__grant(grant_none ,n ,e) == Sound.MARK__GRAY for n in (LOGIN ,"Thomas·zone" ,"Thomas·alpha") for e in Sound.LIST__END)
    ,mark__grant(grant_none ,"Thomas·zone·Taiwan" ,"gather") == Sound.MARK__BLANK
  ])

def test_owner_0(io):
  """
  The login account sets every account's box, permits and volume, and its
  own switches; zone, above Taiwan, is refused for Taiwan, and for itself;
  no account but the login account has an own switch.
  """
  system_db ,storage_db = database__make()
  login ,zone ,taiwan = (account(storage_db ,n) for n in (LOGIN ,"Thomas·zone" ,"Thomas·zone·Taiwan"))
  return Quantifier.all([
    Sound.permit_issue__problem(storage_db ,login ,taiwan ,"grant.gather") == []
    ,Sound.permit_issue__problem(storage_db ,login ,zone ,"grant.broadcast") == []
    ,Sound.permit_issue__problem(storage_db ,zone ,taiwan ,"grant.gather") != []
    ,Sound.permit_issue__problem(storage_db ,zone ,zone ,"grant.gather") != []
    ,Sound.permit_issue__problem(storage_db ,taiwan ,taiwan ,"grant.gather") != []
    # the login account's own box is its self switch, not a permit
    ,Sound.permit_issue__problem(storage_db ,login ,login ,"grant.gather") != []
    ,Sound.own_set__problem(storage_db ,login ,login ,"master.gather") == []
    ,Sound.own_set__problem(storage_db ,login ,login ,"self.broadcast") == []
    ,Sound.own_set__problem(storage_db ,zone ,zone ,"master.gather") != []
    ,Sound.own_set__problem(storage_db ,login ,zone ,"self.gather") != []
    ,Sound.account_volume__problem(storage_db ,login ,taiwan ,80 ,100) == []
    ,Sound.account_volume__problem(storage_db ,zone ,taiwan ,80 ,100) != []
    ,Sound.account_volume__problem(storage_db ,taiwan ,taiwan ,80 ,100) != []
  ])

def test_device_absent_0(io):
  """
  The login account can turn on the switch of a device not on this system;
  the cell is a dash while the device is absent, full once it is here, and
  a dash again without the system's grant.
  """
  system_db ,storage_db = database__make()
  grant__issue(system_db)
  login = account(storage_db ,LOGIN)
  execute(storage_db ,"INSERT INTO sound_device_row VALUES (? ,? ,'sink' ,'H390 headset' ,?)" ,(login["database_uid"] ,SINK ,TIME))
  problem__absent = Sound.device_issue__problem(storage_db ,login ,SINK ,"grant" ,True)
  problem__child = Sound.device_issue__problem(storage_db ,account(storage_db ,"Thomas·zone") ,SINK ,"grant" ,True)
  execute(storage_db ,"INSERT INTO sound_device_row_on VALUES (? ,? ,?)" ,(login["database_uid"] ,SINK ,TIME))
  device = Sound.list__device_row(storage_db ,login)[0]
  def mark(set__present):
    return Sound.device_row__mark(system_db ,storage_db ,login ,device ,"grant.broadcast" ,LOGIN ,set__present)
  mark__absent = mark(set())
  mark__present = mark({SINK})
  system_db.execute("DELETE FROM resource_grant")
  mark__no_grant = mark({SINK})
  return Quantifier.all([
    problem__absent == []
    ,problem__child != []
    ,mark__absent == Sound.MARK__GRAY
    ,mark__present == Sound.MARK__FULL
    ,mark__no_grant == Sound.MARK__GRAY
  ])

class LogKept:
  "a log that keeps what it is given"
  def __init__(self): self.list__line = [] ; self.list__error = []
  def line(self ,tag ,subject ,reason=None): self.list__line.append((tag ,subject ,reason))
  def error(self ,subject ,reason): self.list__error.append((subject ,reason))

def test_upgrade_7_0(io):
  """
  A version 6 tree: zone's grant switch on for both ends and its master
  switch off for gather, Taiwan's and Claude's switches on, Signal's on and
  its self switch off for broadcast, alpha's off, the login account's self
  switch off for gather. Brought to version 7, each account and end is
  active exactly when it was, the grant switch rows are those, the master
  and self switches of the accounts other than the login account are gone,
  and the login account's are kept.
  """
  system_db ,storage_db = database__make(version=6)
  grant__issue(system_db)
  for name in ("Thomas·zone" ,"Thomas·zone·Taiwan" ,"Thomas·zone·Taiwan·Claude" ,"Thomas·zone·Taiwan·Signal"):
    for end in Sound.LIST__END: box__on(storage_db ,name ,end)
  own__off(storage_db ,"Thomas·zone" ,"master" ,"gather")
  own__off(storage_db ,"Thomas·zone·Taiwan·Signal" ,"self" ,"broadcast")
  own__off(storage_db ,LOGIN ,"self" ,"gather")
  before = {(n ,e): Sound.is__active_v6(storage_db ,account(storage_db ,n) ,e) for n in LIST__ACTIVE for e in Sound.LIST__END}
  log = LogKept()
  is__done = Sound.tree__upgrade(storage_db ,account(storage_db ,LOGIN) ,log ,False)
  after = {(n ,e): is__active(system_db ,storage_db ,n ,e) for n in LIST__ACTIVE for e in Sound.LIST__END}
  list__switch = sorted((r["database_uid"] ,r["bus_end"]) for r in Sound.rows(storage_db ,"SELECT * FROM sound_grant_switch_end"))
  list__off = sorted((r["database_uid"] ,r["bus_end"]) for t in ("sound_master_off" ,"sound_self_off")
                     for r in Sound.rows(storage_db ,f"SELECT * FROM {t}"))
  return Quantifier.all([
    is__done
    ,Sound.tree__version(storage_db ,account(storage_db ,LOGIN)) == 7
    ,before == after
    ,after[("Thomas·zone" ,"gather")] is False and after[("Thomas·zone" ,"broadcast")] is True
    ,after[("Thomas·zone·Taiwan·Signal" ,"broadcast")] is False
    ,after[("Thomas·zone·Taiwan·Claude" ,"broadcast")] is True
    ,after[(LOGIN ,"gather")] is False and after[(LOGIN ,"broadcast")] is True
    ,list__switch == sorted([(TREE["Thomas·zone"][0] ,"broadcast") ,(TREE["Thomas·zone·Taiwan"][0] ,"broadcast")
                             ,(TREE["Thomas·zone·Taiwan·Claude"][0] ,"broadcast")])
    ,list__off == [(TREE[LOGIN][0] ,"gather")]
    ,log.list__error == []
    # a second time, nothing to do
    ,Sound.tree__upgrade(storage_db ,account(storage_db ,LOGIN) ,log ,False)
    ,sum(1 for tag ,_ ,_ in log.list__line if tag == "upgraded") == 1
  ])


if __name__ == "__main__":
  sys.exit(Mosaic.Testbench.CLI(sys.modules[__name__]))
