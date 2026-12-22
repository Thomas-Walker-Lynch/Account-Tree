# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Sound - the sound of an account tree: its buses, and the switches and
permits that connect accounts and devices to them. See
document/design_audio.html.

The login account at the top of a tree is its hub, and owns the tree's
sound: it alone opens the Sound window and changes the sound records, every
account of the tree is a row of its one patch panel, and no other account
has a Sound window. A bus is a summing node in the hub, named by its
number, with a gather end and a broadcast end. An account is connected as
a whole: every program of it plays into its gasket's gather node and hears
its gasket's broadcast node, and the hub links those, through the
account's two FIFOs, to the bus ends the account has in force. The hub's
devices are rows of the patch panel, a sink on broadcast ends and a source
on gather ends. What reaches a bus is decided by:

  grant           a login account's grant of sound, which the system
                  issues and revokes, recorded in the system database's
                  resource_grant
  heading         the login account's switch for each end over the
                  system's grant: the box before each matrix's title. The
                  tree has sound on an end when the heading is on and the
                  system's grant is held; master.<end>, on until turned off
  grant box       the left column of each matrix, a box for each row and
                  each end, set by the login account: a child account's,
                  its grant switch; the login account's own, its self.<end>
                  switch, on until turned off; a device's, its row's switch,
                  which can be on while the device is not on this system. A
                  row is active on an end when its box is on, and the
                  tree has sound on that end, and, for a device, the device
                  is here. A box does not depend on the boxes of the
                  accounts above it
  permit          an account's connection to one bus end, as 1.gather,
                  issued and revoked by the login account; in force when
                  held, its row active, and the bus not disabled

Grant and permit are nouns only: a grant or a permit is issued, held and
revoked, never "granted" or "permitted", so neither word is ever a verb.
  mark            how a box or a permit shows: blank, off or not held;
                  gray, a dash, on or held, and its row not active; full,
                  on or held, and its row active

Until version 7 of the records a grant passed down the tree, through each
account's grant switch and its parent's master switch, and every account
had a Sound window of its own; tree__upgrade gives each account the box
that keeps it sounding as it did.

Each account of a tree configured for sound, other than the login account,
has two FIFOs to the hub, whatever its switches and permits:
/run/Account-Tree/bus/<account>/gather, its programs' sound to the hub, and
.../broadcast, the hub's sound to its programs. What passes between a FIFO
and the buses is the hub router's choice, by the records. The routers,
Sound·Router.py, one under each account, watch their tree's notice,
Notice.py; after a change this module writes it, and each router of the
tree asks again what it is to do.

Read functions take a storage database and a system database either as
Database.Database or as a read-only sqlite3 connection, so the request
guard and the work functions check with the same code. A table the guard
finds missing, in a database not opened for writing since this version,
is read as empty.

Work functions, run under root by the request interpreter or by
Account-Tree_admin, take the lock plug and unplug take, report through log,
and return False when they stop, having logged why:

  grant__issue       issue a login account a grant of sound, or revoke it
  permit__issue      issue an account a permit, or revoke it; the permit
                     grant is its grant switch
  own__set           turn the login account's heading, master.<end>, or its
                     own box, self.<end>, on or off
  device__issue      put a device on a bus end, or take it off; the permit
                     grant is the device's grant switch
  bus__link          link a bus's broadcast end to another bus's gather end,
                     or unlink it
  bus__add          add a bus
  bus__remove        delete a bus, retiring its number
  fifo__sync         make and delete a tree's FIFOs to match its records
  fifo__sync_storage the same for every tree of a storage, at attach
  fifo__remove       delete an account's FIFOs, at unplug and deallocation

Access functions return what they find:

  sound__of          what the window and the commands show of an account,
                     sound__show, asked by an account at or above it; reading
                     is open to the accounts of the tree, changing to the
                     login account alone
  route__of          what an account's router needs, route__show
  list__grant        the grants the system has issued
