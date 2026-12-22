-- schema_storage.sql
--
-- The storage database, standard 5.0, at
-- <storage root>/home/Account-Tree/database.sqlite3. It records the storage accounts
-- kept on the storage. It confers nothing on any system: which storage accounts
-- are the same accounts as system accounts on a system is recorded by that
-- system, in its system database.
--
--   database uuid   names this database; a copy of the database carries it too
--   database uid    a storage account's uid in this database's own numbering,
--                   which counts down from 1999999999; the account's files on the
--                   storage carry it
--
-- A database has no name for people: a name would travel with every copy of
-- the database and come to mislead. It is shown by its database uuid, series
-- number, head hash and the time of its last change.
-- Times are for people to read; the series number in identity is authoritative.

-- This database: its database uuid and the head of its hash chain. One row.
-- genesis_uuid is the database uuid it was made with, from which its chain
-- begins. A database made by branching from another gets a new database uuid,
-- and records the database it branched from and the head they parted after.
CREATE TABLE identity (
  database_uuid        TEXT NOT NULL,
  genesis_uuid         TEXT NOT NULL,
  branch_of            TEXT,              -- database uuid this one branched from
  branch__after_series  INTEGER,
  branch__after_head    TEXT,
  series               INTEGER NOT NULL,  -- series number of the last transaction
  head_hash            TEXT NOT NULL,     -- hash of the last transaction
  created              TEXT NOT NULL
);

-- The Account-Tree standards this database follows.
CREATE TABLE standard (
  version  TEXT PRIMARY KEY
);

-- The storage accounts this database carries. A storage account's parent is
-- named by its name, and by its database uid when the parent is carried here.
CREATE TABLE account (
  database_uid         INTEGER PRIMARY KEY,
  name                 TEXT NOT NULL UNIQUE,
  parent__database_uid  INTEGER,              -- NULL when the parent is not carried here
  parent_name          TEXT,                 -- NULL for an account whose parent is root
  state                TEXT NOT NULL CHECK (state IN ('active' ,'deprecated' ,'deallocated')),
  created              TEXT NOT NULL,
  changed              TEXT NOT NULL
);

-- Every database uid this database has given out. None is given out twice.
CREATE TABLE database_uid (
  database_uid  INTEGER PRIMARY KEY,
  state         TEXT NOT NULL CHECK (state IN ('in use' ,'retired'))
);

-- The systems that have seen this database: those on which a storage account
-- of it has been made the same account as a system account, with when that
-- was first, and when the database was last attached or detached there. For
-- the owner of the storage, and for storage delete, which will not leave a
-- system mapping a database that no longer exists. Never authority: each
-- system's own system database is the record of which accounts are the same.
CREATE TABLE system_seen (
  system_uuid  TEXT PRIMARY KEY,
  first        TEXT NOT NULL,
  last         TEXT NOT NULL
);

-- Other databases this one knows, and their storage accounts that are the
-- same accounts as storage accounts here. Not used in 5.0.
CREATE TABLE acquaintance_database (
  database_uuid  TEXT PRIMARY KEY,
  introduced     TEXT NOT NULL
);

CREATE TABLE same_account__database (
  other_database__uuid  TEXT NOT NULL,
  other_database__uid   INTEGER NOT NULL,
  database_uid         INTEGER NOT NULL,
  PRIMARY KEY (other_database__uuid ,other_database__uid),
  UNIQUE (other_database__uuid ,database_uid)
);

-- Tables added after storage databases were first made; opening a database
-- that lacks one makes it (see Database.schema_added__text).

-- Each share: the member account is in the own group of the sharing account,
-- so it reaches what the sharing account gives its group. Both accounts are
-- this storage database's, by database uid. Attach makes each share on the
-- system the storage is attached to; this table, not a system's saved
-- groups, is the authority for shares among the storage's accounts, so a
-- share made or removed on one system holds on every other.
CREATE TABLE IF NOT EXISTS account_share (
  share__database_uid   INTEGER NOT NULL,
  member__database_uid  INTEGER NOT NULL,
  made                  TEXT NOT NULL,
  PRIMARY KEY (share__database_uid ,member__database_uid)
);

