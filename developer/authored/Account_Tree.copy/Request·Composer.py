# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Request·Composer - the person's side of the request gate.

The person's Account-Tree program is its own Man-In-Grey orchestrator: it
composes a journal of one request with Man-In-Grey's journal interface, from
the definition in Request·Language.py, invokes the request gate with it
through Man_In_Grey.admit, and decodes the result. It runs under the
person's account, which the gate learns from the kernel as its real uid.

  RequestError        a request was refused or failed; it carries what the
                      gate, the guard and the interpreter said
  request             compose a journal of one request, give it to the gate,
                      and decode the result
  enter               ask to enter a child account; the terminal of the session
  make_child_account  ask to make an account below this one; its name and uids
  deallocate          ask to deallocate an account below this one
  account_rename      ask to give an account below this one another short name
  share_with          ask to share an account with others
  share_remove        ask to end shares
  sound_show          ask what the window shows of an account's sound
  sound_permit_issue  ask to issue a permit, or to revoke it
  sound_own_set       ask to turn the login account's heading or own box on or off
  sound_bus_add       ask to add a bus, and the other bus requests
  sound_bus_remove    ask to delete a bus
  sound_route_show    ask what this account's router is to do
  file_list           ask for the entries of a directory, and the other file
                      requests: file_copy, file_share, file_unshare,
                      file_delete, file_rename, file_directory_make and
                      file_open
  list__done          what the interpreter reported doing, from a request's output
  list__reason        why a request was refused or failed, from its output