"""

import json ,os ,pwd ,re ,sqlite3 ,stat ,subprocess ,time
from pathlib import Path

import Collation
import Database
import Notice
import StoragePlug
import SystemAccount as sa
from Common import act
from System import open_system_database


RESOURCE = "sound"
END__GATHER ,END__BROADCAST = "gather" ,"broadcast"
LIST__END = (END__GATHER ,END__BROADCAST)
FIFO__NAME = {END__GATHER: "gather" ,END__BROADCAST: "broadcast"}   # an account's two FIFOs, by end
LIST__DEVICE = ("@output" ,"@input")     # the chosen output and input of versions 2 to 5
DEVICE__KIND_END = {"sink": "broadcast" ,"source": "gather"}     # a device row's end, by its kind
GRANT = "grant"     # as a permit, grant.<end>: an account's grant box for an end
MASTER ,SELF = "master" ,"self"     # the login account's heading, master.<end>, and its own box, self.<end>
LIST__OWN = (MASTER ,SELF)
MARK__BLANK ,MARK__GRAY ,MARK__FULL = "blank" ,"gray" ,"full"
MARK__NONE = "none"     # a cell that cannot be set, as a sink's on a gather end
KIND__PROGRAM ,KIND__DEVICE ,KIND__COMMENT = "program" ,"device" ,"comment"
BUS_NUMBER__MAX = 999
DEPTH_MAX = 64
DIRPA__BUS = Path("/run/Account-Tree/bus")
DIRPA__DEVICE = Path("/run/Account-Tree/device")     # the devices the hub has now, as its router reports them
VOLUME__PERCENT__DEFAULT = 100     # a bus's broadcast volume: as gathered
LIMIT__PERCENT__DEFAULT = 100      # the volume's limit, the safe setting reset gives
VOLUME__PERCENT__MAX = 200
TEXT__LENGTH_MAX = 256             # of a device's node name and description

# the buses configure makes; the hub's default sink is put on bus 1's
# broadcast end, and its default source on bus 2's gather end, when its router
# first reports its devices
LIST__BUS__DEFAULT = (1 ,2)

# a device's end, for now: @output plays what a broadcast end carries, and
# @input gives the microphone to a gather end
DEVICE__END = {"@output": "broadcast" ,"@input": "gather"}
# a tree's sound records are in this version; see sound_tree_version
TREE_VERSION = 7

# the permits configure issues the login account, so a new tree plays
LIST__PERMIT__LOGIN__DEFAULT = ("1.gather" ,"2.broadcast")


class SoundError(Exception):
  """A sound record cannot be read."""


# --------------------------------------------------------------------------------
# reading, from a Database.Database or a read-only sqlite3 connection

def rows(db ,statement ,parameter=()):
  try:
    if hasattr(db ,"rows"):
      return db.rows(statement ,parameter)
    return db.execute(statement ,list(parameter)).fetchall()
  except sqlite3.OperationalError as error:
    if "no such table" in str(error):
      return []
    raise

def row(db ,statement ,parameter=()):
  found = rows(db ,statement ,parameter)
  return found[0] if found else None

def uuid__of(storage_db):
  return row(storage_db ,"SELECT database_uuid FROM identity")["database_uuid"]

def is__login(account):
  "whether a storage account is a login account: a child of root"
  return account["parent__database_uid"] is None and account["parent_name"] is None

def account__by_uid(storage_db ,database_uid):
  return row(storage_db ,"SELECT * FROM account WHERE database_uid = ?" ,(database_uid,))

def parent__of(storage_db ,account):
  if account["parent__database_uid"] is None:
    return None
  return account__by_uid(storage_db ,account["parent__database_uid"])

def login__of(storage_db ,account):
  "the login account at the top of account's tree, or None when the chain leaves the storage database"
  each = account
  for _ in range(DEPTH_MAX):
    if is__login(each):
      return each
    each = parent__of(storage_db ,each)
    if each is None:
      return None
  return None

def is__below(storage_db ,account ,account__above):
  "whether account is below account__above, by its storage database's parent links"
  each = account
  for _ in range(DEPTH_MAX):
    each = parent__of(storage_db ,each)
    if each is None:
      return False
    if each["database_uid"] == account__above["database_uid"]:
      return True
  return False

def system_name__of(system_db ,database_uuid ,account):
  "the system account name a storage account has on this system, in use or unplugged; its storage name otherwise"
  found = row(system_db ,"SELECT system_account__name FROM system_map WHERE database_uuid = ? AND database_uid = ?"
              " AND state IN ('in use' ,'unplugged') ORDER BY state LIMIT 1" ,(database_uuid ,account["database_uid"]))
  return found["system_account__name"] if found else account["name"]

def system_name__in_use(system_db ,database_uuid ,account):
  "the system account in use here for a storage account, or None"
  found = row(system_db ,"SELECT system_account__name FROM system_map WHERE database_uuid = ? AND database_uid = ?"
              " AND state = 'in use'" ,(database_uuid ,account["database_uid"]))
  return found["system_account__name"] if found else None

def list__tree(storage_db ,login):
  "the login account and every account below it that is not deallocated, in name order"
  return rows(storage_db
    ,"WITH RECURSIVE below(database_uid) AS ("
     " SELECT ? UNION SELECT a.database_uid FROM account a JOIN below b ON a.parent__database_uid = b.database_uid)"
     " SELECT * FROM account WHERE database_uid IN below AND state != 'deallocated' ORDER BY name"
    ,(login["database_uid"],))

def list__child(storage_db ,account):
  return rows(storage_db ,"SELECT * FROM account WHERE parent__database_uid = ? AND state != 'deallocated' ORDER BY name"
              ,(account["database_uid"],))

def list__below(storage_db ,account):
  """
  Every account below account that is not deallocated, depth first: each
  child, in library order, followed by the accounts below it, so an
  account's progeny follow it, as the files window lists them.
  """
  result = []
  for child in sorted(list__child(storage_db ,account) ,key=lambda a: Collation.library_order(a["name"])):
    result.append(child)
    result += list__below(storage_db ,child)
  return result

def has__grant(system_db ,login_name):
  "whether the login account login_name holds a grant of sound from the system"
  return row(system_db ,"SELECT 1 FROM resource_grant WHERE resource = ? AND system_account__name = ?"
             ,(RESOURCE ,login_name)) is not None

def list__grant(system_db):
  "every grant this system has issued, as rows of resource, system_account__name and issued"
  return rows(system_db ,"SELECT * FROM resource_grant ORDER BY resource ,system_account__name")

def is__configured(storage_db ,login):
  """
  Whether sound is configured for login's tree: its defaults are made when
  its first permit is issued, with its version recorded. A tree of version
  1 has no version recorded, and is known by the login account's connection
  table, which version 1 made.
  """
  return (row(storage_db ,"SELECT 1 FROM sound_tree_version WHERE login__database_uid = ?" ,(login["database_uid"],)) is not None
          or row(storage_db ,"SELECT 1 FROM sound_connection_table WHERE database_uid = ?" ,(login["database_uid"],)) is not None)


# --------------------------------------------------------------------------------
# buses

def bus__default(number):
  return {"number": number ,"is__off": False ,**volume__default() ,**weight__of(None)}

def list__bus(storage_db ,login):
  """
  The buses of login's tree, in their order in the matrices, as
  dictionaries of number, is__off, its broadcast strength, volume__percent,
  limit__percent and is__mute, and its gather end's input weight,
  weight__percent, weight_limit__percent and is__weight_mute; the default buses when sound is not configured for the tree
  yet, as setting its first switch or permit makes them.
  """
  if not is__configured(storage_db ,login):
    return [bus__default(n) for n in LIST__BUS__DEFAULT]
  result = []
  for r in rows(storage_db ,"""
      SELECT b.bus__number ,o.bus__number IS NOT NULL AS is__off ,v.volume__percent ,v.limit__percent ,v.is__mute
        ,w.volume__percent AS w_volume ,w.limit__percent AS w_limit ,w.is__mute AS w_mute
      FROM sound_bus b
      LEFT JOIN sound_bus_position p ON p.login__database_uid = b.login__database_uid AND p.bus__number = b.bus__number
      LEFT JOIN sound_bus_off o ON o.login__database_uid = b.login__database_uid AND o.bus__number = b.bus__number
      LEFT JOIN sound_bus_volume v ON v.login__database_uid = b.login__database_uid AND v.bus__number = b.bus__number
      LEFT JOIN sound_bus_weight w ON w.login__database_uid = b.login__database_uid AND w.bus__number = b.bus__number
      WHERE b.login__database_uid = ?
      ORDER BY p.position IS NULL ,p.position ,b.bus__number""" ,(login["database_uid"],)):
    bus = bus__default(r["bus__number"])
    bus["is__off"] = bool(r["is__off"])
    if r["volume__percent"] is not None:
      bus.update(volume__percent=r["volume__percent"] ,limit__percent=r["limit__percent"] ,is__mute=bool(r["is__mute"]))
    if r["w_volume"] is not None:
      bus.update(weight__of({"volume__percent": r["w_volume"] ,"limit__percent": r["w_limit"] ,"is__mute": r["w_mute"]}))
    result.append(bus)
  return result

def bus__is_off(storage_db ,login ,number):
  return row(storage_db ,"SELECT 1 FROM sound_bus_off WHERE login__database_uid = ? AND bus__number = ?"
             ,(login["database_uid"] ,number)) is not None

def bus_number__next(storage_db ,login):
  """
  The number a bus added to login's tree is given: one past the highest
  number in use or retired, so a deleted bus's number is not given again
  until the buses are renumbered.
  """
  if not is__configured(storage_db ,login):
    return max(LIST__BUS__DEFAULT) + 1
  r = row(storage_db ,"""
      SELECT max(n) AS n FROM (SELECT bus__number AS n FROM sound_bus WHERE login__database_uid = ?
                               UNION SELECT bus__number FROM sound_bus_retired WHERE login__database_uid = ?)"""
          ,(login["database_uid"] ,login["database_uid"]))
  return (r["n"] or 0) + 1

def volume__default():
  return {"volume__percent": VOLUME__PERCENT__DEFAULT ,"limit__percent": LIMIT__PERCENT__DEFAULT ,"is__mute": False}

def volume__of(r):
  "the volume of a row of a volume table, or the default for None"
  if r is None: return volume__default()
  return {"volume__percent": r["volume__percent"] ,"limit__percent": r["limit__percent"] ,"is__mute": bool(r["is__mute"])}

def weight__of(r):
  "an input weight, from a row of a weight table, or the default for None, as the fields a row or a bus shows it by"
  v = volume__of(r)
  return {"weight__percent": v["volume__percent"] ,"weight_limit__percent": v["limit__percent"] ,"is__weight_mute": v["is__mute"]}

def account__volume(storage_db ,account):
  return volume__of(row(storage_db ,"SELECT * FROM sound_account_volume WHERE database_uid = ?" ,(account["database_uid"],)))

def account__weight(storage_db ,account):
  "account's input weight, as volume__of gives it"
  return volume__of(row(storage_db ,"SELECT * FROM sound_account_weight WHERE database_uid = ?" ,(account["database_uid"],)))

def device_row__volume(storage_db ,login ,node_name):
  return volume__of(row(storage_db ,"SELECT * FROM sound_device_row_volume WHERE login__database_uid = ? AND node_name = ?"
                        ,(login["database_uid"] ,node_name)))

def volume__problem(volume ,limit):
  if not (type(volume) is int and type(limit) is int and 0 <= volume <= VOLUME__PERCENT__MAX and 0 <= limit <= VOLUME__PERCENT__MAX):
    return [f"a volume and its limit are from 0 to {VOLUME__PERCENT__MAX} percent"]
  return []

def bus__find(list__bus_ ,token):
  "the bus of list__bus_ whose number token is, or None"
  for bus in list__bus_:
    if token.isdigit() and bus["number"] == int(token):
      return bus
  return None


# --------------------------------------------------------------------------------
# permits

def list__permit(list__bus_):
  """
  The columns of the two matrices, in order: for each end, the grant switch
  for that end, as grant.gather, then that end of each bus.
  """
  return [f"{GRANT}.{end}" for end in LIST__END] + [f"{bus['number']}.{end}" for end in LIST__END for bus in list__bus_]

def permit__parse(text):
  """
  ("grant" ,None ,end) for a grant switch, written grant.<end>, and ("grant"
  ,None ,None) for grant alone, a device's one switch; ("bus" ,number ,end)
  for a bus end permit, written <bus number>.<end>. Raises ValueError.
  """
  if text == GRANT:
    return ("grant" ,None ,None)
  number ,dot ,end = text.partition(".")
  if dot and number == GRANT and end in LIST__END:
    return ("grant" ,None ,end)
  if dot and number.isdigit() and not number.startswith("0") and end in LIST__END:
    return ("bus" ,int(number) ,end)
  if text.startswith("@"):
    raise ValueError("a device is a row of its own: it is put on a bus end in the login account's window,"
                     " or with sound device issue <device> <bus> <end>")
  raise ValueError(f"the permit {text!r} is neither grant.gather, grant.broadcast, <bus number>.gather"
                   " nor <bus number>.broadcast")

def own__parse(text):
  """
  (kind ,end) of one of the login account's own switches, written
  master.<end> or self.<end>: its heading for that end, over the system's
  grant, or its own row's grant box. Raises ValueError.
  """
  kind ,dot ,end = text.partition(".")
  if dot and kind in LIST__OWN and end in LIST__END:
    return kind ,end
  raise ValueError(f"the switch {text!r} is neither master.<end> nor self.<end>, the end gather or broadcast")

def has__switch(storage_db ,account ,end):
  "whether a child account's grant box for the end is on, as the login account set it"
  return row(storage_db ,"SELECT 1 FROM sound_grant_switch_end WHERE database_uid = ? AND bus_end = ?"
             ,(account["database_uid"] ,end)) is not None

def is__own_on(storage_db ,account ,kind ,end):
  "whether the login account's own switch of the kind, master or self, is on for the end: it is, until turned off"
  return row(storage_db ,f"SELECT 1 FROM sound_{kind}_off WHERE database_uid = ? AND bus_end = ?"
             ,(account["database_uid"] ,end)) is None

def has__box(storage_db ,account ,end):
  "whether account's grant box for the end is on: the login account's, its self switch; another's, its grant switch"
  if is__login(account):
    return is__own_on(storage_db ,account ,SELF ,end)
  return has__switch(storage_db ,account ,end)

def holds__permit(storage_db ,account ,permit):
  "whether account holds the permit, in force or not; for grant.<end>, whether its grant box is on"
  kind ,number ,end = permit__parse(permit)
  if kind == "grant":
    return end is not None and has__box(storage_db ,account ,end)
  return row(storage_db ,"SELECT 1 FROM sound_permit_bus_end WHERE database_uid = ? AND bus__number = ? AND bus_end = ?"
             ,(account["database_uid"] ,number ,end)) is not None

def is__heading_on(system_db ,storage_db ,login ,login_name ,end):
  "whether login's tree has sound on the end: its heading for the end on, and the system's grant held"
  return is__own_on(storage_db ,login ,MASTER ,end) and has__grant(system_db ,login_name)

def is__active(system_db ,storage_db ,account ,login_name ,end):
  "whether account's own programs have the grant for the end: its grant box on, and the tree having sound on the end"
  return (has__box(storage_db ,account ,end)
          and is__heading_on(system_db ,storage_db ,login__of(storage_db ,account) ,login_name ,end))

def is__in_force(system_db ,storage_db ,account ,permit ,login_name):
  """
  Whether account holds the bus end permit, its own programs have the grant
  for that end, and the bus is not disabled.
  """
  _ ,number ,end = permit__parse(permit)
  return (holds__permit(storage_db ,account ,permit) and is__active(system_db ,storage_db ,account ,login_name ,end)
          and not bus__is_off(storage_db ,login__of(storage_db ,account) ,number))

def mark__of(system_db ,storage_db ,account ,permit ,login_name):
  """
  The mark of one of account's cells: for grant.<end>, its grant box, full
  when on and the tree having sound on the end; for a bus end, the permit,
  full when held and in force.
  """
  _ ,_ ,end = permit__parse(permit)
  if not holds__permit(storage_db ,account ,permit):
    return MARK__BLANK
  return MARK__FULL if is__active(system_db ,storage_db ,account ,login_name ,end) else MARK__GRAY

def is__active_v6(storage_db ,account ,end):
  """
  Whether account's own programs had the grant for the end by the rules of
  version 6, the system's grant left aside: its self switch on, and from it
  up to the login account, each account's master switch on and each but the
  login account's grant switch on. Read by tree__upgrade alone.
  """
  if not is__own_on(storage_db ,account ,SELF ,end):
    return False
  each = account
  for _ in range(DEPTH_MAX):
    if not is__own_on(storage_db ,each ,MASTER ,end):
      return False
    if is__login(each):
      return True
    if not has__switch(storage_db ,each ,end):
      return False
    each = parent__of(storage_db ,each)
    if each is None:
      return False
  return False

def is__owner__problem(storage_db ,asking ,account):
  """
  The problems with asking changing the sound records of account's tree:
  the login account of the tree owns them, and changes them alone.
  """
  login = login__of(storage_db ,account)
  if login is None:
    return [f"{account['name']} is in no tree whose login account is on its storage"]
  if asking["database_uid"] != login["database_uid"]:
    return [f"the sound of the tree is set by its login account, {login['name']}, alone; {asking['name']} is not it"]
  return []

def permit_issue__problem(storage_db ,asking ,account ,permit):
  """
  The problems, as messages, with asking issuing account a permit, or
  revoking it, the permit grant being its grant box. Every account's boxes
  and permits are set by the login account of its tree; the login account's
  own box is its self switch, and the system's grant the administrator's.
  """
  try:
    kind ,number ,end = permit__parse(permit)
  except ValueError as error:
    return [str(error)]
  list__problem = is__owner__problem(storage_db ,asking ,account)
  if list__problem:
    return list__problem
  login = login__of(storage_db ,account)
  if kind == "grant" and end is None:
    list__problem.append("an account's grant box is for one end: grant.gather or grant.broadcast")
  elif is__login(account) and kind == "grant":
    list__problem.append(f"the login account's own grant box is its self switch, set with sound on|off"
                         f" {account['name']} self; the system's grant the administrator issues, with"
                         f" Account-Tree_admin sound grant issue {account['name']}")
  if kind == "bus" and bus__find(list__bus(storage_db ,login) ,str(number)) is None:
    list__problem.append(f"the tree has no bus {number}")
  return list__problem

# ---- devices, rows of every window's matrices

def device__name_short(node_name ,kind ,description):
  """
  A short name for a device, from its description and node name: its
  model, how it is connected, and for a headset whether it is the headset
  or its microphone, as H390 USB headset, H390 USB microphone, EV3240X HDMI.
  The model is the name in brackets at the description's end, which ALSA
  gives a display's, or else its first word with a letter and a digit; with
  neither, the description itself.
  """
  found = re.search(r"\[([^\]]+)\]\s*$" ,description)
  model = found.group(1).strip() if found else next(
    (w for w in re.split(r"[\s/()]+" ,description) if re.search(r"[A-Za-z]" ,w) and re.search(r"[0-9]" ,w)) ,None)
  if not model:
    return description
  name = node_name.lower()
  how = "USB" if ".usb-" in name else "HDMI" if "hdmi" in name else "Bluetooth" if name.startswith("bluez") else ""
  if "headset" in description.lower():
    what = "headset" if kind == "sink" else "microphone"
  else:
    what = "microphone" if kind == "source" else ""
  return " ".join(w for w in (model ,how ,what) if w)

def list__device_row(storage_db ,login):
  """
  The device rows of login's tree, collected from every system its storage
  was plugged into: dictionaries of node_name, kind, description and
  description__device, by description. The description is the person's name
  for the device when it has one, else a short name made from the
  description its device gives, which description__device holds.
  """
  result = [{"node_name": r["node_name"] ,"kind": r["kind"]
             ,"description": r["label"] or device__name_short(r["node_name"] ,r["kind"] ,r["description"])
             ,"description__device": r["description"]}
            for r in rows(storage_db ,"SELECT d.node_name ,d.kind ,d.description ,l.label FROM sound_device_row AS d"
                          " LEFT JOIN sound_device_row_label AS l ON l.login__database_uid = d.login__database_uid"
                          " AND l.node_name = d.node_name WHERE d.login__database_uid = ?" ,(login["database_uid"],))]
  return sorted(result ,key=lambda d: (d["description"] ,d["node_name"]))

def device_row__find(storage_db ,login ,node_name):
  for device in list__device_row(storage_db ,login):
    if device["node_name"] == node_name: return device
  return None

def fpa__present(storage_db ,login):
  "the file of the devices the hub of login's tree has now, named for the storage and the tree"
  return DIRPA__DEVICE / f"{uuid__of(storage_db)}-{login['database_uid']}"

def set__present(storage_db ,login):
  """
  The node names of the devices the hub of login's tree has on this system
  now, as its router last reported them; empty when it has reported none.
  """
  try:
    return set(json.loads(fpa__present(storage_db ,login).read_text(encoding="utf-8")))
  except (OSError ,ValueError ,TypeError):
    return set()

def device_row__is_on(storage_db ,login ,node_name):
  return row(storage_db ,"SELECT 1 FROM sound_device_row_on WHERE login__database_uid = ? AND node_name = ?"
             ,(login["database_uid"] ,node_name)) is not None

def device_row__holds(storage_db ,login ,device ,permit):
  "whether the device's switch is on, for a grant permit, or the device is on the bus end"
  kind ,number ,end = permit__parse(permit)
  if kind == "grant":
    return device_row__is_on(storage_db ,login ,device["node_name"])
  return row(storage_db ,"SELECT 1 FROM sound_device_row_bus_end WHERE login__database_uid = ? AND node_name = ?"
             " AND bus__number = ? AND bus_end = ?" ,(login["database_uid"] ,device["node_name"] ,number ,end)) is not None

def device_row__is_active(system_db ,storage_db ,login ,device ,login_name ,set__present_):
  """
  Whether a device's row is active: the device on this system, its switch
  on, and the login account carrying the grant for the device's end.
  """
  return (device["node_name"] in set__present_ and device_row__is_on(storage_db ,login ,device["node_name"])
          and is__heading_on(system_db ,storage_db ,login ,login_name ,DEVICE__KIND_END[device["kind"]]))

def device_row__mark(system_db ,storage_db ,login ,device ,permit ,login_name ,set__present_):
  "the mark of a device's cell; a column of the other end is none"
  kind ,number ,end = permit__parse(permit)
  if end != DEVICE__KIND_END[device["kind"]]:
    return MARK__NONE
  if not device_row__holds(storage_db ,login ,device ,permit):
    return MARK__BLANK
  is__full = device_row__is_active(system_db ,storage_db ,login ,device ,login_name ,set__present_)
  if kind == "bus" and bus__is_off(storage_db ,login ,number):
    is__full = False
  return MARK__FULL if is__full else MARK__GRAY

def device_text__problem(text ,what):
  "why text cannot be a device's node name or description, or None"
  if not text or len(text) > TEXT__LENGTH_MAX:
    return f"a device's {what} is from 1 to {TEXT__LENGTH_MAX} characters"
  if any(ord(c) < 0x20 or ord(c) == 0x7F for c in text):
    return f"a device's {what} holds no control character"
  return None

def own_set__problem(storage_db ,asking ,account ,switch):
  """
  The problems with asking turning one of account's own switches on or off:
  the switches are the login account's, its heading and its own box, and it
  sets them itself. Another account's box is its grant switch, a permit.
  """
  try:
    own__parse(switch)
  except ValueError as error:
    return [str(error)]
  list__problem = is__owner__problem(storage_db ,asking ,account)
  if list__problem:
    return list__problem
  if not is__login(account):
    return [f"{account['name']} has no switch of its own: its grant box is set with"
            f" sound permit issue|revoke {account['name']} grant"]
  return []

# ---- links between buses

def list__bus_link(storage_db ,login):
  "the links of login's tree between buses, as (from bus number ,to bus number), in order"
  return [(r["from__bus__number"] ,r["to__bus__number"])
          for r in rows(storage_db ,"SELECT * FROM sound_bus_link WHERE login__database_uid = ?"
                        " ORDER BY from__bus__number ,to__bus__number" ,(login["database_uid"],))]

def set__cycle(list__link):
  """
  The links that are in a loop: a link from a to b is in one when a is
  reached again from b, following the links; a link of a bus to itself is
  one. Sound sent round a loop would feed itself, so the hub does not make
  these links, and the window shows them red.
  """
  map__next = {}
  for a ,b in list__link:
    map__next.setdefault(a ,set()).add(b)
  def reaches(start ,goal):
    seen ,stack = set() ,[start]
    while stack:
      each = stack.pop()
      if each == goal: return True
      if each in seen: continue
      seen.add(each)
      stack.extend(map__next.get(each ,()))
    return False
  return {(a ,b) for a ,b in list__link if reaches(b ,a)}

def bus_link__problem(storage_db ,asking ,number__from ,number__to):
  "the problems with asking linking one bus's broadcast end to another's gather end, or unlinking them"
  if not is__login(asking):
    return ["only the login account links its tree's buses"]
  list__bus_ = list__bus(storage_db ,asking)
  return [f"the tree has no bus {n}" for n in dict.fromkeys((number__from ,number__to))
          if type(n) is not int or bus__find(list__bus_ ,str(n)) is None]

def device_issue__problem(storage_db ,asking ,node_name ,permit ,is__issue=None):
  """
  The problems with asking setting a device row's switch, or putting the
  device on a bus end or taking it off. Its switch can be turned on while
  the device is not on this system: the row is then not active, its grant
  cell a dash, and it becomes active, green, once the device is here.
  """
  if not is__login(asking):
    return ["the devices belong to the login account, and only it sets them"]
  device = device_row__find(storage_db ,asking ,node_name)
  if device is None:
    return [f"the tree has no device row {node_name}"]
  try:
    kind ,number ,end = permit__parse(permit)
  except ValueError as error:
    return [str(error)]
  device_end = DEVICE__KIND_END[device["kind"]]
  if end is not None and end != device_end:
    return [f"{device['description']} is a {device['kind']}, on {device_end} ends"]
  if kind == "grant":
    return []
  if bus__find(list__bus(storage_db ,asking) ,str(number)) is None:
    return [f"the tree has no bus {number}"]
  return []

def device_delete__problem(storage_db ,asking ,node_name):
  "the problems with asking deleting a device row: only of a device not on this system"
  if not is__login(asking):
    return ["the devices belong to the login account, and only it deletes their rows"]
  device = device_row__find(storage_db ,asking ,node_name)
  if device is None:
    return [f"the tree has no device row {node_name}"]
  if node_name in set__present(storage_db ,asking):
    return [f"{device['description']} is on this system; a device row is deleted only when its device is not"]
  return []

def device_label__problem(storage_db ,asking ,node_name ,label):
  "the problems with asking naming a device row label; an empty label goes back to the device's description"
  if not is__login(asking):
    return ["the devices belong to the login account, and only it names their rows"]
  if device_row__find(storage_db ,asking ,node_name) is None:
    return [f"the tree has no device row {node_name}"]
  if label:
    problem = device_text__problem(label ,"name")
    if problem: return [problem]
  return []

def device_report__problem(list__report):
  "the problems with a list of devices reported by a hub's router"
  list__problem = []
  for device in list__report:
    for key ,what in (("node_name" ,"node name") ,("description" ,"description")):
      problem = device_text__problem(device.get(key ,"") ,what)
      if problem: list__problem.append(f"{device.get('node_name')!r}: {problem}")
    if device.get("kind") not in DEVICE__KIND_END:
      list__problem.append(f"{device.get('node_name')!r}: a device is a sink or a source")
  return list__problem


# --------------------------------------------------------------------------------
# the connection tables of version 1, read and rewritten only to bring a
# tree to version 2: routing is by account now, and no table is read

def list__line(storage_db ,account):
  "the lines of account's connection table, in order"
  return [{"end": r["bus_end"] ,"bus__number": r["bus__number"] ,"endpoint__kind": r["endpoint__kind"] ,"endpoint": r["endpoint"]}
          for r in rows(storage_db ,"SELECT * FROM sound_connection WHERE database_uid = ? ORDER BY line__number"
                        ,(account["database_uid"],))]

def table__write(t ,account ,list__line_):
  "within the transaction t, replace the lines of account's table"
  t.execute("DELETE FROM sound_connection WHERE database_uid = ?" ,(account["database_uid"],))
  for number ,line in enumerate(list__line_ ,1):
    t.execute("INSERT INTO sound_connection(database_uid ,line__number ,bus_end ,bus__number ,endpoint__kind ,endpoint)"
              " VALUES (? ,? ,? ,? ,? ,?)"
              ,(account["database_uid"] ,number ,line["end"] ,line["bus__number"] ,line["endpoint__kind"] ,line["endpoint"]))


def bus_remove__problem(system_db ,storage_db ,asking ,number):
  "the problems with asking removing bus number"
  if not is__login(asking):
    return ["only the login account removes its tree's buses"]
  if not is__configured(storage_db ,asking) or bus__find(list__bus(storage_db ,asking) ,str(number)) is None:
    return [f"the tree has no bus {number}"]
  return []


# --------------------------------------------------------------------------------
# what the window and the routers are told

def sound__show(system_db ,storage_db ,account):
  """
  What the window and the commands show of account: a dictionary in the
  form of the request language's sound type.
  """
  login = login__of(storage_db ,account)
  database_uuid = uuid__of(storage_db)
  login_name = system_name__of(system_db ,database_uuid ,login)
  list__bus_ = list__bus(storage_db ,login)
  list__permit_ = list__permit(list__bus_)
  list__tree_ = list__tree(storage_db ,login)
  list__device = list__device_row(storage_db ,login)
  set__present_ = set__present(storage_db ,login)
  def holder(permit):
    "the accounts and the devices on a bus end"
    return ([system_name__of(system_db ,database_uuid ,a) for a in list__tree_ if holds__permit(storage_db ,a ,permit)]
            + [d["description"] for d in list__device
               if permit.endswith(DEVICE__KIND_END[d["kind"]]) and device_row__holds(storage_db ,login ,d ,permit)])
  def row__account(a):
    return {"name": system_name__of(system_db ,database_uuid ,a) ,"kind": "account" ,"description": "" ,"description__device": ""
            ,"is__present": True ,**account__volume(storage_db ,a) ,**weight__of(account__weight(storage_db ,a))
            ,"list__mark": [{"permit": p ,"mark": mark__of(system_db ,storage_db ,a ,p ,login_name)} for p in list__permit_]}
  def row__device(d):
    return {"name": d["node_name"] ,"kind": "device" ,"description": d["description"] ,"description__device": d["description__device"]
            ,"is__present": d["node_name"] in set__present_ ,**device_row__volume(storage_db ,login ,d["node_name"])
            ,**weight__of(device_row__volume(storage_db ,login ,d["node_name"]))
            ,"list__mark": [{"permit": p ,"mark": device_row__mark(system_db ,storage_db ,login ,d ,p ,login_name ,set__present_)}
                            for p in list__permit_]}
  list__link_ = list__bus_link(storage_db ,login)
  set__cycle_ = set__cycle(list__link_)
  # the rows: account's own, the devices, then every account below it, depth
  # first; asked for the login account, as the Sound window is, the whole
  # tree. The login account's own grant cells are its self switches, the
  # others' their grant switches, each as mark__of gives it
  list__row = [row__account(account)] + [row__device(d) for d in list__device]
  list__row += [row__account(a) for a in list__below(storage_db ,account)]
  return {
    "login": login_name
    ,"has__grant": has__grant(system_db ,login_name)
    # the tree's heading for each end, whichever account is asked for: the
    # login account's switch over the system's grant; is__reached, whether the
    # system's grant is held
    ,"list__master": [{"end": end ,"is__reached": has__grant(system_db ,login_name)
                       ,"is__on": is__own_on(storage_db ,login ,MASTER ,end)} for end in LIST__END]
    ,"is__configured": is__configured(storage_db ,login)
    ,"list__bus": [{**bus
                    ,"list__gather": holder(f"{bus['number']}.gather")
                    ,"list__broadcast": holder(f"{bus['number']}.broadcast")} for bus in list__bus_]
    ,"list__row": list__row
    ,"list__bus_link": [{"from": a ,"to": b ,"is__cycle": (a ,b) in set__cycle_} for a ,b in list__link_]
  }

def fifo__path(system_account__name ,end):
  "an account's FIFO for an end: its programs' sound to the hub on gather, the hub's to them on broadcast"
  return DIRPA__BUS / system_account__name / FIFO__NAME[end]

def fifo__desired(system_db ,storage_db ,login):
  """
  The FIFOs login's tree is to have: path -> (system account ,end), two for
  each account in use here other than the login account, while the tree is
  configured for sound. They are there whatever the switches and permits,
  so a program never loses where it plays: those decide only what the hub
  links to them.
  """
  if not is__configured(storage_db ,login):
    return {}
  database_uuid = uuid__of(storage_db)
  result = {}
  for account in list__tree(storage_db ,login):
    if is__login(account): continue
    name = system_name__in_use(system_db ,database_uuid ,account)
    if name is None: continue
    for end in LIST__END:
      result[fifo__path(name ,end)] = (name ,end)
  return result

def route__show(system_db ,storage_db ,account):
  """
  What account's router needs, a dictionary in the form of the request
  language's route type: whether the tree is configured for sound, when the
  router keeps the account's gasket; another account's router is given its
  two FIFOs. The hub's router, the login account's, is given the buses, the
  FIFOs of every account of the tree, each account's bus ends in force, the
  devices in force on the buses, the links between buses, and the volumes.
  """
  login = login__of(storage_db ,account)
  database_uuid = uuid__of(storage_db)
  login_name = system_name__of(system_db ,database_uuid ,login)
  is__configured_ = is__configured(storage_db ,login)
  # with no grant held, nothing is in force, and the hub makes no bus; a
  # disabled bus is not made
  list__bus_ = ([bus for bus in list__bus(storage_db ,login) if not bus["is__off"]]
                if is__configured_ and has__grant(system_db ,login_name) else [])
  is__hub = is__login(account)
  name = system_name__of(system_db ,database_uuid ,account)
  list__fifo = [{"account": n ,"end": e ,"path": str(p)}
                for p ,(n ,e) in sorted(fifo__desired(system_db ,storage_db ,login).items()) if is__hub or n == name]
  list__connection = []
  list__device = []
  list__bus_link_ = []
  list__volume = []
  if is__hub:
    # each account's bus ends in force, the login account's own among them:
    # the hub links the account's gasket, through its FIFOs, to each
    for a in list__tree(storage_db ,login):
      name__a = system_name__in_use(system_db ,database_uuid ,a)
      if name__a is None: continue
      for bus in list__bus_:
        for end in LIST__END:
          if is__in_force(system_db ,storage_db ,a ,f"{bus['number']}.{end}" ,login_name):
            list__connection.append({"account": name__a ,"bus__number": bus["number"] ,"end": end})
    # each device on each bus end, while its row's switch is on and the
    # login account carries the grant for its end; the router links those
    # of its devices that are on this system
    if list__bus_:
      for device in list__device_row(storage_db ,login):
        end = DEVICE__KIND_END[device["kind"]]
        if not device_row__is_on(storage_db ,login ,device["node_name"]): continue
        if not is__heading_on(system_db ,storage_db ,login ,login_name ,end): continue
        for r in rows(storage_db ,"SELECT bus__number FROM sound_device_row_bus_end WHERE login__database_uid = ?"
                      " AND node_name = ? AND bus_end = ? ORDER BY bus__number" ,(login["database_uid"] ,device["node_name"] ,end)):
          if bus__find(list__bus_ ,str(r["bus__number"])) is not None:
            list__device.append({"device": device["node_name"] ,"bus__number": r["bus__number"] ,"end": end})
      list__link_ = list__bus_link(storage_db ,login)
      set__cycle_ = set__cycle(list__link_)
      list__bus_link_ = [{"from": a ,"to": b} for a ,b in list__link_
                         if (a ,b) not in set__cycle_ and bus__find(list__bus_ ,str(a)) and bus__find(list__bus_ ,str(b))]
    # the hub sets the volume of each producer: each bus's broadcast, each
    # source device, each account's sound as it reaches the hub
    # and each consumer's input weight: each bus's gather end, each sink
    # device, each account's hearing; a device's volume is its strength or
    # its weight, as it is a source or a sink
    for bus in list__bus_:
      list__volume.append({"kind": "bus" ,"name": str(bus["number"]) ,"volume__percent": bus["volume__percent"]
                           ,"limit__percent": bus["limit__percent"] ,"is__mute": bus["is__mute"]})
      list__volume.append({"kind": "bus_weight" ,"name": str(bus["number"]) ,"volume__percent": bus["weight__percent"]
                           ,"limit__percent": bus["weight_limit__percent"] ,"is__mute": bus["is__weight_mute"]})
    # a device whose row does not have the grant is muted: the grant decides
    # whether the device gives or takes sound at all, and a headset's mute
    # light then shows it
    if list__bus_:
      for device in list__device_row(storage_db ,login):
        volume = device_row__volume(storage_db ,login ,device["node_name"])
        is__granted = (device_row__is_on(storage_db ,login ,device["node_name"])
                       and is__heading_on(system_db ,storage_db ,login ,login_name ,DEVICE__KIND_END[device["kind"]]))
        list__volume.append({"kind": "device" ,"name": device["node_name"] ,**volume
                             ,"is__mute": volume["is__mute"] or not is__granted
                             ,"mute__by": "grant" if not is__granted else ("row" if volume["is__mute"] else "")
                             ,"description": device["description"]})
    for a in list__tree(storage_db ,login):
      name__a = system_name__in_use(system_db ,database_uuid ,a)
      if name__a is not None:
        list__volume.append({"kind": "account" ,"name": name__a ,**account__volume(storage_db ,a)})
        list__volume.append({"kind": "account_weight" ,"name": name__a ,**account__weight(storage_db ,a)})
  # why each is muted, when it is: its row's mute, or a device's grant; and
  # the name the panel shows, for the router's notes
  for v in list__volume:
    v.setdefault("mute__by" ,"row" if v["is__mute"] else "")
    v.setdefault("description" ,"")
  return {
    "is__hub": is__hub
    ,"is__configured": is__configured_
    ,"list__bus": [{"number": bus["number"]} for bus in list__bus_]
    ,"list__volume": list__volume
    ,"list__connection": list__connection
    ,"list__fifo": list__fifo
    ,"list__device": list__device
    ,"list__bus_link": list__bus_link_
  }


# --------------------------------------------------------------------------------
# changing: the records

def found__tree(name ,log):
  """
  (system_db ,storage_db ,account ,login ,login_name) for a system account
  Account-Tree keeps in use here, its storage database opened for writing;
  None with an error logged.
  """
  import ChildAccount   # here, as ChildAccount imports this module
  found = ChildAccount.account__in_use(name ,log)
  if found is None: return None
  system_db ,_ ,_ ,storage_db ,account = found
  login = login__of(storage_db ,account)
  if login is None:
    log.error(name ,"its tree's login account is not on its storage, and sound is configured from a login account"); return None
  return system_db ,storage_db ,account ,login ,system_name__of(system_db ,storage_db.uuid() ,login)

def found__asking(asking ,storage_db ,login ,log):
  "the storage account of the asking system account, in login's tree on storage_db; None with an error logged"
  import ChildAccount
  found = ChildAccount.account__in_use(asking ,log)
  if found is None: return None
  _ ,row__asking ,_ ,_ ,account = found
  if row__asking["database_uuid"] != storage_db.uuid():
    log.error(asking ,"is kept on another storage"); return None
  login__asking = login__of(storage_db ,account)
  if login__asking is None or login__asking["database_uid"] != login["database_uid"]:
    log.error(asking ,"is not in the same tree"); return None
  return account

def sound__of(asking ,name ,log):
  """
  sound__show for name, asked by the system account asking, which is name
  or above it; None with an error logged.
  """
  found = found__tree(name ,log)
  if found is None: return None
  system_db ,storage_db ,account ,login ,_ = found
  account__asking = found__asking(asking ,storage_db ,login ,log)
  if account__asking is None: return None
  if account["database_uid"] != account__asking["database_uid"] and not is__below(storage_db ,account ,account__asking):
    log.error(name ,f"is neither {asking} nor below it"); return None
  tree__upgrade(storage_db ,login ,log ,False)
  return sound__show(system_db ,storage_db ,account)

# --------------------------------------------------------------------------------
# awareness: each router's report of whether its account's sound is as the
# records say, and starting a router that is not running

DIRN__ROUTER_RUNTIME = "Account-Tree-router"   # in the account's runtime directory, /run/user/<uid>
FILEN__HEALTH = "health.json"
SECOND__HEALTH_STALE = 20       # a report older than this is from a router not running
HEALTH__BYTE_MAX = 65536
UNIT__ROUTER = "Account-Tree_router.service"

def health__read(uid):
  """
  The report the router under uid last wrote, a dictionary of version,
  state, list__problem, list__warning, list__note and age__second, or None. Read as root on another
  account's behalf, so without following a link at any step below
  /run/user, and only a plain file of uid's own: an account cannot make its
  report a way to read another file.
  """
  try:
    fd__run = os.open(f"/run/user/{int(uid)}" ,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
  except OSError:
    return None
  try:
    fd__dir = os.open(DIRN__ROUTER_RUNTIME ,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW ,dir_fd=fd__run)
    try:
      fd = os.open(FILEN__HEALTH ,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK ,dir_fd=fd__dir)
      try:
        status = os.fstat(fd)
        if not stat.S_ISREG(status.st_mode) or status.st_uid != uid or status.st_size > HEALTH__BYTE_MAX:
          return None
        data = os.read(fd ,HEALTH__BYTE_MAX)
      finally:
        os.close(fd)
    finally:
      os.close(fd__dir)
  except OSError:
    return None
  finally:
    os.close(fd__run)
  try:
    value = json.loads(data.decode("utf-8"))
  except (UnicodeDecodeError ,ValueError):
    return None
  if not isinstance(value ,dict):
    return None
  def texts(key):
    "the sentences under key, each cut to 300 characters, 20 at most; none when they are not a list"
    found = value.get(key)
    return [t[:300] for t in (found if isinstance(found ,list) else []) if isinstance(t ,str)][:20]
  # a router older than the warnings writes none
  return {"version": str(value.get("version" ,""))[:40] ,"state": str(value.get("state" ,""))[:20]
          ,"list__problem": texts("list__problem") ,"list__warning": texts("list__warning") ,"list__note": texts("list__note")
          ,"age__second": max(0 ,int(time.time() - status.st_mtime))}

def health__of(system_db ,database_uuid ,account):
  """
  The health of account's sound, in the form of the request language's
  sound_health: its router's own report while it is fresh; else stopped,
  when the account's user manager runs and the router does not report, or
  no session, when the account is not in use now and has no sound to keep.
  """
  name = system_name__in_use(system_db ,database_uuid ,account)
  if name is None:
    return {"account": account["name"] ,"state": "not here" ,"version": "" ,"age__second": 0 ,"list__problem": []
            ,"list__warning": [] ,"list__note": []}
  try:
    uid = pwd.getpwnam(name).pw_uid
  except KeyError:
    return {"account": name ,"state": "not here" ,"version": "" ,"age__second": 0 ,"list__problem": []
            ,"list__warning": [] ,"list__note": []}
  report = health__read(uid)
  if report is not None and report["age__second"] <= SECOND__HEALTH_STALE:
    return {"account": name ,**report}
  if not os.path.isdir(f"/run/user/{uid}/systemd"):
    return {"account": name ,"state": "no session" ,"version": "" ,"age__second": 0 ,"list__problem": []
            ,"list__warning": [] ,"list__note": []}
  return {"account": name ,"state": "stopped" ,"version": report["version"] if report else ""
          ,"age__second": report["age__second"] if report else 0
          ,"list__problem": ["its sound router is not running, though the account is in use"] ,"list__warning": []
          ,"list__note": []}

def health__show(system_db ,storage_db ,account):
  "the health of account's sound and of each account below it, in tree order"
  database_uuid = uuid__of(storage_db)
  login = login__of(storage_db ,account)
  return [health__of(system_db ,database_uuid ,a) for a in list__tree(storage_db ,login)
          if a["database_uid"] == account["database_uid"] or is__below(storage_db ,a ,account)]

def health__of_named(asking ,name ,log):
  "health__show for name, asked by asking, which is name or above it; None with an error logged"
  found = found__tree(name ,log)
  if found is None: return None
  system_db ,storage_db ,account ,login ,_ = found
  account__asking = found__asking(asking ,storage_db ,login ,log)
  if account__asking is None: return None
  if account["database_uid"] != account__asking["database_uid"] and not is__below(storage_db ,account ,account__asking):
    log.error(name ,f"is neither {asking} nor below it"); return None
  return health__show(system_db ,storage_db ,account)

def router__start(name ,log ,preview=False):
  """
  Start the sound router in the user manager of the system account name,
  through systemctl --user --machine=<name>@, which root may give any
  account's user manager; one running already keeps running. Returns True
  when it was started, or would be.
  """
  command = ["systemctl" ,"--user" ,f"--machine={name}@" ,"start" ,UNIT__ROUTER]
  if preview:
    log.line("would run" ," ".join(command)); return True
  try:
    done = subprocess.run(command ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True ,timeout=30)
  except (OSError ,subprocess.TimeoutExpired) as error:
    log.error(name ,f"starting its sound router: {error}"); return False
  if done.returncode != 0:
    log.error(name ,f"starting its sound router: {(done.stderr or done.stdout).strip()}"); return False
  log.line("started" ,f"the sound router of {name}")
  return True

def router__ensure(asking ,log):
  """
  For the login account asking, start the sound router of each account of
  its tree that is in use, its user manager running, while its router does
  not report: as after the account's session ended and a new one began
  without the router, or the router ended. The hub's router asks this every
  half minute. Returns the names of the accounts whose router was started,
  or None with an error logged.
  """
  found = found__tree(asking ,log)
  if found is None: return None
  system_db ,storage_db ,account ,login ,_ = found
  if not is__login(account):
    log.error(asking ,"is not a login account"); return None
  started = []
  for health in health__show(system_db ,storage_db ,account):
    if health["state"] == "stopped" and router__start(health["account"] ,log):
      started.append(health["account"])
  return started

def router__start_named(asking ,name ,log):
  "start the sound router of name, asked by asking, which is name or above it; False with an error logged"
  found = found__tree(name ,log)
  if found is None: return False
  system_db ,storage_db ,account ,login ,_ = found
  account__asking = found__asking(asking ,storage_db ,login ,log)
  if account__asking is None: return False
  if account["database_uid"] != account__asking["database_uid"] and not is__below(storage_db ,account ,account__asking):
    log.error(name ,f"is neither {asking} nor below it"); return False
  system_name = system_name__in_use(system_db ,uuid__of(storage_db) ,account)
  if system_name is None:
    log.error(name ,"is not in use on this system"); return False
  try:
    uid = pwd.getpwnam(system_name).pw_uid
  except KeyError:
    log.error(name ,"has no system account"); return False
  if not os.path.isdir(f"/run/user/{uid}/systemd"):
    log.error(name ,"has no session now: its router starts with its next one"); return False
  return router__start(system_name ,log)

def route__of(asking ,log):
  """
  route__show for the system account asking, for its router; None with an
  error logged. The tree's FIFOs are made first where they are not what the
  records ask, as after an Account-Tree that named them by bus end is
  installed: a router asks as soon as it starts.
  """
  found = found__tree(asking ,log)
  if found is None: return None
  system_db ,storage_db ,account ,login ,_ = found
  tree__upgrade(storage_db ,login ,log ,False)
  if not is__fifo_in_order(system_db ,storage_db ,login):
    with StoragePlug.Lock():
      fifo__sync(system_db ,storage_db ,login ,log ,False ,is__notice_always=False)
  return route__show(system_db ,storage_db ,account)

def configure(t ,login):
  """
  Within the transaction t, make the defaults of login's tree: its buses;
  the login account's permits for bus 1's gather end and bus 2's broadcast
  end, so its programs play and hear the microphone as they did before the
  tree had sound; and its version, which marks it configured. The hub's default sink and source are put
  on the buses when its router first reports its devices; see
  device__report.
  """
  stamp = Database.now()
  for number in LIST__BUS__DEFAULT:
    bus__insert(t ,login ,number ,stamp)
  for permit in LIST__PERMIT__LOGIN__DEFAULT:
    _ ,number ,end = permit__parse(permit)
    t.execute("INSERT INTO sound_permit_bus_end(database_uid ,bus__number ,bus_end ,made) VALUES (? ,? ,? ,?)"
              ,(login["database_uid"] ,number ,end ,stamp))
  t.execute("INSERT INTO sound_tree_version(login__database_uid ,version ,made) VALUES (? ,? ,?)"
            ,(login["database_uid"] ,TREE_VERSION ,stamp))

def bus__insert(t ,login ,number ,stamp):
  """
  Within the transaction t, make bus number of login's tree. Buses are
  named by number; the table's name column, from when they had names, stays
  for the record of earlier changes to replay, and holds the number.
  """
  t.execute("INSERT INTO sound_bus(login__database_uid ,bus__number ,name ,made) VALUES (? ,? ,? ,?)"
            ,(login["database_uid"] ,number ,str(number) ,stamp))

def tree__version(storage_db ,login):
  r = row(storage_db ,"SELECT version FROM sound_tree_version WHERE login__database_uid = ?" ,(login["database_uid"],))
  return r["version"] if r is not None else 1

def tree__upgrade(storage_db ,login ,log ,preview):
  """
  Bring the sound records of login's tree to TREE_VERSION, once, a version
  at a time. Returns True when there is nothing more to do.

  1 to 2  each device line in force in a table becomes the device on that
          bus end, its switch on, and the line becomes a comment saying so;
          each child account holding a permit gets its grant switch on, so
          what played plays on
  2 to 3  buses are named by number: this rewrote comment lines of the
          connection tables, which are no longer read, so nothing changes
  3 to 4  the login account's own programs are routed: this gave its table
          default lines; routing is by account now, so nothing changes
  4 to 5  switches are for one end: each grant switch that was on is on for
          both ends; an own switch that was off, which silenced the account's
          panel, is the master switch, off for both ends
  5 to 6  the hub's real devices are rows: nothing changes here; the chosen
          output's and input's settings go to the default sink and source
          when the hub's router first reports its devices, device__report
  6 to 7  the login account owns the tree's sound, and a box no longer
          depends on the boxes above it: each account but the login account
          gets its grant switch on for an end exactly when its own programs
          had the grant for that end, by the rules of version 6, the
          system's grant left aside; and its master and self switches, which
          no longer exist for it, are dropped. So every account sounds as it
          did. The login account's master and self switches are its heading
          and its own box, and are kept as they are
  """
  if not is__configured(storage_db ,login) or tree__version(storage_db ,login) >= TREE_VERSION:
    return True
  if preview:
    log.line("upgraded" ,f"the sound records of the tree of {login['name']}" ,f"to version {TREE_VERSION}, when run")
    return True
  stamp = Database.now()
  list__tree_ = list__tree(storage_db ,login)
  with storage_db.transaction(f"bring the sound records of the tree of {login['name']} to version {TREE_VERSION}") as t:
    version = tree__version(storage_db ,login)
    if version >= TREE_VERSION:
      return True
    if version < 2:
      tree__upgrade_2(t ,storage_db ,login ,list__tree_ ,stamp)
    if version < 5:
      tree__upgrade_5(t ,storage_db ,list__tree_ ,stamp)
    if version < 7:
      tree__upgrade_7(t ,storage_db ,list__tree_ ,stamp)
    # 5 to 6 changes no record: the chosen output and input give their
    # settings to the hub's devices when its router first reports them
    if version < 2:
      t.execute("INSERT INTO sound_tree_version(login__database_uid ,version ,made) VALUES (? ,? ,?)"
                ,(login["database_uid"] ,TREE_VERSION ,stamp))
    else:
      t.execute("UPDATE sound_tree_version SET version = ? ,made = ? WHERE login__database_uid = ?"
                ,(TREE_VERSION ,stamp ,login["database_uid"]))
  log.line("upgraded" ,f"the sound records of the tree of {login['name']}"
           ,f"from version {version} to version {TREE_VERSION}")
  return True

def tree__upgrade_2(t ,storage_db ,login ,list__tree_ ,stamp):
  "within the transaction t, the change from version 1 to 2; see tree__upgrade"
  set__device = set()
  for a in list__tree_:
    list__line_ = list__line(storage_db ,a)
    if not any(line["endpoint__kind"] == KIND__DEVICE for line in list__line_): continue
    list__new = []
    for line in list__line_:
      if line["endpoint__kind"] != KIND__DEVICE:
        list__new.append(line); continue
      device ,number ,end = line["endpoint"] ,line["bus__number"] ,line["end"]
      held = row(storage_db ,"SELECT 1 FROM sound_permit_device WHERE database_uid = ? AND device = ?"
                 ,(a["database_uid"] ,device)) is not None
      if held and end == DEVICE__END.get(device) and (device ,number) not in set__device:
        set__device.add((device ,number))
        t.execute("INSERT OR IGNORE INTO sound_device_bus_end(login__database_uid ,device ,bus__number ,bus_end ,made)"
                  " VALUES (? ,? ,? ,? ,?)" ,(login["database_uid"] ,device ,number ,end ,stamp))
      list__new.append({"end": None ,"bus__number": None ,"endpoint__kind": KIND__COMMENT
                        ,"endpoint": f"# {end} {number} {device}: a device is a row of its own now"})
    table__write(t ,a ,list__new)
  for device in {d for d ,_ in set__device}:
    t.execute("INSERT OR IGNORE INTO sound_device_switch(login__database_uid ,device ,made) VALUES (? ,? ,?)"
              ,(login["database_uid"] ,device ,stamp))
  for a in list__tree_:
    if is__login(a): continue
    if row(storage_db ,"SELECT 1 FROM sound_permit_bus_end WHERE database_uid = ?" ,(a["database_uid"],)) is not None:
      t.execute("INSERT OR IGNORE INTO sound_grant_switch(database_uid ,made) VALUES (? ,?)" ,(a["database_uid"] ,stamp))

def tree__upgrade_5(t ,storage_db ,list__tree_ ,stamp):
  "within the transaction t, the change from version 4 to 5; see tree__upgrade"
  for a in list__tree_:
    for table__old ,table__new in (("sound_grant_switch" ,"sound_grant_switch_end") ,("sound_own_off" ,"sound_master_off")):
      if row(storage_db ,f"SELECT 1 FROM {table__old} WHERE database_uid = ?" ,(a["database_uid"],)) is None: continue
      for end in LIST__END:
        t.execute(f"INSERT OR IGNORE INTO {table__new}(database_uid ,bus_end ,made) VALUES (? ,? ,?)"
                  ,(a["database_uid"] ,end ,stamp))

def tree__upgrade_7(t ,storage_db ,list__tree_ ,stamp):
  """
  Within the transaction t, the change from version 6 to 7; see
  tree__upgrade. What each account had is read before anything is written,
  as each answer reads the switches of the accounts above it. The
  transaction and storage_db share one connection, so a tree brought from
  an earlier version in the same transaction is read as those steps left it.
  """
  list__state = [(a ,end ,is__active_v6(storage_db ,a ,end)) for a in list__tree_ if not is__login(a) for end in LIST__END]
  for a ,end ,is__on in list__state:
    if is__on:
      t.execute("INSERT OR IGNORE INTO sound_grant_switch_end(database_uid ,bus_end ,made) VALUES (? ,? ,?)"
                ,(a["database_uid"] ,end ,stamp))
    else:
      t.execute("DELETE FROM sound_grant_switch_end WHERE database_uid = ? AND bus_end = ?" ,(a["database_uid"] ,end))
  for a in list__tree_:
    if is__login(a): continue
    for table in ("sound_master_off" ,"sound_self_off"):
      t.execute(f"DELETE FROM {table} WHERE database_uid = ?" ,(a["database_uid"],))

def grant__issue(login_name ,is__issue ,log ,preview):
  """
  Issue the login account login_name a grant of sound, or, with is__issue
  False, revoke it. Issuing a grant to a tree sound is not configured for
  makes the tree's defaults. Returns True when it was done, or would be.
  """
  with StoragePlug.Lock():
    system_db = open_system_database(log)
    if system_db is None: return False
    r = system_db.row("SELECT * FROM system_map WHERE system_account__name = ? AND state IN ('in use' ,'unplugged')"
                      " ORDER BY state LIMIT 1" ,(login_name,))
    if r is None:
      log.error(login_name ,"not an account Account-Tree keeps on this system"); return False
    found = None
    if r["state"] == "in use":
      found = found__tree(login_name ,log)
      if found is None: return False
      _ ,storage_db ,account ,login ,_ = found
      if not is__login(account):
        log.error(login_name ,"a child account; the system gives sound to login accounts only"); return False
    if has__grant(system_db ,login_name) == is__issue:
      log.line("kept" ,login_name ,f"{'holds a grant of sound already' if is__issue else 'holds no grant of sound'}")
    else:
      with system_db.transaction(f"{'issue' if is__issue else 'revoke'} the grant of sound of {login_name}" ,preview) as t:
        if is__issue:
          t.execute("INSERT INTO resource_grant(resource ,system_account__name ,issued) VALUES (? ,? ,?)"
                    ,(RESOURCE ,login_name ,Database.now()))
        else:
          t.execute("DELETE FROM resource_grant WHERE resource = ? AND system_account__name = ?" ,(RESOURCE ,login_name))
        # a row the table holds under its first name, from before the rename, goes
        t.execute("DELETE FROM resource_allowance WHERE resource = ? AND system_account__name = ?" ,(RESOURCE ,login_name))
      log.line("issued" if is__issue else "revoked" ,login_name ,"its grant of sound")
    if found is None:
      log.line("kept" ,login_name ,"its storage is unplugged; its tree comes up for sound when it is plugged in")
      return True
    tree__upgrade(storage_db ,login ,log ,preview)
    if is__issue and not is__configured(storage_db ,login):
      with storage_db.transaction(f"configure sound for the tree of {login_name}" ,preview) as t:
        configure(t ,login)
      log.line("made" ,f"the sound of {login_name}'s tree" ,"its default buses, its devices on them and its table")
    return fifo__sync(system_db ,storage_db ,login ,log ,preview)

def permit__issue(asking ,name ,permit ,is__issue ,log ,preview):
  """
  Issue name a permit, or, with is__issue False, revoke it, asked by the
  system account asking. The first permit issued in a tree makes the tree's
  defaults.
  Returns True when it was done, or would be.
  """
  with StoragePlug.Lock():
    found = found__tree(name ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    account__asking = found__asking(asking ,storage_db ,login ,log)
    if account__asking is None: return False
    list__problem = permit_issue__problem(storage_db ,account__asking ,account ,permit)
    if list__problem:
      for p in list__problem: log.error(name ,p)
      return False
    tree__upgrade(storage_db ,login ,log ,preview)
    kind ,number ,which = permit__parse(permit)
    what = f"grant box for {which} ends" if kind == "grant" else f"sound permit {permit}"
    with storage_db.transaction(f"{'issue' if is__issue else 'revoke'} the {what} of {name}" ,preview) as t:
      if not is__configured(storage_db ,login):
        configure(t ,login)
        log.line("made" ,f"the sound of {login_name}'s tree" ,"its default buses, its devices on them and its table")
      is__now = holds__permit(storage_db ,account ,permit)
      if is__now == is__issue:
        if kind == "grant":
          log.line("kept" ,f"{name} grant" ,"its box on already" if is__issue else "its box off")
        else:
          log.line("kept" ,f"{name} {permit}" ,"held already" if is__issue else "not held")
      elif is__issue:
        if kind == "grant":
          t.execute("INSERT INTO sound_grant_switch_end(database_uid ,bus_end ,made) VALUES (? ,? ,?)"
                    ,(account["database_uid"] ,which ,Database.now()))
        else:
          t.execute("INSERT INTO sound_permit_bus_end(database_uid ,bus__number ,bus_end ,made) VALUES (? ,? ,? ,?)"
                    ,(account["database_uid"] ,number ,which ,Database.now()))
        log.line("issued" ,f"{name} {permit}" ,"its grant box on" if kind == "grant" else None)
      else:
        if kind == "grant":
          t.execute("DELETE FROM sound_grant_switch_end WHERE database_uid = ? AND bus_end = ?" ,(account["database_uid"] ,which))
        else:
          t.execute("DELETE FROM sound_permit_bus_end WHERE database_uid = ? AND bus__number = ? AND bus_end = ?"
                    ,(account["database_uid"] ,number ,which))
        log.line("revoked" ,f"{name} {permit}" ,"its grant box off" if kind == "grant" else None)
    return fifo__sync(system_db ,storage_db ,login ,log ,preview)

def own__set(asking ,name ,switch ,is__on ,log ,preview):
  """
  Turn one of the login account name's own switches on, or with is__on
  False off, asked by name itself. The switch is master.<end>, the tree's
  heading for the end: off, every row of the tree is silent on that end; or
  self.<end>, name's own grant box: off, its own programs alone are. The
  other records are kept. Returns True when it was done, or would be.
  """
  with StoragePlug.Lock():
    found = found__tree(name ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    account__asking = found__asking(asking ,storage_db ,login ,log)
    if account__asking is None: return False
    list__problem = own_set__problem(storage_db ,account__asking ,account ,switch)
    if list__problem:
      for p in list__problem: log.error(name ,p)
      return False
    tree__upgrade(storage_db ,login ,log ,preview)
    kind ,end = own__parse(switch)
    if is__own_on(storage_db ,account ,kind ,end) == is__on:
      log.line("kept" ,f"{name} {switch}" ,"on already" if is__on else "off already")
      return True
    with storage_db.transaction(f"turn the {switch} switch of {name} {'on' if is__on else 'off'}" ,preview) as t:
      if is__on:
        t.execute(f"DELETE FROM sound_{kind}_off WHERE database_uid = ? AND bus_end = ?" ,(account["database_uid"] ,end))
      else:
        t.execute(f"INSERT INTO sound_{kind}_off(database_uid ,bus_end ,made) VALUES (? ,? ,?)"
                  ,(account["database_uid"] ,end ,Database.now()))
    if is__on:
      effect = "on"
    elif kind == MASTER:
      effect = f"off: on {end} ends, every row of the tree is silent"
    else:
      effect = f"off: on {end} ends, its own programs are silent"
    log.line("set" ,f"{name} {switch}" ,effect)
    return fifo__sync(system_db ,storage_db ,login ,log ,preview)

def device__issue(asking ,node_name ,permit ,is__issue ,log ,preview):
  """
  Set a device row of asking's tree, asking being its login account: with a
  grant permit, its switch on, or with is__issue False off; with a bus end,
  put the device on it, or take it off. Returns True when it was done, or
  would be.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    tree__upgrade(storage_db ,login ,log ,preview)
    list__problem = device_issue__problem(storage_db ,account ,node_name ,permit ,is__issue)
    if list__problem:
      for p in list__problem: log.error(node_name ,p)
      return False
    device = device_row__find(storage_db ,login ,node_name)
    kind ,number ,end = permit__parse(permit)
    what = "switch" if kind == "grant" else f"bus end {permit}"
    if device_row__holds(storage_db ,login ,device ,permit) == is__issue:
      log.line("kept" ,f"{device['description']} {what}" ,"as it was")
      return True
    with storage_db.transaction(f"{'set' if is__issue else 'clear'} the {what} of {node_name} in {login_name}'s tree"
                                ,preview) as t:
      if not is__configured(storage_db ,login):
        configure(t ,login)
        log.line("made" ,f"the sound of {login_name}'s tree" ,"its default buses and its table")
      key = (login["database_uid"] ,node_name)
      if kind == "grant":
        if is__issue:
          t.execute("INSERT INTO sound_device_row_on(login__database_uid ,node_name ,made) VALUES (? ,? ,?)"
                    ,(*key ,Database.now()))
        else:
          t.execute("DELETE FROM sound_device_row_on WHERE login__database_uid = ? AND node_name = ?" ,key)
      elif is__issue:
        t.execute("INSERT INTO sound_device_row_bus_end(login__database_uid ,node_name ,bus__number ,bus_end ,made)"
                  " VALUES (? ,? ,? ,? ,?)" ,(*key ,number ,end ,Database.now()))
      else:
        t.execute("DELETE FROM sound_device_row_bus_end WHERE login__database_uid = ? AND node_name = ? AND bus__number = ?"
                  " AND bus_end = ?" ,(*key ,number ,end))
    log.line("issued" if is__issue else "revoked" ,f"{device['description']} {what}"
             ,("its switch " + ("on" if is__issue else "off")) if kind == "grant" else ("on that bus end" if is__issue else "off it"))
    return fifo__sync(system_db ,storage_db ,login ,log ,preview)