-- Each name a storage account had before it was renamed, a row for each
-- account at each rename, those below the account renamed among them. A system
-- the storage was not attached to at the time has the old name still; attach
-- there finds it here, and gives its system account the name the storage
-- account has now. See ChildAccount·Rename.py.
CREATE TABLE IF NOT EXISTS account_rename (
  id            INTEGER PRIMARY KEY,
  database_uid  INTEGER NOT NULL,
  name__before  TEXT NOT NULL,
  name          TEXT NOT NULL,
  renamed       TEXT NOT NULL
);

-- What a storage account's system account has that its home does not carry:
-- its password, as /etc/shadow holds the hash, its password aging, comment
-- and shell. Written at each unplug, from the system unplugged from, while the
-- storage can still be read, and given to the system account made again at
-- the next plug, on whichever system: a person's password is the same on every
-- system the storage is plugged into. A field empty in /etc/shadow is NULL.
CREATE TABLE IF NOT EXISTS account_setting (
  database_uid            INTEGER PRIMARY KEY,
  comment                 TEXT NOT NULL,
  shell                   TEXT NOT NULL,
  password                TEXT NOT NULL,   -- the hash, as /etc/shadow holds it
  password__last_change   INTEGER,         -- days since 1970-01-01
  password__minimum_day   INTEGER,
  password__maximum_day   INTEGER,
  password__warning_day   INTEGER,
  password__inactive_day  INTEGER,
  account__expire         INTEGER,         -- days since 1970-01-01
  saved                   TEXT NOT NULL
);

-- Sound; see design_audio.html. The buses of each tree, made only from its
-- login account, and numbered within the tree.
CREATE TABLE IF NOT EXISTS sound_bus (
  login__database_uid  INTEGER NOT NULL,
  bus__number          INTEGER NOT NULL,
  name                 TEXT NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,bus__number),
  UNIQUE (login__database_uid ,name)
);

-- A row for each permit an account holds for one end of one bus of its
-- tree; made is when it was issued. Whether it is in force is worked out:
-- held, and the account's row active; see sound_grant_switch.
CREATE TABLE IF NOT EXISTS sound_permit_bus_end (
  database_uid  INTEGER NOT NULL,
  bus__number   INTEGER NOT NULL,
  bus_end       TEXT NOT NULL CHECK (bus_end IN ('gather' ,'broadcast')),
  made          TEXT NOT NULL,
  PRIMARY KEY (database_uid ,bus__number ,bus_end)
);

-- A row for each permit an account held for a device of the hub, in version 1
-- of a tree's sound records. Version 2 makes devices rows of their own,
-- sound_device_switch and sound_device_bus_end, and reads this table no more.
CREATE TABLE IF NOT EXISTS sound_permit_device (
  database_uid  INTEGER NOT NULL,
  device        TEXT NOT NULL CHECK (device IN ('@output' ,'@input')),
  made          TEXT NOT NULL,
  PRIMARY KEY (database_uid ,device)
);

-- A row for each account that has a connection table, made when its first
-- permit was issued, before pass 49. Routing is by account now, and no table
-- is read; a login account's row marks a tree of version 1 as configured.
CREATE TABLE IF NOT EXISTS sound_connection_table (
  database_uid  INTEGER PRIMARY KEY,
  made          TEXT NOT NULL
);

-- The lines of each connection table, in order. A comment line, or a blank
-- one, has no end and no bus, and its text as its endpoint.
CREATE TABLE IF NOT EXISTS sound_connection (
  database_uid    INTEGER NOT NULL,
  line__number    INTEGER NOT NULL,
  bus_end         TEXT CHECK (bus_end IN ('gather' ,'broadcast')),
  bus__number     INTEGER,
  endpoint__kind  TEXT NOT NULL CHECK (endpoint__kind IN ('program' ,'device' ,'comment')),
  endpoint        TEXT NOT NULL,
  PRIMARY KEY (database_uid ,line__number)
);

-- The grant switch of each account whose switch was on, in versions 2 to 4 of
-- a tree's records, one switch for both ends. Version 5 reads it only to bring
-- a tree to sound_grant_switch_end.
CREATE TABLE IF NOT EXISTS sound_grant_switch (
  database_uid  INTEGER PRIMARY KEY,
  made          TEXT NOT NULL
);

-- The chosen output and input of the hub, @output and @input, as rows of
-- their own, in versions 2 to 5: the switch, and the bus ends. Version 6 gives
-- their settings to the hub's default sink and source the first time its
-- router reports its devices, and reads these tables no more.
CREATE TABLE IF NOT EXISTS sound_device_switch (
  login__database_uid  INTEGER NOT NULL,
  device               TEXT NOT NULL CHECK (device IN ('@output' ,'@input')),
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,device)
);

