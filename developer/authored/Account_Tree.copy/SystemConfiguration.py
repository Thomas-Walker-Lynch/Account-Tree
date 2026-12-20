# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
SystemConfiguration - the systemd units and udev rules Account-Tree places

  configure(log ,preview)          write the units and the rules, then have
                                   systemd and udev read them again; with them
                                   the sound router's user unit, started in
                                   every user manager running now
  rule__write(system_db ,log ,preview)
                                   write the rules from the registered storage

Each file begins with MARK. A file Account-Tree writes is replaced only when it
carries the mark; a file of the same name without it belongs to someone else,
and is reported and left alone. This is the rule the installer is to follow
for all system configuration.

The Eanpi server, Account-Tree_Eanpi.service, serves every home. It is
started at boot before logins are allowed, and stopped only after the
sessions are; the units that plug and unplug storage require it.

How a plug reaches Account-Tree. udev runs the rules when a device appears.

  A FIDO2 key, a hidraw device that systemd's 60-fido-id.rules marks
  ID_SECURITY_TOKEN=1, is tagged for systemd, so that systemd makes a device
  unit for it, dev-hidrawN.device, active while the key is plugged in. It also
  wants Account-Tree_key-arrive.service, which plugs any registered storage
  that arrived before its key.

  A registered storage's LUKS2 partition, matched by its LUKS uuid, wants
  Account-Tree_plug@<kernel name>.service, such as Account-Tree_plug@sdb1. The
  service is bound to the partition's device unit: it starts when the drive
  arrives, running storage plug, and systemd stops it when the drive goes,
  running storage unplug. The partition, and the unlocked device
  Account-Tree_<storage name>, are marked UDISKS_IGNORE, so that the desktop's
  file manager neither asks for a passphrase nor offers its own eject, which
  cannot end the accounts' processes first.

  When a key unlocks a storage, plug starts Account-Tree_key@hidrawN.service,
  bound to the key's device unit; pulling the key out stops it, and its
  ExecStop unplugs every storage that key unlocked.

A rule that tags a device must tag it on every event but remove. A change
event that left the tag off would make systemd take the device unit away, and
with it every service bound to it, which would unplug the storage.
"""

import os ,stat ,subprocess
from pathlib import Path

from Common import act
from StoragePlug import list__registration ,run ,run_logged ,program

MARK = "# made by Account-Tree; Account-Tree_admin system configure replaces this file"
DIRPA__UNIT = Path("/etc/systemd/system")
DIRPA__USER_UNIT = Path("/etc/systemd/user")
UNIT__ROUTER = "Account-Tree_router.service"
UNIT__EANPI = "Account-Tree_Eanpi.service"
FPA__RULE = Path("/etc/udev/rules.d/90-Account-Tree.rules")
FPA__TRUE = "/usr/bin/true"


def fpa__admin():
  """
  The Account-Tree_admin the units are to run: the one running now.
  """
  return Path(os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"Account-Tree_admin")))

def path_changer(filep__checked):
  """
  Why someone other than root can change the program at path, or the
  directories it is in, or None. The units run it under root.
  """
  p = Path(filep__checked)
  for q in [p] + list(p.parents):
    try:
      st = q.stat()
    except OSError as error:
      return f"{q}: {error}"
    if st.st_uid != 0:
      return f"{q} is owned by uid {st.st_uid}"
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH) and not (q.is_dir() and st.st_mode & stat.S_ISVTX):
      return f"{q} can be written by its group or by others"
  return None

def fpa__Eanpi_server():
  "the Eanpi_server the unit is to run: the one installed beside this module"
  import FileSystem
  return Path(os.path.realpath(FileSystem.dirpa__Eanpi() / "Eanpi_server"))

def quoted(filep__quoted):
  return '"' + str(filep__quoted).replace("%" ,"%%") + '"'

def unit_text():
  admin = quoted(fpa__admin())
  server = quoted(fpa__Eanpi_server())
  return {
    UNIT__EANPI: f"""{MARK}
[Unit]
Description=Eanpi, the file system that serves the homes of Account-Tree's accounts
# up before logins are allowed, and stopped only after the sessions are,
# since every home is served by it
After=local-fs.target
Before=systemd-user-sessions.service display-manager.service

[Service]
Type=exec
# isolated: neither PYTHONPATH nor the script's directory reaches the import
# path; Eanpi_server puts its own directory there
ExecStart=/usr/bin/python3 -IB {server} run
# SIGTERM stops it once a transfer running is done or undone
TimeoutStopSec=600
Restart=on-failure

[Install]
WantedBy=multi-user.target
""",
    "Account-Tree_plug@.service": f"""{MARK}
[Unit]
Description=Account-Tree storage on /dev/%i
BindsTo=dev-%i.device
After=dev-%i.device
# the homes are mounted by the Eanpi server, and unplug has it end them
Requires={UNIT__EANPI}
After={UNIT__EANPI}