def device__delete(asking ,node_name ,log ,preview):
  """
  Delete a device row of asking's tree, with its switch and bus ends, only
  when its device is not on this system. Returns True when it was done, or
  would be.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    list__problem = device_delete__problem(storage_db ,account ,node_name)
    if list__problem:
      for p in list__problem: log.error(node_name ,p)
      return False
    device = device_row__find(storage_db ,login ,node_name)
    with storage_db.transaction(f"delete the device row {node_name} of {login_name}'s tree" ,preview) as t:
      for table in ("sound_device_row_bus_end" ,"sound_device_row_on" ,"sound_device_row_volume" ,"sound_device_row_label"
                    ,"sound_device_row"):
        t.execute(f"DELETE FROM {table} WHERE login__database_uid = ? AND node_name = ?" ,(login["database_uid"] ,node_name))
    log.line("deleted" ,f"the device row {device['description']}" ,"with its switch and bus ends")
    Notice.notice__give(login_name ,log ,preview)
    return True

def device__label(asking ,node_name ,label ,log ,preview):
  """
  Give a device row of asking's tree the person's name for it, shown in
  place of the description its device gives; an empty label takes the name
  away. The name is kept with the other sound records, on the storage, so
  it goes with them to another system. Returns True when it was done, or
  would be.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    list__problem = device_label__problem(storage_db ,account ,node_name ,label)
    if list__problem:
      for p in list__problem: log.error(node_name ,p)
      return False
    device = device_row__find(storage_db ,login ,node_name)
    if label == device["description"] or (not label and device["description"] ==
                                          device__name_short(node_name ,device["kind"] ,device["description__device"])):
      log.line("kept" ,f"the name of {device['description']}" ,"as it was")
      return True
    with storage_db.transaction(f"name the device row {node_name} of {login_name}'s tree" ,preview) as t:
      t.execute("DELETE FROM sound_device_row_label WHERE login__database_uid = ? AND node_name = ?"
                ,(login["database_uid"] ,node_name))
      if label:
        t.execute("INSERT INTO sound_device_row_label(login__database_uid ,node_name ,label ,made) VALUES (? ,? ,? ,?)"
                  ,(login["database_uid"] ,node_name ,label ,Database.now()))
    log.line("named" ,f"the device row {node_name}" ,label or f"by its device: {device['description__device']}")
    Notice.notice__give(login_name ,log ,preview)
    return True