CREATE TABLE IF NOT EXISTS sound_device_bus_end (
  login__database_uid  INTEGER NOT NULL,
  device               TEXT NOT NULL CHECK (device IN ('@output' ,'@input')),
  bus__number          INTEGER NOT NULL,
  bus_end              TEXT NOT NULL CHECK (bus_end IN ('gather' ,'broadcast')),
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,device ,bus__number ,bus_end)
);

-- A link from one bus's broadcast end to another bus's gather end: the sum
-- of the first is added to the second. Made only from the login account. A
-- link in a loop is kept, shown red, and not made in the hub.
CREATE TABLE IF NOT EXISTS sound_bus_link (
  login__database_uid   INTEGER NOT NULL,
  from__bus__number     INTEGER NOT NULL,
  to__bus__number       INTEGER NOT NULL,
  made                  TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,from__bus__number ,to__bus__number)
);

-- An account whose own switch was off, in version 4 of a tree's records.
-- Version 5 reads it only to bring a tree to sound_master_off.
CREATE TABLE IF NOT EXISTS sound_own_off (
  database_uid  INTEGER PRIMARY KEY,
  made          TEXT NOT NULL
);

-- Version 5 of a tree's sound records: the switches are for one end each.
-- sound_grant_switch_end: an account's grant switch for an end that is on, set
-- by its parent. sound_master_off: an account whose master switch for an end
-- is off, the box in its Sound window's title bar; the grant for that end stops
-- at it. sound_self_off: an account whose self switch for an end is off, its
-- own row's grant cell; its own programs are silent on that end. The tables
-- sound_grant_switch and sound_own_off, of versions 2 and 4, are read only to
-- bring a tree to version 5.
CREATE TABLE IF NOT EXISTS sound_grant_switch_end (
  database_uid  INTEGER NOT NULL,
  bus_end       TEXT NOT NULL CHECK (bus_end IN ('gather' ,'broadcast')),
  made          TEXT NOT NULL,
  PRIMARY KEY (database_uid ,bus_end)
);

CREATE TABLE IF NOT EXISTS sound_master_off (
  database_uid  INTEGER NOT NULL,
  bus_end       TEXT NOT NULL CHECK (bus_end IN ('gather' ,'broadcast')),
  made          TEXT NOT NULL,
  PRIMARY KEY (database_uid ,bus_end)
);

CREATE TABLE IF NOT EXISTS sound_self_off (
  database_uid  INTEGER NOT NULL,
  bus_end       TEXT NOT NULL CHECK (bus_end IN ('gather' ,'broadcast')),
  made          TEXT NOT NULL,
  PRIMARY KEY (database_uid ,bus_end)
);

-- Version 6 of a tree's sound records.
--
-- The order of a tree's buses, left to right in the matrices: position, from
-- 1. A bus with no row comes after those with one, by number.
CREATE TABLE IF NOT EXISTS sound_bus_position (
  login__database_uid  INTEGER NOT NULL,
  bus__number          INTEGER NOT NULL,
  position             INTEGER NOT NULL,
  PRIMARY KEY (login__database_uid ,bus__number)
);

-- A bus that is disabled: its connections are kept, and the hub does not make
-- it, so nothing passes through it.
CREATE TABLE IF NOT EXISTS sound_bus_off (
  login__database_uid  INTEGER NOT NULL,
  bus__number          INTEGER NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,bus__number)
);

-- The number of a bus that was deleted; it is not given again until the
-- buses are renumbered.
CREATE TABLE IF NOT EXISTS sound_bus_retired (
  login__database_uid  INTEGER NOT NULL,
  bus__number          INTEGER NOT NULL,
  retired              TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,bus__number)
);

-- The broadcast volume of a bus, in percent, 100 being as gathered, at most
-- 200; its limit, which the volume does not pass; and whether it is muted. A
-- bus with no row is at 100, limit 100, not muted.
CREATE TABLE IF NOT EXISTS sound_bus_volume (
  login__database_uid  INTEGER NOT NULL,
  bus__number          INTEGER NOT NULL,
  volume__percent      INTEGER NOT NULL,
  limit__percent       INTEGER NOT NULL,
  is__mute             INTEGER NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,bus__number)
);