[Service]
Type=oneshot
RemainAfterExit=yes
# waits for a touch of the key
TimeoutStartSec=180
ExecStart={admin} storage plug /dev/%i
ExecStop={admin} storage unplug /dev/%i
""",
    "Account-Tree_key@.service": f"""{MARK}
[Unit]
Description=Account-Tree key on /dev/%i
BindsTo=dev-%i.device
After=dev-%i.device
# its stop unplugs, which has the Eanpi server end the homes' mounts
Wants={UNIT__EANPI}
After={UNIT__EANPI}

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={FPA__TRUE}
ExecStop={admin} storage unplug key /dev/%i
""",
    "Account-Tree_key-arrive.service": f"""{MARK}
[Unit]
Description=Account-Tree plug of storage waiting for a key
Requires={UNIT__EANPI}
After={UNIT__EANPI}

[Service]
Type=oneshot
TimeoutStartSec=300
ExecStart={admin} storage plug all
""",
  }

def fpa__router():
  "the Account-Tree_router the user unit is to run: the one beside this module"
  return Path(os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"Account-Tree_router")))

def user_unit_text():
  """
  The user unit that runs the sound router under each account a person uses.
  An account outside every account tree, or in a tree whose login account
  holds no grant of sound, is answered no route, and its router waits until
  told to reload.
  """
  return f"""{MARK}
[Unit]
Description=Account-Tree sound router
ConditionUser=!@system
Wants=pipewire.service
After=pipewire.service wireplumber.service

[Service]
ExecStart={quoted(fpa__router())} run
ExecReload=/bin/kill -HUP $MAINPID
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""

def user_unit__write(log ,preview):
  """
  Write the router's user unit, and enable it for every account: the link in
  default.target.wants that systemctl --global enable makes. A systemd user
  instance running now reads it after systemctl --user daemon-reload; one
  started later, at a login or an enter, reads it as it starts.
  """
  if not DIRPA__USER_UNIT.is_dir():
    log.line("skipped" ,str(DIRPA__USER_UNIT) ,"no such directory, so no sound router is installed"); return False
  if not file__write(DIRPA__USER_UNIT / UNIT__ROUTER ,user_unit_text() ,log ,preview): return False
  link = DIRPA__USER_UNIT / "default.target.wants" / UNIT__ROUTER
  target = DIRPA__USER_UNIT / UNIT__ROUTER
  # every account's systemd user instance reads default.target.wants, so it
  # is 0755; mkdir's mode is cut by the umask, and under a umask of 077 it
  # was made 0700, which no account could read, and no account's router was
  # started by it: the mode is given after, and a directory made so is mended
  wants = link.parent
  if wants.is_dir() and os.stat(wants).st_mode & 0o755 != 0o755:
    if not act(log ,preview ,str(wants) ,lambda: os.chmod(wants ,os.stat(wants).st_mode & 0o7777 | 0o755)): return False
    log.line("would mend" if preview else "mended" ,str(wants) ,"made readable by every account, mode 0755, so each account's systemd reads the router's link")
  if link.is_symlink() and os.readlink(link) == str(target):
    log.line("kept" ,str(link) ,"the router is enabled for every account"); return True
  if link.exists() or link.is_symlink():
    log.error(str(link) ,"exists and was not made by Account-Tree; it is left as it is"); return False
  def make():
    if not wants.is_dir():
      wants.mkdir()
      os.chmod(wants ,0o755)
    os.symlink(target ,link)
  if not act(log ,preview ,str(link) ,make): return False
  log.line("enabled" ,UNIT__ROUTER ,"for every account, from its next systemd user instance or daemon-reload")
  return True

def user_unit__start(log ,preview):
  """
  Start the router in each user manager running now. A user manager reads
  the enabled units as it starts, at a login or an enter, so one that was
  running before the unit was enabled has not started the router, and would
  not until the account logs in again. Each is told to read its units again
  and to start the router; one that is running it already keeps it. Through
  systemctl --user --machine=<account>@, which root may give any account's
  user manager. A failure is reported and the rest go on.
  """
  import pwd
  import SystemAccount as sa
  dirpa__run_user = Path("/run/user")
  if not program("systemctl") or not dirpa__run_user.is_dir(): return
  uid__min = sa.system_uid__min()
  for dirpa in sorted(dirpa__run_user.iterdir() ,key=lambda d: d.name):
    if not dirpa.name.isdigit() or int(dirpa.name) < uid__min: continue
    if not (dirpa / "systemd").is_dir(): continue          # no user manager runs for this uid
    try:
      name = pwd.getpwuid(int(dirpa.name)).pw_name
    except KeyError:
      continue
    machine = f"--machine={name}@"
    if not run_logged(log ,preview ,name ,["systemctl" ,"--user" ,machine ,"daemon-reload"] ,timeout=30): continue
    if run_logged(log ,preview ,name ,["systemctl" ,"--user" ,machine ,"start" ,UNIT__ROUTER] ,timeout=30):
      log.line("would start" if preview else "started" ,f"{UNIT__ROUTER} of {name}" ,"in its user manager running now")