def device__report(asking ,list__report ,log ,preview):
  """
  The hub's router reports the devices of its PipeWire, asking being the
  login account it runs under: each sink and source, with its node name, its
  description, and whether it is the default. Which are on this system is
  written for the windows and the commands to read; each one not recorded
  yet becomes a row, its switch off, and a description that changed is
  recorded. The first report for a tree gives the hub's default sink bus
  1's broadcast end and its default source bus 2's gather end, their
  switches on, or, for a tree of versions 2 to 5, the settings of its
  chosen output and input. The tree's notice is written when anything
  changed. Returns True when it was done, or would be.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    if not is__login(account):
      log.error(asking ,"only a hub, a login account, reports its devices"); return False
    list__problem = device_report__problem(list__report)
    if list__problem:
      for p in list__problem: log.error("device" ,p)
      return False
    is__changed = present__write(storage_db ,login ,sorted(d["node_name"] for d in list__report) ,log ,preview)
    if is__configured(storage_db ,login):
      tree__upgrade(storage_db ,login ,log ,preview)
      map__recorded = {d["node_name"]: d for d in list__device_row(storage_db ,login)}
      list__new = [d for d in list__report if d["node_name"] not in map__recorded]
      list__renamed = [d for d in list__report
                       if d["node_name"] in map__recorded and map__recorded[d["node_name"]]["description__device"] != d["description"]]
      list__setting = device__setting_first(storage_db ,login ,list__report ,not map__recorded)
      if list__new or list__renamed or list__setting:
        with storage_db.transaction(f"record the devices of the hub of {login_name}'s tree" ,preview) as t:
          stamp = Database.now()
          for d in list__new:
            t.execute("INSERT INTO sound_device_row(login__database_uid ,node_name ,kind ,description ,made) VALUES (? ,? ,? ,? ,?)"
                      ,(login["database_uid"] ,d["node_name"] ,d["kind"] ,d["description"] ,stamp))
            log.line("recorded" ,f"the device {d['description']}" ,d["node_name"])
          for d in list__renamed:
            t.execute("UPDATE sound_device_row SET description = ? WHERE login__database_uid = ? AND node_name = ?"
                      ,(d["description"] ,login["database_uid"] ,d["node_name"]))
          for statement ,parameter ,text in list__setting:
            t.execute(statement ,parameter)
            if text: log.line("set" ,text)
          # the chosen output and input of versions 2 to 5 have given their settings
          for table in ("sound_device_switch" ,"sound_device_bus_end"):
            t.execute(f"DELETE FROM {table} WHERE login__database_uid = ?" ,(login["database_uid"],))
        is__changed = True
    if is__changed:
      Notice.notice__give(login_name ,log ,preview)
    return True

def device__setting_first(storage_db ,login ,list__report ,is__first):
  """
  The statements that give the hub's default sink and source their first
  settings, as (statement ,parameter ,what to log): those of the chosen
  output and input of a tree of versions 2 to 5, when it has them; else, on
  the tree's first report, is__first, bus 1's broadcast end and bus 2's
  gather end, switches on. None when neither applies.
  """
  default = {d["kind"]: d for d in list__report if d.get("is__default")}
  list__old = rows(storage_db ,"SELECT device ,NULL AS bus__number ,NULL AS bus_end FROM sound_device_switch"
                   " WHERE login__database_uid = ? UNION ALL SELECT device ,bus__number ,bus_end FROM sound_device_bus_end"
                   " WHERE login__database_uid = ?" ,(login["database_uid"] ,login["database_uid"]))
  map__kind = {"@output": "sink" ,"@input": "source"}
  list__setting = []
  stamp = Database.now()
  list__bus_ = list__bus(storage_db ,login)
  if list__old:
    source = [(map__kind[r["device"]] ,r["bus__number"] ,r["bus_end"]) for r in list__old]
  elif is__first:
    source = [("sink" ,None ,None) ,("sink" ,1 ,"broadcast") ,("source" ,None ,None) ,("source" ,2 ,"gather")]
  else:
    return []
  for kind ,number ,end in source:
    device = default.get(kind)
    if device is None: continue
    key = (login["database_uid"] ,device["node_name"])
    if number is None:
      list__setting.append(("INSERT OR IGNORE INTO sound_device_row_on(login__database_uid ,node_name ,made) VALUES (? ,? ,?)"
                            ,(*key ,stamp) ,f"{device['description']}: its switch on"))
    elif end == DEVICE__KIND_END[kind] and bus__find(list__bus_ ,str(number)) is not None:
      list__setting.append(("INSERT OR IGNORE INTO sound_device_row_bus_end(login__database_uid ,node_name ,bus__number ,bus_end"
                            " ,made) VALUES (? ,? ,? ,? ,?)" ,(*key ,number ,end ,stamp)
                            ,f"{device['description']}: on bus {number}'s {end} end"))
  return list__setting

def present__write(storage_db ,login ,list__node_name ,log ,preview):
  """
  Write the node names of the devices the hub of login's tree has now, for
  the windows and the commands to read. Returns True when the file changed.
  """
  fpa = fpa__present(storage_db ,login)
  text = json.dumps(list__node_name ,ensure_ascii=False)
  try:
    if fpa.read_text(encoding="utf-8") == text: return False
  except OSError:
    pass
  def write():
    if not DIRPA__DEVICE.is_dir():
      DIRPA__DEVICE.mkdir(parents=True)
      os.chmod(DIRPA__DEVICE ,0o755)     # given after, as mkdir's mode is cut by the umask
    temporary = fpa.with_name(f".{fpa.name}.Account-Tree")
    temporary.write_text(text ,encoding="utf-8")
    os.chmod(temporary ,0o644)
    os.replace(temporary ,fpa)
  return act(log ,preview ,str(fpa) ,write)

def bus__link(asking ,number__from ,number__to ,is__issue ,log ,preview):
  """
  Link the broadcast end of bus number__from to the gather end of bus
  number__to, in asking's tree, asking being its login account; with
  is__issue False, unlink them. A link that closes a loop is made in the
  records, reported, and not made in the hub. Returns True when it was done,
  or would be.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    what = f"bus {number__from} broadcast to bus {number__to} gather"
    list__problem = bus_link__problem(storage_db ,account ,number__from ,number__to)
    if list__problem:
      for p in list__problem: log.error(what ,p)
      return False
    tree__upgrade(storage_db ,login ,log ,preview)
    is__now = (number__from ,number__to) in list__bus_link(storage_db ,login)
    with storage_db.transaction(f"{'link' if is__issue else 'unlink'} {what} in {login_name}'s tree" ,preview) as t:
      if is__now == is__issue:
        log.line("kept" ,what ,"linked already" if is__issue else "not linked")
      elif is__issue:
        t.execute("INSERT INTO sound_bus_link(login__database_uid ,from__bus__number ,to__bus__number ,made) VALUES (? ,? ,? ,?)"
                  ,(login["database_uid"] ,number__from ,number__to ,Database.now()))
        log.line("linked" ,what)
      else:
        t.execute("DELETE FROM sound_bus_link WHERE login__database_uid = ? AND from__bus__number = ? AND to__bus__number = ?"
                  ,(login["database_uid"] ,number__from ,number__to))
        log.line("unlinked" ,what)
    if not preview and is__issue:
      set__cycle_ = set__cycle(list__bus_link(storage_db ,login))
      if (number__from ,number__to) in set__cycle_:
        log.line("loop" ,what ,"it closes a loop of links, so the hub does not make it; the window shows the loop red")
    return fifo__sync(system_db ,storage_db ,login ,log ,preview)