The gate is the installed one, setuid root. The journal is composed against
the definition beside this file, so this file and the installed guard are
to be of the same installation; when they differ, the guard refuses the
journal as composed against another definition.
"""

import os ,re ,sys ,tempfile ,threading
from pathlib import Path

DIRPA__HERE = Path(__file__).resolve().parent
FPA__GATE__REQUEST = Path("/usr/local/lib/Account-Tree/Account_Tree__Gate/Account_Tree__Gate·Request")

def dirpa__Man_In_Grey():
  """
  Man-In-Grey's modules: Man_In_Grey/ beside this file where Account-Tree is
  installed, or the project's Man-In-Grey dependency where it is promoted.
  """
  installed = DIRPA__HERE / "Man_In_Grey"
  if installed.is_dir():
    return installed
  return (DIRPA__HERE.parent.parent / "shared" / "project-dependency" / "Man-In-Grey" / "Man_In_Grey").resolve()

if str(dirpa__Man_In_Grey()) not in sys.path:
  sys.path.insert(1 ,str(dirpa__Man_In_Grey()))

import Language
import Journal
import Journal·Interface
import Man_In_Grey
import Request·Language as language_module


class RequestError(Exception):
  """A request was refused or failed. Its output is what the gate, guard and interpreter said."""
  def __init__(self ,message ,output=""):
    super().__init__(message)
    self.output = output


def definition():
  return Language.Definition(language_module.NAME ,language_module.DEFINITION)

def stamp__file(fpa):
  "what changes when a file is installed again: its inode, size and time of change; None when it is gone"
  try:
    st = os.stat(fpa)
  except OSError:
    return None
  return (st.st_ino ,st.st_size ,st.st_mtime_ns)

FPA__LANGUAGE = Path(language_module.__file__).resolve()
STAMP__LANGUAGE = stamp__file(FPA__LANGUAGE)

def is__updated():
  """
  Whether the request language on disk is no longer the one this program
  loaded: Account-Tree was installed again after it started. The guard
  refuses a journal composed against another definition, so a long-running
  program, a window or a router, is to start again rather than ask.
  """
  return stamp__file(FPA__LANGUAGE) != STAMP__LANGUAGE

UPDATED = ("Account-Tree was installed again after this program started, and the request gate now takes requests"
           " in another form; start the program again")

LOCK__ADMIT = threading.Lock()

def is__admit_given_output():
  "whether Man-In-Grey's admit takes fd__output, Man-In-Grey pass 1 and later"
  import inspect
  return "fd__output" in inspect.signature(Man_In_Grey.admit).parameters

def admit__quiet(journal_bytes):
  """
  Invoke the request gate with the journal, keeping what the gate, the guard
  and the interpreter write off the person's terminal: it goes to the system
  log anyway, and is handed back to be shown when the request fails.
  Returns (status ,result ,list__fd ,output).

  The gate is given a file of its own for its standard output and standard
  error, so requests from several threads run at once: a files window
  making a long transfer leaves another window, and the main window's
  listings and polls, free to ask in the meantime.

  A Man-In-Grey from before its pass 1 has no such parameter, and the gate
  then writes on this process's descriptors 1 and 2, which are pointed at
  the file for the length of the request. Those belong to the whole process,
  so then one request at a time does it, and the others wait for it.
  """
  if not FPA__GATE__REQUEST.is_file():
    raise RequestError(f"the request gate is not installed at {FPA__GATE__REQUEST}; run Account-Tree_install")
  with tempfile.TemporaryFile() as output:
    if is__admit_given_output():
      status ,result ,list__fd = Man_In_Grey.admit(FPA__GATE__REQUEST ,journal_bytes ,fd__output=output.fileno())
    else:
      with LOCK__ADMIT:
        sys.stdout.flush(); sys.stderr.flush()
        saved = os.dup(1) ,os.dup(2)
        os.dup2(output.fileno() ,1); os.dup2(output.fileno() ,2)
        try:
          status ,result ,list__fd = Man_In_Grey.admit(FPA__GATE__REQUEST ,journal_bytes)
        finally:
          os.dup2(saved[0] ,1); os.dup2(saved[1] ,2)
          os.close(saved[0]); os.close(saved[1])
    output.seek(0)
    return status ,result ,list__fd ,output.read().decode("utf-8" ,"replace")

def display__here():
  """
  The display of the session this program runs in, as the enter request
  takes it: DISPLAY, the Wayland socket's absolute path, and the X
  authority file, each empty where there is none.
  """
  wayland = os.environ.get("WAYLAND_DISPLAY" ,"")
  if wayland and not os.path.isabs(wayland):
    dirpa__runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    wayland = os.path.join(dirpa__runtime ,wayland)
  return {
    "display": os.environ.get("DISPLAY" ,"")
    ,"wayland_display": os.path.normpath(wayland) if wayland else ""
    ,"xauthority": os.environ.get("XAUTHORITY" ,"") if os.environ.get("DISPLAY") else ""
  }

def request(what ,operation ,list__argument ,result_type=None):
  """
  Compose a journal of one request, operation(*list__argument), writing its
  last argument when result_type is given, and give it to the request gate.
  Returns (value ,output): the result's value, None for a request with no
  result, and what the gate, the guard and the interpreter said. Raises
  RequestError, naming what was asked, as what.
  """
  if is__updated():
    raise RequestError(f"{what} was not made: {UPDATED}")
  composed = Journal·Interface.JournalComposed(definition())
  journal_iface = Journal·Interface.JournalInterface(composed)
  if result_type is not None:
    variable = journal_iface.declare(result_type ,result_type)
    getattr(journal_iface ,operation)(*list__argument ,variable)
    journal_iface.result(variable)
  else:
    getattr(journal_iface ,operation)(*list__argument)
  status ,result ,list__fd ,output = admit__quiet(composed.encode())
  try:
    if status != 0:
      raise RequestError(f"{what} was not carried out (gate exit status {status})" ,output)
    if result_type is None:
      return None ,output
    if not result:
      raise RequestError(f"{what}: the request gate handed back no result" ,output)
    try:
      type_name ,value = Journal.decode_result(result ,list__fd)
    except Journal.JournalError as error:
      raise RequestError(f"{what}: the request gate handed back a result that cannot be read: {error}" ,output)
    problem = definition().value_problem(value ,result_type ,"the result") if type_name == result_type else f"the result is a {type_name}"
    if problem:
      raise RequestError(f"{what}: {problem}, not a {result_type}" ,output)
  except RequestError:
    for fd in list__fd:
      os.close(fd)
    raise
  return value ,output

def list__done(output):
  "the lines the interpreter wrote, its report of what it did, without the tag that marks them"
  return [line[len("interpreter: "):] for line in output.splitlines() if line.startswith("interpreter: ")]

# the place and name of an instruction, before what is said of it: "@0 file_list: "
PATTERN__INSTRUCTION = re.compile(r"^@[0-9]+ \w+: ")

def list__reason(output):
  """
  Why a request was refused or failed, from its output: what the guard found
  broken, or the errors the interpreter reported, without the tags that mark
  them and the request's place in its journal. When neither said, as when the gate itself could not run, every line
  that speaks of a refusal or a failure.
  """
  list__broken ,list__error ,list__failed ,list__other = [] ,[] ,[] ,[]
  for line in (output or "").splitlines():
    party ,_ ,rest = line.partition(": ")
    tag ,_ ,message = rest.partition(": ")
    message = PATTERN__INSTRUCTION.sub("" ,message)
    if party == "guard" and tag.endswith("-broken"):
      list__broken.append(message)
    elif party == "interpreter" and tag == "error":
      list__error.append(message)
    elif party == "interpreter" and tag == "execution-failed":
      list__failed.append(message)
    elif any(word in line for word in ("refused" ,"failed" ,"error" ,"cannot")):
      list__other.append(line.strip())
  # an execution-failed line gathers the errors reported before it, so it is given only when there are none
  return list__broken or list__error or list__failed or list__other

def enter(account_name ,display=None ,terminal_type=None):
  """
  Ask to enter account_name, a child account below this program's account.
  Returns the descriptor of the master side of the session's terminal, which
  is the caller's to relay to and close. Raises RequestError.
  """
  value ,_ = request(f"the request to enter {account_name}" ,"enter"
                     ,[account_name ,display if display is not None else display__here()
                       ,terminal_type or os.environ.get("TERM") or "dumb"] ,"session")
  return value["pty"]

def command_run(account_name ,command ,display=None):
  """
  Ask to run command in account_name, an account below this program's
  account, in a session of it with no terminal, on this program's display.
  Returns output. Raises RequestError.
  """
  return request(f"the request to run a command in {account_name}" ,"command_run"
                 ,[account_name ,display if display is not None else display__here() ,command])[1]

def window_open(account_name ,display=None):
  """
  Ask to open the window of account_name, an account below this program's
  account, running under account_name, on this program's display. Returns
  output. Raises RequestError.
  """
  return request(f"the request to open the window of {account_name}" ,"window_open"
                 ,[account_name ,display if display is not None else display__here()])[1]

def make_child_account(account_name):
  """
  Ask to make the account account_name, an absolute name whose parent is
  this account or one below it. Returns ({"name" ,"database_uid"
  ,"system_uid"} ,output). Raises RequestError.
  """
  return request(f"the request to make {account_name}" ,"make_child_account" ,[account_name] ,"made")

def share_with(account_name ,list__member):
  "Ask to share account_name with each account of list__member. Returns output. Raises RequestError."
  return request(f"the request to share {account_name}" ,"share_with" ,[account_name ,list(list__member)])[1]

def share_remove(account_name ,list__member):
  "Ask to end the share of account_name with each account of list__member. Returns output. Raises RequestError."
  return request(f"the request to end shares of {account_name}" ,"share_remove" ,[account_name ,list(list__member)])[1]

def deallocate(account_name):
  "Ask to deallocate account_name. Returns output. Raises RequestError."
  return request(f"the request to deallocate {account_name}" ,"deallocate" ,[account_name])[1]

def account_rename(account_name ,short_name):
  "Ask to give account_name, below this program's account, the short name short_name. Returns output. Raises RequestError."
  return request(f"the request to rename {account_name}" ,"account_rename" ,[account_name ,short_name])[1]

def sound_show(account_name):
  "Ask what the window shows of account_name's sound; the sound value of Request·Language.py. Raises RequestError."
  return request(f"the request to show the sound of {account_name}" ,"sound_show" ,[account_name] ,"sound")[0]

def sound_permit_issue(account_name ,permit ,is__issue):
  """
  Ask to issue account_name the permit, grant, its grant switch, or a bus
  end, as 1.gather, or, with is__issue False, to revoke it. Returns output.
  Raises RequestError.
  """
  if is__issue:
    return request(f"the request to issue {account_name} the permit {permit}" ,"sound_permit_issue" ,[account_name ,permit])[1]
  return request(f"the request to revoke the permit {permit} of {account_name}" ,"sound_permit_revoke" ,[account_name ,permit])[1]

def sound_device_issue(device ,permit ,is__issue):
  """
  Ask to set a device row, the device by its node name: with permit grant
  its switch, or put it on a bus end, as 1.broadcast; with is__issue False,
  the reverse. Returns output. Raises RequestError.
  """
  operation = "sound_device_issue" if is__issue else "sound_device_revoke"
  return request(f"the request to {'set' if is__issue else 'clear'} {permit} of {device}" ,operation ,[device ,permit])[1]

def sound_own_set(account_name ,switch ,is__on):
  """
  Ask to turn one of account_name's own switches on, or off with is__on
  False: master.<end> or self.<end>. Returns output. Raises RequestError.
  """
  operation = "sound_own_on" if is__on else "sound_own_off"
  return request(f"the request to turn the {switch} switch of {account_name} {'on' if is__on else 'off'}" ,operation
                 ,[account_name ,switch])[1]

def sound_bus_add(after):
  "Ask to add a bus right of bus after, or at the right end for 0. Returns output. Raises RequestError."
  return request("the request to add a bus" ,"sound_bus_add" ,[after])[1]

def sound_bus_enable(bus__number ,is__on):
  "Ask to enable bus bus__number, or with is__on False disable it. Returns output. Raises RequestError."
  operation = "sound_bus_enable" if is__on else "sound_bus_disable"
  return request(f"the request to {'enable' if is__on else 'disable'} bus {bus__number}" ,operation ,[bus__number])[1]

def sound_bus_renumber():
  "Ask to number the buses 1, 2, 3 from left to right. Returns output. Raises RequestError."
  return request("the request to renumber the buses" ,"sound_bus_renumber" ,[])[1]

def sound_bus_volume_set(bus__number ,volume__percent ,limit__percent ,is__mute):
  "Ask to set the broadcast volume of bus bus__number. Returns output. Raises RequestError."
  return request(f"the request to set the volume of bus {bus__number}" ,"sound_bus_volume_set"
                 ,[bus__number ,volume__percent ,limit__percent ,is__mute])[1]

def sound_bus_weight_set(bus__number ,volume__percent ,limit__percent ,is__mute):
  "Ask to set the input weight of bus bus__number's gather end. Returns output. Raises RequestError."
  return request(f"the request to set the input weight of bus {bus__number}" ,"sound_bus_weight_set"
                 ,[bus__number ,volume__percent ,limit__percent ,is__mute])[1]

def sound_account_weight_set(account_name ,volume__percent ,limit__percent ,is__mute):
  "Ask to set the input weight of account_name, the volume of what its programs hear. Returns output. Raises RequestError."
  return request(f"the request to set the input weight of {account_name}" ,"sound_account_weight_set"
                 ,[account_name ,volume__percent ,limit__percent ,is__mute])[1]

def sound_account_volume_set(account_name ,volume__percent ,limit__percent ,is__mute):
  "Ask to set the volume of what account_name's programs produce. Returns output. Raises RequestError."
  return request(f"the request to set the volume of {account_name}" ,"sound_account_volume_set"
                 ,[account_name ,volume__percent ,limit__percent ,is__mute])[1]

def sound_device_volume_set(device ,volume__percent ,limit__percent ,is__mute):
  "Ask to set the volume of a device: a source's broadcast strength, a sink's input weight. Returns output. Raises RequestError."
  return request(f"the request to set the volume of {device}" ,"sound_device_volume_set"
                 ,[device ,volume__percent ,limit__percent ,is__mute])[1]

def sound_device_delete(device):
  "Ask to delete the device row device, its device not on this system. Returns output. Raises RequestError."
  return request(f"the request to delete the device row {device}" ,"sound_device_delete" ,[device])[1]

def sound_device_label_set(device ,label):
  "Ask to give the device row device the name label, or with an empty label, its device's description. Returns output. Raises RequestError."
  return request(f"the request to name the device row {device}" ,"sound_device_label_set" ,[device ,label])[1]

def sound_device_report(list__device_report):
  "Report the devices of this hub's PipeWire. Returns output. Raises RequestError."
  return request("the request to record the devices" ,"sound_device_report" ,[list__device_report])[1]

def sound_bus_remove(bus__number):
  "Ask to remove bus bus__number of this account's tree. Returns output. Raises RequestError."
  return request(f"the request to remove bus {bus__number}" ,"sound_bus_remove" ,[bus__number])[1]

def sound_bus_link(number__from ,number__to ,is__issue):
  """
  Ask to link the broadcast end of bus number__from to the gather end of bus
  number__to, or, with is__issue False, to unlink them. Returns output.
  Raises RequestError.
  """
  operation = "sound_bus_link" if is__issue else "sound_bus_unlink"
  return request(f"the request to {'link' if is__issue else 'unlink'} bus {number__from} broadcast to bus {number__to} gather"
                 ,operation ,[number__from ,number__to])[1]

def sound_health_show(account_name):
  "Ask for the health of account_name's sound and of each account below it. Returns the list. Raises RequestError."
  return request(f"the request to show the health of the sound of {account_name}" ,"sound_health_show" ,[account_name] ,"list__sound_health")[0]

def sound_router_ensure():
  """
  Ask, for the login account, to start each router of its tree that is not
  running. Returns (the names started ,output), where output says why one
  could not be. Raises RequestError.
  """
  return request("the request to start the routers not running" ,"sound_router_ensure" ,[] ,"list__account_name")

def sound_router_start(account_name):
  "Ask to start the sound router of account_name. Returns output. Raises RequestError."
  return request(f"the request to start the sound router of {account_name}" ,"sound_router_start" ,[account_name])[1]

def sound_route_show():
  "Ask what this account's router is to do; the route value of Request·Language.py. Raises RequestError."
  return request("the request to show the route" ,"sound_route_show" ,[] ,"route")[0]

FILE_OPTION__DEFAULT = {"exist": "refuse" ,"merge": "skip" ,"is__move": False}

def file_list(account_name ,path):
  """
  Ask for the entries of a directory of account_name, path from its home when
  not absolute; the file_listing value of Request·Language.py. Raises
  RequestError.
  """
  return request(f"the request to list {path or 'the home'} of {account_name}" ,"file_list"
                 ,[account_name ,path] ,"file_listing")[0]

def file_copy(source_name ,list__path ,target_name ,path ,option=None):
  """
  Ask to copy, or with option is__move to move, the items list__path of
  source_name into path of target_name. option holds any of the keys of
  FILE_OPTION__DEFAULT; the others keep their default. Returns output. Raises
  RequestError.
  """
  value = dict(FILE_OPTION__DEFAULT)
  value.update(option or {})
  verb = "move" if value["is__move"] else "copy"
  return request(f"the request to {verb} from {source_name} to {target_name}" ,"file_copy"
                 ,[source_name ,list(list__path) ,target_name ,path ,value])[1]

def file_share(account_name ,list__path ,list__member):
  """
  Ask to share account_name with each account of list__member and open the
  items list__path of its home to its group. Returns output. Raises RequestError.
  """
  return request(f"the request to share items of {account_name}" ,"file_share"
                 ,[account_name ,list(list__path) ,list(list__member)])[1]

def file_unshare(account_name ,list__path):
  "Ask to close the items list__path of account_name's home to its group. Returns output. Raises RequestError."
  return request(f"the request to unshare items of {account_name}" ,"file_unshare"
                 ,[account_name ,list(list__path)])[1]

def file_delete(account_name ,list__path):
  """
  Ask to delete the items list__path of account_name, and everything below
  them, for good; the caller has the person confirm it first. Returns output.
  Raises RequestError.
  """
  return request(f"the request to delete items of {account_name}" ,"file_delete"
                 ,[account_name ,list(list__path)])[1]

def file_directory_make(account_name ,path):
  """
  Ask to make the directory path of account_name, under it. Returns output.
  Raises RequestError.
  """
  return request(f"the request to make the directory {path} of {account_name}" ,"file_directory_make"
                 ,[account_name ,path])[1]

def file_rename(account_name ,path ,name):
  """
  Ask to give the item path of account_name the name name in its own
  directory; a name already there is not replaced. Returns output. Raises
  RequestError.
  """
  return request(f"the request to rename {path} of {account_name}" ,"file_rename"
                 ,[account_name ,path ,name])[1]

def file_open(account_name ,path ,display=None):
  "Ask to open a file of account_name under it, on this display. Returns output. Raises RequestError."
  return request(f"the request to open {path} of {account_name}" ,"file_open"
                 ,[account_name ,path ,display if display is not None else display__here()])[1]