def rule_text(system_db):
  line = [MARK ,"" ,
    "# a FIDO2 key: a systemd device unit while it is plugged in, and a plug of any storage waiting for it",
    'SUBSYSTEM=="hidraw", ACTION!="remove", ENV{ID_SECURITY_TOKEN}=="1", TAG+="systemd",'
    ' ENV{SYSTEMD_WANTS}+="Account-Tree_key-arrive.service"',
    "" ,
    "# the device a storage is unlocked as: kept out of the file manager",
    'SUBSYSTEM=="block", ENV{DM_NAME}=="Account-Tree_*", ENV{UDISKS_IGNORE}="1"',
  ]
  for r in (list__registration(system_db) if system_db is not None else []):
    line += ["" ,f"# storage {r['storage_name']}, mounted at {r['dirpa__mount']}",
      f'SUBSYSTEM=="block", ACTION!="remove", ENV{{ID_FS_UUID}}=="{r["luks_uuid"]}", ENV{{UDISKS_IGNORE}}="1",'
      ' TAG+="systemd", ENV{SYSTEMD_WANTS}+="Account-Tree_plug@%k.service"']
  return "\n".join(line) + "\n"

def file__write(filep__written ,text ,log ,preview):
  """
  Write a configuration file that carries MARK. Returns True when the file
  holds text afterwards, or would.
  """
  if filep__written.exists():
    try:
      old = filep__written.read_text(encoding="utf-8")
    except OSError as error:
      log.error(str(filep__written) ,str(error)); return False
    if not old.startswith(MARK):
      log.error(str(filep__written) ,"exists and was not made by Account-Tree; it is left as it is"); return False
    if old == text:
      log.line("kept" ,str(filep__written) ,"unchanged"); return True
  def write():
    temporary = filep__written.with_name(f".{filep__written.name}.Account-Tree")
    temporary.write_text(text ,encoding="utf-8")
    os.chmod(temporary ,0o644)
    os.replace(temporary ,filep__written)
  if not act(log ,preview ,str(filep__written) ,write): return False
  log.line("written" ,str(filep__written))
  return True

def rule__write(system_db ,log ,preview):
  if not FPA__RULE.parent.is_dir():
    log.line("skipped" ,str(FPA__RULE) ,"this system has no /etc/udev/rules.d"); return False
  if not file__write(FPA__RULE ,rule_text(system_db) ,log ,preview): return False
  if program("udevadm") and run_logged(log ,preview ,"udev" ,["udevadm" ,"control" ,"--reload"]):
    log.line("reloaded" ,"udev rules")
  return True

def configure(log ,preview):
  """
  Write the units and the udev rule. The units need no system database, so
  that the installer, run before system make, puts them in place; the rule
  then names no storage until storage register adds one.
  """
  from System import open_system_database
  import Database
  system_db = None
  if Database.FPA__SYSTEM_DATABASE.is_file():
    system_db = open_system_database(log)
    if system_db is None: return
  else:
    log.line("skipped" ,str(Database.FPA__SYSTEM_DATABASE) ,"there is none yet, so the udev rule names no storage;"
             " storage register adds each one")
  admin = fpa__admin()
  problem = path_changer(admin)
  if problem:
    log.line("warning" ,str(admin) ,f"the units run this program under root, but {problem}; until Account-Tree is"
             " installed where only root can change it, whoever can change it can act as root")
  if not DIRPA__UNIT.is_dir():
    log.error(str(DIRPA__UNIT) ,"no such directory; is this system run by systemd?"); return
  server = fpa__Eanpi_server()
  if not server.is_file():
    log.error(str(server) ,"no Eanpi server here; Account-Tree_install installs it with Account-Tree"); return
  problem = path_changer(server)
  if problem:
    log.line("warning" ,str(server) ,f"the unit runs this program under root, but {problem}")
  for name ,text in unit_text().items():
    file__write(DIRPA__UNIT / name ,text ,log ,preview)
  if run_logged(log ,preview ,"systemd" ,["systemctl" ,"daemon-reload"]):
    log.line("reloaded" ,"systemd units")
  # the server is started now, and at every boot; a server already running
  # keeps running, as stopping it would end every home's mount
  if run_logged(log ,preview ,"systemd" ,["systemctl" ,"enable" ,"--now" ,UNIT__EANPI]):
    log.line("enabled" ,UNIT__EANPI ,"running, and started at every boot before logins")
  if user_unit__write(log ,preview):
    user_unit__start(log ,preview)
  if not rule__write(system_db ,log ,preview): return
  # tag the keys plugged in now, so that systemd has their device units
  if program("udevadm") and run_logged(log ,preview ,"udev" ,["udevadm" ,"trigger" ,"--action=change" ,"--subsystem-match=hidraw"]):
    log.line("reloaded" ,"the keys plugged in now" ,"udev ran its rules for them again")
