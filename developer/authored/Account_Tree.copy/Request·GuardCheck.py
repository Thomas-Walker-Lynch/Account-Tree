# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Request·GuardCheck - the request guard's checks of the Request language.

Made after Man-In-Grey's well-formed guard has checked the journal against
the definition in Request·Language.py. They are LIST__CHECK:

  language     a journal holds one request, and its literals have the form
               their instruction takes: an account name, a display whose
               texts are empty or of the form each takes, a terminal type,
               a list of account names, none twice; an account to be made
               has a parent; a file path without a control character, a
               transfer's options among those Transfer.py names
  constraint   the predicates at the top of the guard, Request·Guard.py:
               is__allowed_account
  record       what the account tree allows, read from the system database
               and the storage databases: the asking account is an account
               a person uses, kept by Account-Tree; and for each request:
                 enter                the account is below it, active, and
                 window_open          has its home mounted
                 command_run
                 file_open
                 file_list            each account is the asking account or
                 file_copy            below it, active, with its home mounted
                 make_child_account   the parent is the asking account or
                                      below it, and active; the name is free;
                                      the limits of the parent and of each
                                      account above it allow one more
                 deallocate           the account is below it, and every
                                      account below that one is deallocated
                 account_rename       the account is below it, active, with its
                                      home mounted; the short name is one
                                      part of a name, and neither the name it
                                      makes, nor that of any account below,
                                      is in use
                 file_share           the sharing account and each member are
                 file_unshare         the asking account or below it, the
                                      sharing account with its home mounted
                 file_delete          the account is the asking account or
                 file_rename          below it, with its home mounted
                 file_directory_make
                 share_with           the sharing account and each member
                 share_remove         are the asking account or below it, on
                                      one storage, and no member is the
                                      sharing account
                 sound_show           the account is the asking account or
                                      below it, in a tree on its storage
                 sound_permit_issue   the login account owns its tree's sound:
                 sound_permit_revoke  it alone sets every account's grant box
                                      and permits; the system's grant is the
                                      administrator's
                 sound_own_on         the login account's heading and own
                 sound_own_off        box, set by itself
                 sound_device_issue   a device's row is set by the login
                 sound_device_revoke  account, a sink on broadcast ends and a
                                      source on gather ends; its switch can
                                      be on while the device is not on this
                                      system, the row then not active
                 sound_device_delete  the login account deletes a device row
                                      of a device not on this system
                 sound_device_label_set  the login account names a device row
                 sound_device_report  the asking account is a login account
                 sound_account_volume_set  the login account of the
                 sound_account_weight_set  account's tree sets it
                 sound_device_volume_set   the login account sets a device's
                                      volume
                 sound_bus_add        the asking account is the tree's login
                 sound_bus_remove     account, and a bus named is the tree's;
                 sound_bus_enable     a volume and its limit are from 0 to
                 sound_bus_disable    200 percent; a link joins two buses of
                 sound_bus_renumber   the tree
                 sound_bus_volume_set
                 sound_bus_weight_set
                 sound_bus_link
                 sound_bus_unlink
                 sound_route_show     the asking account is in a tree
               see Request·Record.py and Sound.py
  filesystem   the display the request names is the asking account's, or
               one an account above it gave it: the Wayland socket is a
               socket in its owner's runtime directory, and the X authority
               file a regular file, each reached through no symbolic link,
               owned by the asking account or by an account above it in the
               tree, and usable by the asking account, which an account
               above it allows by entering it with its display. A display
               passed down the tree so gives a child no more than the asking
               account has

The gate's real uid, which the kernel gave it, names the asking account, so
nothing in a journal can say who asks.