-- The volume of what an account produces, its programs' sound as it reaches
-- the buses, in percent, its limit, and whether it is muted; as for a bus, an
-- account with no row is at 100, limit 100, not muted. Set by the account or
-- one above it.
CREATE TABLE IF NOT EXISTS sound_account_volume (
  database_uid     INTEGER PRIMARY KEY,
  volume__percent  INTEGER NOT NULL,
  limit__percent   INTEGER NOT NULL,
  is__mute         INTEGER NOT NULL,
  made             TEXT NOT NULL
);

-- The input weight of a bus's gather end: the volume of what other buses'
-- broadcasts give it, through the links between buses, in percent, its limit,
-- and whether it is muted. A bus with no row is at 100, limit 100, not muted.
CREATE TABLE IF NOT EXISTS sound_bus_weight (
  login__database_uid  INTEGER NOT NULL,
  bus__number          INTEGER NOT NULL,
  volume__percent      INTEGER NOT NULL,
  limit__percent       INTEGER NOT NULL,
  is__mute             INTEGER NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,bus__number)
);

-- The input weight of an account: the volume of what its programs hear from
-- the buses, in percent, its limit, and whether it is muted; an account with
-- no row is at 100, limit 100, not muted. Set by the account or one above it.
CREATE TABLE IF NOT EXISTS sound_account_weight (
  database_uid     INTEGER PRIMARY KEY,
  volume__percent  INTEGER NOT NULL,
  limit__percent   INTEGER NOT NULL,
  is__mute         INTEGER NOT NULL,
  made             TEXT NOT NULL
);

-- The volume of a device, set on the device itself, in percent, its limit,
-- and whether it is muted: a source's broadcast strength, a sink's input
-- weight, as a device is one or the other.
CREATE TABLE IF NOT EXISTS sound_device_row_volume (
  login__database_uid  INTEGER NOT NULL,
  node_name            TEXT NOT NULL,
  volume__percent      INTEGER NOT NULL,
  limit__percent       INTEGER NOT NULL,
  is__mute             INTEGER NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,node_name)
);

-- A sound device of the hub, collected from every system the storage was
-- plugged into: its PipeWire node name, which names it on any system that has
-- it; a sink, an output, on broadcast ends, or a source, an input, on gather
-- ends; and the description it was last seen with. Whether it is on this
-- system is not recorded: the hub's router reports that while it runs.
CREATE TABLE IF NOT EXISTS sound_device_row (
  login__database_uid  INTEGER NOT NULL,
  node_name            TEXT NOT NULL,
  kind                 TEXT NOT NULL CHECK (kind IN ('sink' ,'source')),
  description          TEXT NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,node_name)
);

-- The person's name for a device row, shown in place of its description;
-- a row with no name here shows the description its device gives.
CREATE TABLE IF NOT EXISTS sound_device_row_label (
  login__database_uid  INTEGER NOT NULL,
  node_name            TEXT NOT NULL,
  label                TEXT NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,node_name)
);

-- A device row whose grant switch is on.
CREATE TABLE IF NOT EXISTS sound_device_row_on (
  login__database_uid  INTEGER NOT NULL,
  node_name            TEXT NOT NULL,
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,node_name)
);

-- A device row on a bus end: a sink on broadcast ends, a source on gather ends.
CREATE TABLE IF NOT EXISTS sound_device_row_bus_end (
  login__database_uid  INTEGER NOT NULL,
  node_name            TEXT NOT NULL,
  bus__number          INTEGER NOT NULL,
  bus_end              TEXT NOT NULL CHECK (bus_end IN ('gather' ,'broadcast')),
  made                 TEXT NOT NULL,
  PRIMARY KEY (login__database_uid ,node_name ,bus__number ,bus_end)
);

-- The form a tree's sound records are in. Version 2 has grant switches and
-- device rows; a tree configured before has no row here, and is brought to
-- version 2 the first time it is read for a change or a route.
CREATE TABLE IF NOT EXISTS sound_tree_version (
  login__database_uid  INTEGER PRIMARY KEY,
  version              INTEGER NOT NULL,
  made                 TEXT NOT NULL
);

-- Every change. hash covers previous_hash, series, description, change and nonce.
CREATE TABLE transaction_log (
  series         INTEGER PRIMARY KEY,
  previous_hash  TEXT NOT NULL,
  nonce          TEXT NOT NULL,
  description    TEXT NOT NULL,
  change         TEXT NOT NULL,     -- JSON list of [statement ,parameters]
  hash           TEXT NOT NULL,
  time           TEXT NOT NULL
);