def bus__problem(storage_db ,asking ,number=None):
  "the problems with asking changing its tree's buses, or bus number"
  if not is__login(asking):
    return ["only the login account changes its tree's buses"]
  if number is not None and (type(number) is not int or bus__find(list__bus(storage_db ,asking) ,str(number)) is None):
    return [f"the tree has no bus {number}"]
  return []

def bus__order_write(t ,login ,list__number):
  "within the transaction t, record the order of login's buses, left to right"
  t.execute("DELETE FROM sound_bus_position WHERE login__database_uid = ?" ,(login["database_uid"],))
  for position ,number in enumerate(list__number ,1):
    t.execute("INSERT INTO sound_bus_position(login__database_uid ,bus__number ,position) VALUES (? ,? ,?)"
              ,(login["database_uid"] ,number ,position))

def bus__change(asking ,number ,what ,log ,preview ,change):
  """
  The frame of a change to the buses of asking's tree: find the tree, check,
  configure it when it is not yet, run change(t ,storage_db ,login) in one
  transaction, and bring the FIFOs and the routers along.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    tree__upgrade(storage_db ,login ,log ,preview)
    list__problem = bus__problem(storage_db ,account ,number)
    if list__problem:
      for p in list__problem: log.error(f"bus {number}" if number else "bus" ,p)
      return False
    with storage_db.transaction(f"{what}, in {login_name}'s tree" ,preview) as t:
      if not is__configured(storage_db ,login):
        configure(t ,login)
        log.line("made" ,f"the sound of {login_name}'s tree" ,"its default buses and its table")
      change(t ,storage_db ,login)
    return fifo__sync(system_db ,storage_db ,login ,log ,preview)

def bus__add(asking ,after ,log ,preview):
  """
  Add a bus to asking's tree, right of bus after, or at the right end when
  after is 0. It is given the number one past the highest in use or
  retired. Returns True when it was done, or would be.
  """
  def change(t ,storage_db ,login):
    number = bus_number__next(storage_db ,login)
    list__number = [bus["number"] for bus in list__bus(storage_db ,login)]
    if number > BUS_NUMBER__MAX:
      raise SoundError(f"a bus number is at most {BUS_NUMBER__MAX}; renumber the buses")
    bus__insert(t ,login ,number ,Database.now())
    place = list__number.index(after) + 1 if after in list__number else len(list__number)
    bus__order_write(t ,login ,list__number[:place] + [number] + list__number[place:])
    log.line("made" ,f"bus {number}" ,f"right of bus {after}" if after in list__number else "at the right end")
  return bus__change(asking ,after or None ,"add a bus" ,log ,preview ,change)

def bus__enable(asking ,number ,is__on ,log ,preview):
  """
  Enable bus number of asking's tree, or with is__on False disable it: a
  disabled bus keeps its connections, and the hub does not make it.
  """
  def change(t ,storage_db ,login):
    key = (login["database_uid"] ,number)
    if is__on:
      t.execute("DELETE FROM sound_bus_off WHERE login__database_uid = ? AND bus__number = ?" ,key)
    else:
      t.execute("INSERT OR IGNORE INTO sound_bus_off(login__database_uid ,bus__number ,made) VALUES (? ,? ,?)"
                ,(*key ,Database.now()))
    log.line("enabled" if is__on else "disabled" ,f"bus {number}"
             ,None if is__on else "its connections kept; nothing passes through it")
  return bus__change(asking ,number ,f"{'enable' if is__on else 'disable'} bus {number}" ,log ,preview ,change)

def bus__volume_set(asking ,number ,volume ,limit ,is__mute ,log ,preview ,is__weight=False):
  """
  Set the broadcast strength of bus number of asking's tree, in percent of
  the gathered sound, at most limit percent, and whether it is muted; with
  is__weight, the input weight of its gather end, on what other buses'
  broadcasts give it.
  """
  if not (0 <= limit <= VOLUME__PERCENT__MAX and 0 <= volume <= VOLUME__PERCENT__MAX):
    log.error(f"bus {number}" ,f"a volume and its limit are from 0 to {VOLUME__PERCENT__MAX} percent"); return False
  volume = min(volume ,limit)
  what = "input weight" if is__weight else "broadcast strength"
  def change(t ,storage_db ,login):
    key = (login["database_uid"] ,number)
    volume__write(t ,"sound_bus_weight" if is__weight else "sound_bus_volume" ,("login__database_uid" ,"bus__number") ,key
                  ,volume ,limit ,is__mute)
    log.line("set" ,f"bus {number} {what}" ,f"{volume}%, limit {limit}%{', muted' if is__mute else ''}")
  return bus__change(asking ,number ,f"set the {what} of bus {number}" ,log ,preview ,change)

def volume__write(t ,table ,key__column ,key ,volume ,limit ,is__mute):
  "within the transaction t, replace a volume row"
  where = " AND ".join(f"{c} = ?" for c in key__column)
  t.execute(f"DELETE FROM {table} WHERE {where}" ,key)
  t.execute(f"INSERT INTO {table}({' ,'.join(key__column)} ,volume__percent ,limit__percent ,is__mute ,made)"
            f" VALUES ({' ,'.join('?' * len(key__column))} ,? ,? ,? ,?)" ,(*key ,volume ,limit ,1 if is__mute else 0 ,Database.now()))

def account_volume__problem(storage_db ,asking ,account ,volume ,limit):
  "the problems with asking setting account's volume: the login account of its tree sets it"
  return is__owner__problem(storage_db ,asking ,account) + volume__problem(volume ,limit)

def account__volume_set(asking ,name ,volume ,limit ,is__mute ,log ,preview ,is__weight=False):
  """
  Set the broadcast strength of name, the volume of what its programs
  produce as it reaches the buses, at most limit, and whether it is muted;
  with is__weight, its input weight, the volume of what its programs hear
  from the buses. Asked by name or an account above it. Returns True when it
  was done, or would be.
  """
  with StoragePlug.Lock():
    found = found__tree(name ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    account__asking = found__asking(asking ,storage_db ,login ,log)
    if account__asking is None: return False
    list__problem = account_volume__problem(storage_db ,account__asking ,account ,volume ,limit)
    if list__problem:
      for p in list__problem: log.error(name ,p)
      return False
    volume = min(volume ,limit)
    what = "input weight" if is__weight else "broadcast strength"
    with storage_db.transaction(f"set the {what} of {name}" ,preview) as t:
      volume__write(t ,"sound_account_weight" if is__weight else "sound_account_volume" ,("database_uid",)
                    ,(account["database_uid"],) ,volume ,limit ,is__mute)
    log.line("set" ,f"{name} {what}" ,f"{volume}%, limit {limit}%{', muted' if is__mute else ''}")
    Notice.notice__give(login_name ,log ,preview)
    return True

def device_volume__problem(storage_db ,asking ,node_name ,volume ,limit):
  if not is__login(asking):
    return ["the devices belong to the login account, and only it sets them"]
  device = device_row__find(storage_db ,asking ,node_name)
  if device is None:
    return [f"the tree has no device row {node_name}"]
  return volume__problem(volume ,limit)

def device__volume_set(asking ,node_name ,volume ,limit ,is__mute ,log ,preview):
  """
  Set the volume of a device of asking's tree, set on the device itself, at
  most limit, and whether it is muted: a source's broadcast strength, a
  sink's input weight. Returns True when it was done, or would be.
  """
  with StoragePlug.Lock():
    found = found__tree(asking ,log)
    if found is None: return False
    system_db ,storage_db ,account ,login ,login_name = found
    list__problem = device_volume__problem(storage_db ,account ,node_name ,volume ,limit)
    if list__problem:
      for p in list__problem: log.error(node_name ,p)
      return False
    volume = min(volume ,limit)
    with storage_db.transaction(f"set the volume of the device {node_name}" ,preview) as t:
      volume__write(t ,"sound_device_row_volume" ,("login__database_uid" ,"node_name") ,(login["database_uid"] ,node_name)
                    ,volume ,limit ,is__mute)
    log.line("set" ,f"{node_name} volume" ,f"{volume}%, limit {limit}%{', muted' if is__mute else ''}")
    Notice.notice__give(login_name ,log ,preview)
    return True

def bus__remove(asking ,number ,log ,preview):
  """
  Delete bus number of asking's tree, with the permits for its ends, the
  devices on it, its links, its volume and its place. Its number is
  retired. Returns True
  when it was done, or would be.
  """
  def change(t ,storage_db ,login):
    key = (login["database_uid"] ,number)
    for a in list__tree(storage_db ,login):
      t.execute("DELETE FROM sound_permit_bus_end WHERE database_uid = ? AND bus__number = ?" ,(a["database_uid"] ,number))
    for table in ("sound_device_bus_end" ,"sound_device_row_bus_end" ,"sound_bus_position" ,"sound_bus_off" ,"sound_bus_volume"
                  ,"sound_bus_weight" ,"sound_bus"):
      t.execute(f"DELETE FROM {table} WHERE login__database_uid = ? AND bus__number = ?" ,key)
    t.execute("DELETE FROM sound_bus_link WHERE login__database_uid = ? AND (from__bus__number = ? OR to__bus__number = ?)"
              ,(*key ,number))
    t.execute("INSERT OR IGNORE INTO sound_bus_retired(login__database_uid ,bus__number ,retired) VALUES (? ,? ,?)"
              ,(*key ,Database.now()))
    log.line("deleted" ,f"bus {number}" ,"with the permits for its ends, the devices on it, its links and its volume;"
             " its number is retired")
  return bus__change(asking ,number ,f"delete bus {number}" ,log ,preview ,change)

def bus__renumber(asking ,log ,preview):
  """
  Number the buses of asking's tree 1, 2, 3 from left to right, rewriting
  every record that names a bus, and clear the retired numbers. Returns True
  when it was done, or would be.
  """
  OFFSET = 100000
  def change(t ,storage_db ,login):
    list__number = [bus["number"] for bus in list__bus(storage_db ,login)]
    map__new = {old: new for new ,old in enumerate(list__number ,1)}
    uid = login["database_uid"]
    list__uid = [a["database_uid"] for a in list__tree(storage_db ,login)]
    mark = ",".join("?" * len(list__uid))
    # (table ,column ,where ,parameter): each record that names a bus
    list__column = [("sound_bus" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_device_bus_end" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_device_row_bus_end" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_bus_link" ,"from__bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_bus_link" ,"to__bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_bus_position" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_bus_off" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_bus_volume" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_bus_weight" ,"bus__number" ,"login__database_uid = ?" ,[uid])
                    ,("sound_permit_bus_end" ,"bus__number" ,f"database_uid IN ({mark})" ,list__uid)]
    # first out of the way, then each to its new number, so no two rows meet on the way
    t.execute("UPDATE sound_bus SET name = name || '~' WHERE login__database_uid = ?" ,(uid,))
    for table ,column ,where ,parameter in list__column:
      t.execute(f"UPDATE {table} SET {column} = {column} + ? WHERE {where}" ,(OFFSET ,*parameter))
    for old ,new in map__new.items():
      for table ,column ,where ,parameter in list__column:
        t.execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ? AND {where}" ,(new ,old + OFFSET ,*parameter))
      t.execute("UPDATE sound_bus SET name = ? WHERE login__database_uid = ? AND bus__number = ?" ,(str(new) ,uid ,new))
    t.execute("DELETE FROM sound_bus_retired WHERE login__database_uid = ?" ,(uid,))
    bus__order_write(t ,login ,list(map__new.values()))
    changed = [f"{old} to {new}" for old ,new in map__new.items() if old != new]
    log.line("renumbered" ,"the buses" ,", ".join(changed) if changed else "they were numbered so already")
  return bus__change(asking ,None ,"renumber the buses" ,log ,preview ,change)

def account__forget(t ,account):
  "within the transaction t, delete an account's sound rows, as deallocation does"
  for table in ("sound_permit_bus_end" ,"sound_permit_device" ,"sound_grant_switch" ,"sound_grant_switch_end" ,"sound_own_off"
                ,"sound_master_off" ,"sound_self_off" ,"sound_account_volume" ,"sound_account_weight" ,"sound_connection"
                ,"sound_connection_table"):
    t.execute(f"DELETE FROM {table} WHERE database_uid = ?" ,(account["database_uid"],))


# --------------------------------------------------------------------------------
# changing: the FIFOs and the routers

def directory__make(dirpa__account):
  """
  Make each directory down to an account's FIFOs, or give it its mode: each
  is root's, mode 0711, so an account passes through to its FIFO by name
  and lists nothing.
  """
  for dirpa in (DIRPA__BUS.parent ,DIRPA__BUS ,dirpa__account):
    if not dirpa.is_dir():
      os.mkdir(dirpa ,0o711)
    if os.stat(dirpa).st_mode & 0o7777 != 0o711:
      os.chmod(dirpa ,0o711)

def fifo__make(path ,owner ,login_name ,end ,log ,preview):
  """
  Make the FIFO at path between the account owner and the hub, login_name.
  Sound goes from the account to the hub on a gather end, the other way on a
  broadcast end; that direction is kept by the tunnels at the two ends, as
  PipeWire's pipe-tunnel opens a FIFO for reading and writing whichever way
  it carries sound, so both accounts are given both. The FIFO is the
  account's, with the hub's access through an ACL entry, so no group, and
  no account a share makes a member of one, opens it.
  """
  entry__owner = sa.system_account(owner)
  entry__login = sa.system_account(login_name)
  if entry__owner is None or entry__login is None:
    log.error(str(path) ,f"{owner if entry__owner is None else login_name} has no system account here"); return False
  def make():
    directory__make(path.parent)
    os.mkfifo(path ,0)
    os.chown(path ,entry__owner.pw_uid ,0)
    os.chmod(path ,0o600)
    subprocess.run(["setfacl" ,"-m" ,f"u:{entry__login.pw_uid}:rw" ,str(path)] ,check=True
                   ,stdin=subprocess.DEVNULL ,stdout=subprocess.DEVNULL)
  if not act(log ,preview ,str(path) ,make): return False
  log.line("made" ,str(path) ,f"sound from {owner} to {login_name}" if end == END__GATHER else f"sound from {login_name} to {owner}")
  return True

def is__fifo_current(path ,owner ,login_name ,end):
  """
  Whether the FIFO at path is the one fifo__make makes for owner and the hub
  login_name now: a FIFO owned by owner's system uid, with the ACL entry for
  login_name's. A system uid changes when a storage is plugged in again.
  """
  import stat
  entry__owner ,entry__login = sa.system_account(owner) ,sa.system_account(login_name)
  if entry__owner is None or entry__login is None:
    return False
  try:
    st = os.lstat(path)
  except OSError:
    return False
  if not stat.S_ISFIFO(st.st_mode) or st.st_uid != entry__owner.pw_uid:
    return False
  access = "rw-"
  done = subprocess.run(["getfacl" ,"--numeric" ,"--omit-header" ,str(path)] ,capture_output=True ,text=True)
  return done.returncode == 0 and f"user:{entry__login.pw_uid}:{access}" in done.stdout.split()

def fifo__remove__path(path ,log ,preview):
  if not act(log ,preview ,str(path) ,os.unlink ,path): return False
  log.line("deleted" ,str(path))
  return True

def list__fifo_name(system_db ,storage_db ,login):
  "the system names of the accounts of login's tree in use here, other than the login account"
  database_uuid = storage_db.uuid()
  return [n for n in (system_name__in_use(system_db ,database_uuid ,a) for a in list__tree(storage_db ,login)
                      if not is__login(a)) if n is not None]

def is__fifo_in_order(system_db ,storage_db ,login):
  "whether the FIFOs of login's tree are those its records ask for, and no other"
  login_name = system_name__of(system_db ,storage_db.uuid() ,login)
  desired = fifo__desired(system_db ,storage_db ,login)
  for path ,(name ,end) in desired.items():
    if not is__fifo_current(path ,name ,login_name ,end): return False
  for name in list__fifo_name(system_db ,storage_db ,login):
    dirpa = DIRPA__BUS / name
    try:
      if any(path not in desired for path in dirpa.iterdir()): return False
    except OSError:
      continue
  return True

def fifo__sync(system_db ,storage_db ,login ,log ,preview ,is__notice_always=True):
  """
  Make and delete the FIFOs of login's tree so they match its records, and
  write the tree's notice, so its windows and routers read again; with
  is__notice_always False, only when a FIFO was made or deleted. Returns
  False when a FIFO could not be made or deleted.
  """
  database_uuid = storage_db.uuid()
  login_name = system_name__of(system_db ,database_uuid ,login)
  desired = fifo__desired(system_db ,storage_db ,login)
  list__name = list__fifo_name(system_db ,storage_db ,login)
  is__done = True
  is__changed = False
  for name in list__name:
    dirpa = DIRPA__BUS / name
    if not dirpa.is_dir(): continue
    for path in sorted(dirpa.iterdir()):
      if path not in desired:
        is__removed = fifo__remove__path(path ,log ,preview)
        is__done ,is__changed = is__done and is__removed ,is__changed or is__removed
  for path ,(name ,end) in sorted(desired.items()):
    if path.exists() or path.is_symlink():
      if is__fifo_current(path ,name ,login_name ,end):
        if not preview: directory__make(path.parent)
        continue
      if not fifo__remove__path(path ,log ,preview):
        is__done = False; continue
    is__made = fifo__make(path ,name ,login_name ,end ,log ,preview)
    is__done ,is__changed = is__done and is__made ,is__changed or is__made
  for name in list__name:
    dirpa = DIRPA__BUS / name
    if dirpa.is_dir() and not preview and not any(dirpa.iterdir()):
      os.rmdir(dirpa)
  if is__notice_always or is__changed:
    Notice.notice__give(login_name ,log ,preview)
  return is__done

def fifo__sync_storage(system_db ,storage_db ,log ,preview):
  "fifo__sync for every tree of the storage sound is configured for, as attach makes its accounts"
  for login in rows(storage_db ,"SELECT * FROM account WHERE parent__database_uid IS NULL AND parent_name IS NULL"
                    " AND state != 'deallocated' ORDER BY name"):
    if is__configured(storage_db ,login):
      fifo__sync(system_db ,storage_db ,login ,log ,preview)

def fifo__remove(system_account__name ,log ,preview):
  "delete the FIFOs of the system account, and their directory, before its system account goes"
  dirpa = DIRPA__BUS / system_account__name
  if not dirpa.is_dir(): return True
  is__done = True
  for path in sorted(dirpa.iterdir()):
    is__done = fifo__remove__path(path ,log ,preview) and is__done
  if is__done and not preview:
    os.rmdir(dirpa)
  return is__done