The implementation of the requests is in Request·LibraryInstruction.py.
"""

import os ,posixpath ,pwd ,re ,stat

from Journal import has__control ,clean
from Common import SEPARATOR ,valid_name
import Request·Record as record
import Sound
import SystemAccount as sa
import Transfer

FILE_PATH__LENGTH_MAX = 4096
FILE_PATH__COUNT_MAX = 1000

PATTERN__DISPLAY = re.compile(r":[0-9]{1,4}(\.[0-9]{1,2})?")
PATTERN__TERMINAL_TYPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


# --------------------------------------------------------------------------------
# value checks

def path__problem(value ,what):
  if not value.startswith("/"):
    return f"{what} {clean(repr(value))} is not an absolute path"
  if has__control(value):
    return f"{what} {clean(value)} holds a control character"
  if os.path.normpath(value) != value:
    return f"{what} {value!r} is not in normal form"
  return None

COMMAND__BYTE_MAX = 4096

def command__problem(command):
  """
  Why a command for command_run cannot be run, or None. The command runs
  under an account the asking account can enter, with that account's rights
  alone, so what it says is not checked further: anything it does, a shell
  entered in the account could do.
  """
  if not command.strip():
    return "the command is empty"
  if "\0" in command:
    return "the command holds a NUL"
  if len(command.encode("utf-8")) > COMMAND__BYTE_MAX:
    return f"the command is longer than {COMMAND__BYTE_MAX} bytes"
  return None

def short_name__problem(short_name):
  "why short_name cannot be the last part of an account name, or None"
  if SEPARATOR in short_name:
    return f"a short name holds no '{SEPARATOR}'; an account keeps its parent"
  if has__control(short_name) or "\0" in short_name:
    return "it holds a control character"
  return valid_name(short_name)

def file_path__problem(value):
  "a path a file request names, absolute or from an account's home; empty is the home"
  if len(value) > FILE_PATH__LENGTH_MAX:
    return f"a path is at most {FILE_PATH__LENGTH_MAX} characters"
  if has__control(value) or "\0" in value:
    return f"the path {clean(value)} holds a control character"
  return None

def file_option__problem(option):
  list__problem = []
  if option["exist"] not in Transfer.LIST__EXIST:
    list__problem.append(f"exist {clean(repr(option['exist']))} is none of {', '.join(Transfer.LIST__EXIST)}")
  if option["merge"] not in Transfer.LIST__MERGE:
    list__problem.append(f"merge {clean(repr(option['merge']))} is none of {', '.join(Transfer.LIST__MERGE)}")
  return list__problem

def display__problem(display):
  list__problem = []
  if display["display"] and not PATTERN__DISPLAY.fullmatch(display["display"]):
    list__problem.append(f"display {clean(repr(display['display']))} is not of the form :<n> or :<n>.<screen>")
  for key ,what in (("wayland_display" ,"Wayland socket") ,("xauthority" ,"X authority file")):
    if display[key]:
      problem = path__problem(display[key] ,what)
      if problem: list__problem.append(problem)
  if display["xauthority"] and not display["display"]:
    list__problem.append("an X authority file is given with no X display")
  return list__problem


# --------------------------------------------------------------------------------
# the guard's checks, each given the instructions as Guard·WellFormed.InstructionView

def literal(view):
  "the values of an instruction's arguments, None for a variable"
  return [argument.value for argument in view.list__argument]

def check_language(list__instruction_view ,data ,constraint ,gate_invoking_account):
  if len(list__instruction_view) != 1:
    return [f"a journal holds one request; this one holds {len(list__instruction_view)}"]
  list__problem = []
  view = list__instruction_view[0]
  if view.operation == "enter":
    account_name ,display ,terminal_type ,_ = literal(view)
    problem = valid_name(account_name)
    if problem:
      list__problem.append(f"@{view.index} enter: account {clean(repr(account_name))}: {problem}")
    list__problem += [f"@{view.index} enter: {p}" for p in display__problem(display)]
    if not PATTERN__TERMINAL_TYPE.fullmatch(terminal_type):
      list__problem.append(f"@{view.index} enter: terminal type {clean(repr(terminal_type))} is not a terminal type name")
  elif view.operation == "window_open":
    account_name ,display = literal(view)
    problem = valid_name(account_name)
    if problem:
      list__problem.append(f"@{view.index} window_open: account {clean(repr(account_name))}: {problem}")
    list__problem += [f"@{view.index} window_open: {p}" for p in display__problem(display)]
    if not display["display"] and not display["wayland_display"]:
      list__problem.append(f"@{view.index} window_open: no display is given, so there is nothing to open the window on")
  elif view.operation == "command_run":
    account_name ,display ,command = literal(view)
    at = f"@{view.index} command_run: "
    problem = valid_name(account_name)
    if problem:
      list__problem.append(at + f"account {clean(repr(account_name))}: {problem}")
    list__problem += [at + p for p in display__problem(display)]
    if not display["display"] and not display["wayland_display"]:
      list__problem.append(at + "no display is given, so a program run could show nothing")
    problem = command__problem(command)
    if problem:
      list__problem.append(at + problem)
  elif view.operation == "make_child_account":
    account_name ,_ = literal(view)
    problem = valid_name(account_name) or (None if SEPARATOR in account_name else
              f"it has no parent but root; a login account is made by the administrator")
    if problem:
      list__problem.append(f"@{view.index} make_child_account: account {clean(repr(account_name))}: {problem}")
  elif view.operation == "deallocate":
    problem = valid_name(literal(view)[0])
    if problem:
      list__problem.append(f"@{view.index} deallocate: account {clean(repr(literal(view)[0]))}: {problem}")
  elif view.operation == "account_rename":
    at = f"@{view.index} account_rename: "
    account_name ,short_name = literal(view)
    problem = valid_name(account_name) or (None if SEPARATOR in account_name else
              "it is a login account, which the administrator names")
    if problem:
      list__problem.append(at + f"account {clean(repr(account_name))}: {problem}")
    problem = short_name__problem(short_name)
    if problem:
      list__problem.append(at + f"the short name {clean(repr(short_name))}: {problem}")
  elif view.operation in ("share_with" ,"share_remove"):
    at = f"@{view.index} {view.operation}: "
    account_name ,list__member = literal(view)
    for name in [account_name] + list__member:
      problem = valid_name(name)
      if problem:
        list__problem.append(at + f"account {clean(repr(name))}: {problem}")
    if not list__member:
      list__problem.append(at + "no account to share with is given")
    if len(set(list__member)) != len(list__member):
      list__problem.append(at + "an account is given twice")
    if account_name in list__member:
      list__problem.append(at + f"{account_name} is given as sharing with itself")
  elif view.operation in ("sound_show" ,"sound_health_show" ,"sound_router_start" ,"sound_permit_issue" ,"sound_permit_revoke"
                          ,"sound_own_on" ,"sound_own_off" ,"sound_account_volume_set" ,"sound_account_weight_set"):
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    problem = valid_name(value[0])
    if problem:
      list__problem.append(at + f"account {clean(repr(value[0]))}: {problem}")
    if view.operation in ("sound_permit_issue" ,"sound_permit_revoke"):
      try:
        Sound.permit__parse(value[1])
      except ValueError as error:
        list__problem.append(at + clean(str(error)))
    if view.operation in ("sound_own_on" ,"sound_own_off"):
      try:
        Sound.own__parse(value[1])
      except ValueError as error:
        list__problem.append(at + clean(str(error)))
  elif view.operation in ("file_list" ,"file_copy" ,"file_open"):
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    if view.operation == "file_copy":
      list__account ,list__path = [value[0] ,value[2]] ,value[1] + [value[3]]
      if not value[1]:
        list__problem.append(at + "no item to copy is given")
      if len(value[1]) > FILE_PATH__COUNT_MAX:
        list__problem.append(at + f"at most {FILE_PATH__COUNT_MAX} items are copied at once")
      list__problem += [at + p for p in file_option__problem(value[4])]
    else:
      list__account ,list__path = [value[0]] ,[value[1]]
    for name in list__account:
      problem = valid_name(name)
      if problem:
        list__problem.append(at + f"account {clean(repr(name))}: {problem}")
    for path in list__path:
      problem = file_path__problem(path)
      if problem:
        list__problem.append(at + problem)
    if view.operation == "file_open":
      if not value[1]:
        list__problem.append(at + "no file to open is given")
      list__problem += [at + p for p in display__problem(value[2])]
      if not value[2]["display"] and not value[2]["wayland_display"]:
        list__problem.append(at + "no display is given, so there is nothing to open the file on")
  elif view.operation in ("file_share" ,"file_unshare" ,"file_delete"):
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    list__member = value[2] if view.operation == "file_share" else []
    for name in [value[0]] + list__member:
      problem = valid_name(name)
      if problem:
        list__problem.append(at + f"account {clean(repr(name))}: {problem}")
    if not value[1]:
      list__problem.append(at + "no item is given")
    if len(value[1]) > FILE_PATH__COUNT_MAX:
      list__problem.append(at + f"at most {FILE_PATH__COUNT_MAX} items are given at once")
    for path in value[1]:
      problem = file_path__problem(path)
      if problem:
        list__problem.append(at + problem)
      elif not path:
        list__problem.append(at + "an item is the home itself; give what is in it")
    if view.operation == "file_share":
      if not list__member:
        list__problem.append(at + "no account to share with is given")
      if len(set(list__member)) != len(list__member):
        list__problem.append(at + "an account is given twice")
      if value[0] in list__member:
        list__problem.append(at + f"{value[0]} is given as sharing with itself")
  elif view.operation == "file_directory_make":
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    problem = valid_name(value[0])
    if problem:
      list__problem.append(at + f"account {clean(repr(value[0]))}: {problem}")
    problem = file_path__problem(value[1])
    if problem:
      list__problem.append(at + problem)
    elif not value[1].rstrip("/"):
      list__problem.append(at + "the home is there; give the new directory's path in it")
    else:
      problem = Transfer.file_name__problem(posixpath.basename(value[1].rstrip("/")))
      if problem:
        list__problem.append(at + clean(problem))
  elif view.operation == "file_rename":
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    problem = valid_name(value[0])
    if problem:
      list__problem.append(at + f"account {clean(repr(value[0]))}: {problem}")
    problem = file_path__problem(value[1])
    if problem:
      list__problem.append(at + problem)
    elif not value[1]:
      list__problem.append(at + "the item is the home itself; give what is in it")
    problem = Transfer.file_name__problem(value[2])
    if problem:
      list__problem.append(at + clean(problem))
  elif view.operation in ("sound_device_issue" ,"sound_device_revoke" ,"sound_device_delete" ,"sound_device_label_set"):
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    problem = Sound.device_text__problem(value[0] ,"node name")
    if problem:
      list__problem.append(at + clean(problem))
    if view.operation == "sound_device_label_set":
      problem = value[1] and Sound.device_text__problem(value[1] ,"name")
      if problem:
        list__problem.append(at + clean(problem))
    elif view.operation != "sound_device_delete":
      try:
        Sound.permit__parse(value[1])
      except ValueError as error:
        list__problem.append(at + clean(str(error)))
  elif view.operation == "sound_device_report":
    at = f"@{view.index} {view.operation}: "
    list__problem += [at + clean(p) for p in Sound.device_report__problem(literal(view)[0])]
  elif view.operation in ("sound_account_volume_set" ,"sound_account_weight_set" ,"sound_device_volume_set"):
    at = f"@{view.index} {view.operation}: "
    name ,volume ,limit ,_ = literal(view)
    if view.operation == "sound_device_volume_set":
      problem = Sound.device_text__problem(name ,"node name")
      if problem: list__problem.append(at + clean(problem))
    list__problem += [at + p for p in Sound.volume__problem(volume ,limit)]
  elif view.operation in ("sound_bus_volume_set" ,"sound_bus_weight_set"):
    at = f"@{view.index} {view.operation}: "
    number ,volume ,limit ,_ = literal(view)
    if not 0 < number <= Sound.BUS_NUMBER__MAX:
      list__problem.append(at + f"a bus number is from 1 to {Sound.BUS_NUMBER__MAX}")
    if not (0 <= volume <= Sound.VOLUME__PERCENT__MAX and 0 <= limit <= Sound.VOLUME__PERCENT__MAX):
      list__problem.append(at + f"a volume and its limit are from 0 to {Sound.VOLUME__PERCENT__MAX} percent")
  elif view.operation in ("sound_bus_link" ,"sound_bus_unlink"):
    at = f"@{view.index} {view.operation}: "
    for number in literal(view):
      if not 0 < number <= Sound.BUS_NUMBER__MAX:
        list__problem.append(at + f"a bus number is from 1 to {Sound.BUS_NUMBER__MAX}")
  elif view.operation in ("sound_bus_add" ,"sound_bus_remove" ,"sound_bus_enable" ,"sound_bus_disable"):
    at = f"@{view.index} {view.operation}: "
    value = literal(view)
    least = 0 if view.operation == "sound_bus_add" else 1
    if not least <= value[0] <= Sound.BUS_NUMBER__MAX:
      list__problem.append(at + f"a bus number is from {least} to {Sound.BUS_NUMBER__MAX}")
  return list__problem

def check_constraint(list__instruction_view ,data ,constraint ,gate_invoking_account):
  "constraint is the guard, which holds the predicates; a predicate allows only by answering True"
  if constraint.is__allowed_account(gate_invoking_account) is not True:
    return [f"gate invoking account {clean(repr(gate_invoking_account))} is not allowed to give journals to this gate"]
  return []

def check_record(list__instruction_view ,data ,constraint ,gate_invoking_account):
  entry = sa.system_account(gate_invoking_account)
  if entry is None or entry.pw_uid < sa.system_uid__min():
    return [f"the asking account {clean(gate_invoking_account)} is not an account a person uses"]
  try:
    system_db = record.open__system()
  except record.RecordError as error:
    return [str(error)]
  try:
    list__problem = []
    for view in list__instruction_view:
      at = f"@{view.index} {view.operation}: "
      value = literal(view)
      if view.operation in ("enter" ,"window_open" ,"file_open" ,"command_run"):
        list__problem += [at + p for p in record.account__below(system_db ,gate_invoking_account ,value[0])]
      elif view.operation in ("file_list" ,"file_copy"):
        list__name = [value[0]] if view.operation == "file_list" else [value[0] ,value[2]]
        for name in dict.fromkeys(list__name):
          if name != gate_invoking_account:
            list__problem += [at + p for p in record.account__below(system_db ,gate_invoking_account ,name)]
      elif view.operation == "make_child_account":
        list__problem += [at + p for p in record.child_account__make__problem(system_db ,gate_invoking_account ,value[0])]
      elif view.operation == "deallocate":
        # deprecated: a state this version no longer makes, which an account can still be in
        found = record.account__below(system_db ,gate_invoking_account ,value[0] ,("active" ,"deprecated") ,is__mounted=False)
        if not found:
          try:
            below = record.below__not_in(system_db ,value[0] ,("deallocated",))
          except record.RecordError as error:
            below ,found = [] ,[str(error)]
          if below:
            found = [f"accounts below {value[0]} remain; deallocate them first: {', '.join(below)}"]
        list__problem += [at + p for p in found]
      elif view.operation == "account_rename":
        found = record.account__below(system_db ,gate_invoking_account ,value[0])
        list__problem += [at + p for p in found or record.account__rename__problem(system_db ,value[0] ,value[1])]
      elif view.operation in ("file_share" ,"file_unshare" ,"file_delete" ,"file_rename" ,"file_directory_make"):
        account_name = value[0]
        if account_name != gate_invoking_account:
          list__problem += [at + p for p in record.account__below(system_db ,gate_invoking_account ,account_name)]
        for member in (value[2] if view.operation == "file_share" else []):
          if member == gate_invoking_account: continue
          list__problem += [at + p for p in record.account__below(system_db ,gate_invoking_account ,member
                                                                 ,("active",) ,is__mounted=False)]
      elif view.operation in ("share_with" ,"share_remove"):
        account_name ,list__member = value
        if account_name != gate_invoking_account:
          list__problem += [at + p for p in record.account__below(system_db ,gate_invoking_account ,account_name
                                                                 ,("active",) ,is__mounted=False)]
        for member in list__member:
          if member == gate_invoking_account: continue
          list__problem += [at + p for p in record.account__below(system_db ,gate_invoking_account ,member
                                                                 ,("active",) ,is__mounted=False)]
      elif view.operation.startswith("sound_"):
        list__problem += [at + p for p in sound__problem(system_db ,gate_invoking_account ,view.operation ,value)]
    return list__problem
  finally:
    system_db.close()

def sound__problem(system_db ,asking ,operation ,value):
  """
  The problems the records find with a sound request by the system account
  asking; see Sound.py, whose checks the work functions make again under
  the lock.
  """
  try:
    storage_db ,account__asking = record.row__storage_account(system_db ,asking)
  except record.RecordError as error:
    return [str(error)]
  try:
    if Sound.login__of(storage_db ,account__asking) is None:
      return [f"{asking} is in no tree whose login account is on its storage"]
    if operation == "sound_route_show":
      return []
    if operation == "sound_router_ensure":
      return [] if Sound.is__login(account__asking) else [f"{asking} is not a login account, so it starts no other router"]
    if operation == "sound_bus_add":
      return Sound.bus__problem(storage_db ,account__asking ,value[0] or None)
    if operation in ("sound_bus_enable" ,"sound_bus_disable" ,"sound_bus_volume_set" ,"sound_bus_weight_set"):
      return Sound.bus__problem(storage_db ,account__asking ,value[0])
    if operation == "sound_bus_renumber":
      return Sound.bus__problem(storage_db ,account__asking)
    if operation == "sound_device_volume_set":
      return Sound.device_volume__problem(storage_db ,account__asking ,value[0] ,value[1] ,value[2])
    if operation == "sound_device_delete":
      return Sound.device_delete__problem(storage_db ,account__asking ,value[0])
    if operation == "sound_device_label_set":
      return Sound.device_label__problem(storage_db ,account__asking ,value[0] ,value[1])
    if operation == "sound_device_report":
      return [] if Sound.is__login(account__asking) else [f"{asking} is not a login account, so it has no devices to report"]
    if operation in ("sound_bus_link" ,"sound_bus_unlink"):
      return Sound.bus_link__problem(storage_db ,account__asking ,value[0] ,value[1])
    if operation == "sound_bus_remove":
      return Sound.bus_remove__problem(system_db ,storage_db ,account__asking ,value[0])
    if operation in ("sound_device_issue" ,"sound_device_revoke"):
      return Sound.device_issue__problem(storage_db ,account__asking ,value[0] ,value[1] ,operation == "sound_device_issue")
    name = value[0]
    if name == asking:
      account = account__asking
    else:
      found = record.account__below(system_db ,asking ,name ,("active",) ,is__mounted=False)
      if found:
        return found
      row = record.system_map__in_use(system_db ,name)
      account = storage_db.execute("SELECT * FROM account WHERE database_uid = ?" ,(row["database_uid"],)).fetchone()
    if operation in ("sound_show" ,"sound_health_show" ,"sound_router_start"):
      return []
    if operation in ("sound_permit_issue" ,"sound_permit_revoke"):
      return Sound.permit_issue__problem(storage_db ,account__asking ,account ,value[1])
    if operation in ("sound_own_on" ,"sound_own_off"):
      return Sound.own_set__problem(storage_db ,account__asking ,account ,value[1])
    if operation in ("sound_account_volume_set" ,"sound_account_weight_set"):
      return Sound.account_volume__problem(storage_db ,account__asking ,account ,value[1] ,value[2])
    return [f"{operation} is not a sound request the guard knows"]
  finally:
    storage_db.close()

def is__usable(entry ,fpa__checked ,mode):
  """
  Whether the account of the pwd entry can open fpa__checked for mode, as
  os.access says when asked with that account's ids: the kernel applies the
  file's mode and ACL, as it would for that account. Asked in a child
  process, as the guard runs with root's rights.
  """
  pid = os.fork()
  if pid == 0:
    try:
      os.setgroups(os.getgrouplist(entry.pw_name ,entry.pw_gid))
      os.setresgid(entry.pw_gid ,entry.pw_gid ,entry.pw_gid)
      os.setresuid(entry.pw_uid ,entry.pw_uid ,entry.pw_uid)
      os._exit(0 if os.access(fpa__checked ,mode) else 1)
    except BaseException:
      os._exit(2)
  _ ,status = os.waitpid(pid ,0)
  return os.waitstatus_to_exitcode(status) == 0

def display_file__problem(system_db ,fpa__checked ,what ,asking ,is__kind ,kind ,mode):
  """
  None when fpa__checked is of the kind, reached through no symbolic link,
  owned by the asking account or by an account above it in the tree, and
  usable by the asking account for mode. Returns (problem ,owner): the pwd
  entry of the file's owner, None when the file cannot be read.
  """
  if os.path.realpath(fpa__checked) != fpa__checked:
    return f"{what} {fpa__checked} is reached through a symbolic link" ,None
  try:
    st = os.lstat(fpa__checked)
  except OSError as error:
    return f"{what} {fpa__checked}: {error.strerror}" ,None
  if not is__kind(st.st_mode):
    return f"{what} {fpa__checked} is not a {kind}" ,None
  try:
    owner = pwd.getpwuid(st.st_uid)
  except KeyError:
    return f"{what} {fpa__checked} is owned by uid {st.st_uid}, which no account has" ,None
  if owner.pw_uid != asking.pw_uid:
    found = record.account__below(system_db ,owner.pw_name ,asking.pw_name ,("active",) ,is__mounted=False)
    if found:
      return f"{what} {fpa__checked} is owned by {owner.pw_name}, neither the asking account nor one above it" ,owner
  if not is__usable(asking ,fpa__checked ,mode):
    return f"{what} {fpa__checked} is not usable by {asking.pw_name}; an account above it gives its display by entering it" ,owner
  return None ,owner

def check_filesystem(list__instruction_view ,data ,constraint ,gate_invoking_account):
  asking = pwd.getpwnam(gate_invoking_account)
  list__view = [view for view in list__instruction_view if view.operation in ("enter" ,"window_open" ,"file_open")]
  if not list__view:
    return []
  try:
    system_db = record.open__system()
  except record.RecordError as error:
    return [str(error)]
  try:
    list__problem = []
    for view in list__view:
      at = f"@{view.index} {view.operation}: "
      display = literal(view)[2 if view.operation == "file_open" else 1]
      if display["wayland_display"]:
        problem ,owner = display_file__problem(system_db ,display["wayland_display"] ,"Wayland socket" ,asking
                                               ,stat.S_ISSOCK ,"socket" ,os.R_OK | os.W_OK)
        if problem is None and not display["wayland_display"].startswith(f"/run/user/{owner.pw_uid}/"):
          problem = f"Wayland socket {display['wayland_display']} is not in its owner's runtime directory, /run/user/{owner.pw_uid}/"
        if problem: list__problem.append(at + problem)
      if display["xauthority"]:
        problem ,_ = display_file__problem(system_db ,display["xauthority"] ,"X authority file" ,asking
                                           ,stat.S_ISREG ,"regular file" ,os.R_OK)
        if problem: list__problem.append(at + problem)
    return list__problem
  finally:
    system_db.close()

LIST__CHECK = (
  ("language" ,check_language)
  ,("constraint" ,check_constraint)
  ,("record" ,check_record)
  ,("filesystem" ,check_filesystem)
)
