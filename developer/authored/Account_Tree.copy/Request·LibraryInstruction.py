# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Request·LibraryInstruction - the implementation of the Request instructions.

The interpreter makes one LibraryInstruction for each journal and calls its
functions, one for each operation specifier of the definition,
Request·Language.py, given each instruction's arguments by position. It runs
with root's rights, once the guard has passed the journal.

enter starts a login session of a child account on a new terminal, as
machinectl shell does, and as systemd-machined does for it:

  1. it lets the child account open windows on the asking account's display:
     an ACL on the Wayland socket and on the runtime directory holding it, and
     for X, xhost +SI:localuser:<child>, run under the asking account with its
     X authority file;
  2. it makes a pseudo-terminal pair, and gives the side a session uses, the
     slave, to the child account;
  3. it has systemd start the child account's login shell on that slave as a
     transient service, under the child account, with PAMName=login, so the
     session is opened through PAM as a login is: logind registers it, the
     child account's user manager starts, and XDG_RUNTIME_DIR and the
     session bus are set. Type=exec makes systemd-run return once the shell
     has been executed, so the shell holds the terminal by then;
  4. it writes the master side, a descriptor, to the session variable. The
     interpreter sends it to the gate beside the result, and the gate hands
     it to the asking program, which relays its own terminal to it.

A process the session starts runs under the child account. The display, once
given to the account, is not taken back when the session ends; it lasts as long as the
display does.

make_child_account and deallocate call the work functions of ChildAccount.py,
account_rename that of ChildAccount·Rename.py, share_with and share_remove
those of Share.py, and the sound requests those of Sound.py, which
Account-Tree_admin calls too. Those report through a Common.Log, which prints
to standard output; the interpreter's standard output is for its verdict
alone, so they are given LogInterpreter, which reports each line as the
interpreter's own, on standard error.
"""

import grp ,os ,pwd ,secrets ,subprocess

import Common
import ChildAccount
import ChildAccount·Rename
import Notice
import Share
import Sound
import SystemAccount as sa
import Transfer
import Share·File as ShareFile

SHELL__DEFAULT = "/bin/sh"
FPA__ACCOUNT_TREE = os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"Account-Tree")


class RequestError(Exception):
  """A request cannot be carried out."""


def directory__enter(entry):
  """
  Where enter starts the shell of the system account entry: the workspace in
  its home, when the home has one, a directory and not a link; otherwise the
  home, '~' to systemd. HOME stays the home either way, so the programs the
  shell runs find their dot files there.
  """
  dirpa__workspace = os.path.join(entry.pw_dir ,Common.DIRN__WORKSPACE)
  if os.path.isdir(dirpa__workspace) and not os.path.islink(dirpa__workspace):
    return dirpa__workspace
  return "~"

def shell__of(entry):
  "the login shell of a system account, or SHELL__DEFAULT when it names none"
  return entry.pw_shell if entry.pw_shell and os.path.isabs(entry.pw_shell) else SHELL__DEFAULT

def session__environment(display):
  """
  (the session type, tty, x11 or wayland ,the systemd-run --setenv
  arguments) for a session given display
  """
  if display["wayland_display"]:
    session_type = "wayland"
  elif display["display"]:
    session_type = "x11"
  else:
    session_type = "tty"
  list__setenv = [f"--setenv=XDG_SESSION_TYPE={session_type}"]
  if display["display"]:
    list__setenv.append(f"--setenv=DISPLAY={display['display']}")
  if display["wayland_display"]:
    list__setenv.append(f"--setenv=WAYLAND_DISPLAY={display['wayland_display']}")
  return session_type ,list__setenv

def run(log ,argument ,what ,**option):
  """
  Run a program with its output kept from the gate's standard output, which
  is for the verdict alone; its error lines are logged. Raises RequestError
  when it fails.
  """
  try:
    completed = subprocess.run(argument ,capture_output=True ,text=True ,**option)
  except OSError as error:
    raise RequestError(f"{what}: cannot run {argument[0]}: {error.strerror}")
  for line in completed.stderr.splitlines():
    if line.strip(): log("said" ,f"{argument[0]}: {line}")
  if completed.returncode != 0:
    raise RequestError(f"{what}: {argument[0]} exited {completed.returncode}")
  return completed.stdout

class LogInterpreter(Common.Log):
  """A Common.Log whose lines are the interpreter's: each goes to log(tag ,message), on standard error."""

  def __init__(self ,log):
    super().__init__(False)
    self._log = log
    self.list__error = []

  def line(self ,tag ,subject ,reason=None):
    self.count[tag] = self.count.get(tag ,0) + 1
    self._log(tag.replace(" " ,"-") ,subject + (f" ({reason})" if reason else ""))

  def error(self ,subject ,reason):
    self.count_of__error += 1
    self.list__error.append(f"{subject}: {reason}")
    self._log("error" ,f"{subject}: {reason}")

  def warning(self ,subject ,reason):
    self.count_of__warning += 1
    self._log("warning" ,f"{subject}: {reason}")

  def failure(self ,what):
    "a RequestError saying what stopped, from the errors logged"
    return RequestError(f"{what}: " + ("; ".join(self.list__error) or "it stopped"))

class LibraryInstruction:

  def __init__(self ,constraint ,gate_invoking_account ,log):
    self._log = log
    self._asking = pwd.getpwnam(gate_invoking_account)
    self._list__fd__close = []   # descriptors to close in release(); not one handed back

  # ------------------------------------------------------------------------------
  # the display

  def display__give(self ,child ,display):
    asking = self._asking
    if display["wayland_display"]:
      socket = display["wayland_display"]
      run(self._log ,["setfacl" ,"-m" ,f"u:{child.pw_uid}:x" ,os.path.dirname(socket)] ,"the Wayland socket's directory")
      run(self._log ,["setfacl" ,"-m" ,f"u:{child.pw_uid}:rw" ,socket] ,"the Wayland socket")
      self._log("given" ,f"{child.pw_name} the Wayland socket {socket}")
    if display["display"]:
      env = {"PATH": "/usr/bin:/bin" ,"HOME": asking.pw_dir ,"DISPLAY": display["display"]}
      if display["xauthority"]:
        env["XAUTHORITY"] = display["xauthority"]
      # under the asking account: its X authority file is its own, and the
      # display is given with no more right than the display's owner has
      run(self._log ,["xhost" ,f"+SI:localuser:{child.pw_name}"] ,f"the X display {display['display']}"
          ,env=env ,cwd="/" ,user=asking.pw_uid ,group=asking.pw_gid
          ,extra_groups=os.getgrouplist(asking.pw_name ,asking.pw_gid))
      self._log("given" ,f"{child.pw_name} the X display {display['display']}")

  # ------------------------------------------------------------------------------
  # the instructions

  def enter(self ,account_name ,display ,terminal_type ,session):
    child = sa.system_account(account_name)
    if child is None:
      raise RequestError(f"there is no system account {account_name}")
    self.display__give(child ,display)

    fd__master ,fd__slave = os.openpty()
    self._list__fd__close += [fd__master ,fd__slave]
    fpa__slave = os.ttyname(fd__slave)
    try:
      gid__tty = grp.getgrnam("tty").gr_gid
    except KeyError:
      gid__tty = child.pw_gid
    os.fchown(fd__slave ,child.pw_uid ,gid__tty)
    os.fchmod(fd__slave ,0o620)

    shell = shell__of(child)
    unit = f"Account-Tree_enter-{child.pw_uid}-{secrets.token_hex(4)}"
    session_type ,list__setenv = session__environment(display)
    list__setenv.append(f"--setenv=TERM={terminal_type}")
    # The login shell is started by sh, which first gives the display to the
    # child account's user manager, so the programs it starts, such as those
    # D-Bus activates, find the display too.
    if session_type == "tty":
      command = [shell ,"-l"]
    else:
      command = ["/bin/sh" ,"-c"
                 ,'systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XDG_SESSION_TYPE 2>/dev/null; exec "$0" -l'
                 ,shell]
    run(self._log ,["systemd-run" ,"--quiet" ,"--collect" ,f"--unit={unit}" ,"--service-type=exec"
                    ,f"--uid={child.pw_uid}" ,f"--gid={child.pw_gid}"
                    ,"--property=PAMName=login"
                    ,f"--property=TTYPath={fpa__slave}"
                    ,"--property=StandardInput=tty" ,"--property=StandardOutput=tty" ,"--property=StandardError=tty"
                    ,"--property=TTYReset=yes" ,"--property=TTYVHangup=yes"
                    ,f"--property=WorkingDirectory={directory__enter(child)}"
                    ,*list__setenv ,"--" ,*command]
        ,f"the session of {child.pw_name}")
    self._log("entered" ,f"{child.pw_name} on {fpa__slave}, as the unit {unit}.service, shell {shell}")
    self._list__fd__close.remove(fd__master)
    session.append({"pty": fd__master})

  def window_open(self ,account_name ,display):
    """
    The window runs as a session of the child account, as enter's shell
    does, with no terminal: the child's login shell, so the window finds the
    programs and the Python a shell of the child's would, gives the display to
    the child's user manager and runs Account-Tree window for the child. What
    the window writes goes to the journal, under the unit's name.
    """
    child = sa.system_account(account_name)
    if child is None:
      raise RequestError(f"there is no system account {account_name}")
    unit = self.session__start(child ,display ,"window" ,'exec "$0" window .' ,FPA__ACCOUNT_TREE)
    self._log("opened" ,f"the window of {child.pw_name}, under {child.pw_name}, as the unit {unit}.service;"
              f" what it writes is read with journalctl -u {unit}")

  def command_run(self ,account_name ,display ,command):
    """
    The command runs as a session of the account, as window_open's window
    does, with no terminal: the account's login shell runs it, by eval, so it
    is read as a line typed at that shell would be. What it writes goes to
    the journal, under the unit's name.
    """
    child = sa.system_account(account_name)
    if child is None:
      raise RequestError(f"there is no system account {account_name}")
    unit = self.session__start(child ,display ,"command" ,'eval "$0"' ,command)
    self._log("ran" ,f"{command} under {child.pw_name}, as the unit {unit}.service;"
              f" what it writes is read with journalctl -u {unit}")

  def session__start(self ,child ,display ,what ,script ,argument):
    """
    Start a session of the child account with no terminal, on display, given
    to the child first: its login shell, so the program started finds the
    programs and the Python a shell of the child's would, gives the display
    to the child's user manager and runs script, with argument as $0.
    Returns the unit's name.
    """
    self.display__give(child ,display)
    unit = f"Account-Tree_{what}-{child.pw_uid}-{secrets.token_hex(4)}"
    _ ,list__setenv = session__environment(display)
    command = [shell__of(child) ,"-l" ,"-c"
               ,"systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XDG_SESSION_TYPE 2>/dev/null; " + script
               ,argument]
    run(self._log ,["systemd-run" ,"--quiet" ,"--collect" ,f"--unit={unit}" ,"--service-type=exec"
                    ,f"--uid={child.pw_uid}" ,f"--gid={child.pw_gid}"
                    ,"--property=PAMName=login"
                    ,"--property=StandardInput=null" ,"--property=StandardOutput=journal" ,"--property=StandardError=journal"
                    ,"--property=WorkingDirectory=~"
                    ,*list__setenv ,"--" ,*command]
        ,f"the {what} of {child.pw_name}")
    return unit

  # ------------------------------------------------------------------------------
  # files

  def file_list(self ,account_name ,file_path ,file_listing):
    try:
      file_listing.append(Transfer.listing__of(account_name ,file_path))
    except Transfer.TransferError as error:
      raise RequestError(f"listing {file_path or 'the home'} of {account_name}: {error}")

  def file_copy(self ,source_name ,list__file_path ,target_name ,file_path ,file_option):
    log = LogInterpreter(self._log)
    verb = "moving" if file_option["is__move"] else "copying"
    try:
      is__done = Transfer.transfer(self._asking.pw_name ,source_name ,list__file_path ,target_name ,file_path
                                   ,file_option ,log)
    except Transfer.TransferError as error:
      raise RequestError(f"{verb} from {source_name} to {target_name}: {error}")
    if not is__done:
      raise log.failure(f"{verb} from {source_name} to {target_name}")

  def file_open(self ,account_name ,file_path ,display):
    child = sa.system_account(account_name)
    if child is None:
      raise RequestError(f"there is no system account {account_name}")
    fpa = Transfer.path__absolute(child ,file_path)
    unit = self.session__start(child ,display ,"open" ,'exec xdg-open "$0"' ,fpa)
    self._log("opened" ,f"{fpa} under {child.pw_name} with xdg-open, as the unit {unit}.service;"
              f" what it writes is read with journalctl -u {unit}")

  def file_share(self ,account_name ,list__file_path ,list__account_name):
    """
    Share account_name with each account of the list, then open the items to
    its group under account_name, and report which accounts can read them.
    """
    log = LogInterpreter(self._log)
    owner = sa.system_account(account_name)
    if owner is None:
      raise RequestError(f"there is no system account {account_name}")
    # every item is checked before the share is made or any bit changed
    self.group__check(owner ,list__file_path ,"sharing")
    if not Share.share__with(account_name ,list__account_name ,log ,False):
      raise log.failure(f"sharing {account_name}")
    self.group__change(owner ,list__file_path ,"group__open" ,"shared" ,"sharing")
    list__member = Share.list__member(account_name)
    self._log("readable" ,f"by the members of the group {account_name}: " + (", ".join(list__member) or "none"))
    Notice.notice__give(Notice.login__of_name(account_name) ,log ,False)

  def file_unshare(self ,account_name ,list__file_path):
    owner = sa.system_account(account_name)
    if owner is None:
      raise RequestError(f"there is no system account {account_name}")
    self.group__check(owner ,list__file_path ,"unsharing")
    self.group__change(owner ,list__file_path ,"group__close" ,"unshared" ,"unsharing")

  def file_delete(self ,account_name ,list__file_path):
    log = LogInterpreter(self._log)
    try:
      is__done = Transfer.delete(account_name ,list__file_path ,log)
    except Transfer.TransferError as error:
      raise RequestError(f"deleting items of {account_name}: {error}")
    if not is__done:
      raise log.failure(f"deleting items of {account_name}")

  def file_directory_make(self ,account_name ,file_path):
    try:
      Transfer.directory_make(account_name ,file_path ,LogInterpreter(self._log))
    except Transfer.TransferError as error:
      raise RequestError(f"making the directory {file_path} of {account_name}: {error}")

  def file_rename(self ,account_name ,file_path ,file_name):
    try:
      Transfer.rename(account_name ,file_path ,file_name ,LogInterpreter(self._log))
    except Transfer.TransferError as error:
      raise RequestError(f"renaming {file_path} of {account_name}: {error}")

  def group__check(self ,owner ,list__file_path ,verb):
    "RequestError, with nothing changed, when an item is outside the home, reached through a link, a link, or not there"
    list__dirpa = [Transfer.path__absolute(owner ,path) for path in list__file_path]
    try:
      list__problem = Transfer.run_under(owner ,ShareFile.list__problem ,owner.pw_dir ,list__dirpa)
    except Transfer.TransferError as error:
      raise RequestError(f"{verb} items of {owner.pw_name}: {error}")
    if list__problem:
      raise RequestError(f"{verb} items of {owner.pw_name}, nothing changed: "
                         + "; ".join(f"{dirpa}: {problem}" for dirpa ,problem in list__problem))

  def group__change(self ,owner ,list__file_path ,function_name ,tag ,verb):
    "run Share·File's function_name under owner on the items, logging each; RequestError when one was not changed"
    list__dirpa = [Transfer.path__absolute(owner ,path) for path in list__file_path]
    try:
      result = Transfer.run_under(owner ,getattr(ShareFile ,function_name) ,owner.pw_dir ,list__dirpa)
    except Transfer.TransferError as error:
      raise RequestError(f"{verb} items of {owner.pw_name}: {error}")
    list__refused = []
    for dirpa ,what in result:
      if what.startswith("not "):
        list__refused.append(f"{dirpa}: {what}")
        self._log("error" ,f"{dirpa}: {what}")
      else:
        self._log(tag ,f"{dirpa} ({what})")
    if list__refused:
      raise RequestError(f"{verb} items of {owner.pw_name}: " + "; ".join(list__refused))

  def make_child_account(self ,account_name ,made):
    log = LogInterpreter(self._log)
    parent ,short_name = account_name.rsplit("·" ,1)
    result = ChildAccount.child__make(parent ,short_name ,log ,False)
    if result is None:
      raise log.failure(f"making {account_name}")
    made.append(result)
    Notice.notice__give(Notice.login__of_name(account_name) ,log ,False)

  def deallocate(self ,account_name):
    log = LogInterpreter(self._log)
    if not ChildAccount.child__deallocate(account_name ,log ,False):
      raise log.failure(f"deallocating {account_name}")

  def account_rename(self ,account_name ,short_name):
    log = LogInterpreter(self._log)
    if not ChildAccount·Rename.child__rename(account_name ,short_name ,log ,False):
      raise log.failure(f"renaming {account_name}")

  def share_with(self ,account_name ,list__account_name):
    log = LogInterpreter(self._log)
    if not Share.share__with(account_name ,list__account_name ,log ,False):
      raise log.failure(f"sharing {account_name}")
    Notice.notice__give(Notice.login__of_name(account_name) ,log ,False)

  def share_remove(self ,account_name ,list__account_name):
    log = LogInterpreter(self._log)
    if not Share.share__remove(account_name ,list__account_name ,log ,False):
      raise log.failure(f"ending shares of {account_name}")
    Notice.notice__give(Notice.login__of_name(account_name) ,log ,False)

  def sound_show(self ,account_name ,sound):
    log = LogInterpreter(self._log)
    value = Sound.sound__of(self._asking.pw_name ,account_name ,log)
    if value is None:
      raise log.failure(f"showing the sound of {account_name}")
    sound.append(value)

  def sound_permit_issue(self ,account_name ,permit):
    log = LogInterpreter(self._log)
    if not Sound.permit__issue(self._asking.pw_name ,account_name ,permit ,True ,log ,False):
      raise log.failure(f"issuing {account_name} the permit {permit}")

  def sound_permit_revoke(self ,account_name ,permit):
    log = LogInterpreter(self._log)
    if not Sound.permit__issue(self._asking.pw_name ,account_name ,permit ,False ,log ,False):
      raise log.failure(f"revoking the permit {permit} of {account_name}")

  def sound_own_on(self ,account_name ,permit):
    log = LogInterpreter(self._log)
    if not Sound.own__set(self._asking.pw_name ,account_name ,permit ,True ,log ,False):
      raise log.failure(f"turning the {permit} switch of {account_name} on")

  def sound_own_off(self ,account_name ,permit):
    log = LogInterpreter(self._log)
    if not Sound.own__set(self._asking.pw_name ,account_name ,permit ,False ,log ,False):
      raise log.failure(f"turning the {permit} switch of {account_name} off")

  def sound_device_issue(self ,device ,permit):
    log = LogInterpreter(self._log)
    if not Sound.device__issue(self._asking.pw_name ,device ,permit ,True ,log ,False):
      raise log.failure(f"setting {permit} of {device}")

  def sound_device_revoke(self ,device ,permit):
    log = LogInterpreter(self._log)
    if not Sound.device__issue(self._asking.pw_name ,device ,permit ,False ,log ,False):
      raise log.failure(f"clearing {permit} of {device}")

  def sound_bus_add(self ,bus__number):
    log = LogInterpreter(self._log)
    if not Sound.bus__add(self._asking.pw_name ,bus__number ,log ,False):
      raise log.failure("adding a bus")

  def sound_bus_enable(self ,bus__number):
    log = LogInterpreter(self._log)
    if not Sound.bus__enable(self._asking.pw_name ,bus__number ,True ,log ,False):
      raise log.failure(f"enabling bus {bus__number}")

  def sound_bus_disable(self ,bus__number):
    log = LogInterpreter(self._log)
    if not Sound.bus__enable(self._asking.pw_name ,bus__number ,False ,log ,False):
      raise log.failure(f"disabling bus {bus__number}")

  def sound_bus_renumber(self):
    log = LogInterpreter(self._log)
    if not Sound.bus__renumber(self._asking.pw_name ,log ,False):
      raise log.failure("renumbering the buses")

  def sound_bus_volume_set(self ,bus__number ,volume__percent ,limit__percent ,is__mute):
    log = LogInterpreter(self._log)
    if not Sound.bus__volume_set(self._asking.pw_name ,bus__number ,volume__percent ,limit__percent ,is__mute ,log ,False):
      raise log.failure(f"setting the volume of bus {bus__number}")

  def sound_bus_weight_set(self ,bus__number ,volume__percent ,limit__percent ,is__mute):
    log = LogInterpreter(self._log)
    if not Sound.bus__volume_set(self._asking.pw_name ,bus__number ,volume__percent ,limit__percent ,is__mute ,log ,False
                                 ,is__weight=True):
      raise log.failure(f"setting the input weight of bus {bus__number}")

  def sound_account_weight_set(self ,account_name ,volume__percent ,limit__percent ,is__mute):
    log = LogInterpreter(self._log)
    if not Sound.account__volume_set(self._asking.pw_name ,account_name ,volume__percent ,limit__percent ,is__mute ,log ,False
                                     ,is__weight=True):
      raise log.failure(f"setting the input weight of {account_name}")

  def sound_account_volume_set(self ,account_name ,volume__percent ,limit__percent ,is__mute):
    log = LogInterpreter(self._log)
    if not Sound.account__volume_set(self._asking.pw_name ,account_name ,volume__percent ,limit__percent ,is__mute ,log ,False):
      raise log.failure(f"setting the volume of {account_name}")

  def sound_device_volume_set(self ,device ,volume__percent ,limit__percent ,is__mute):
    log = LogInterpreter(self._log)
    if not Sound.device__volume_set(self._asking.pw_name ,device ,volume__percent ,limit__percent ,is__mute ,log ,False):
      raise log.failure(f"setting the volume of {device}")

  def sound_device_delete(self ,device):
    log = LogInterpreter(self._log)
    if not Sound.device__delete(self._asking.pw_name ,device ,log ,False):
      raise log.failure(f"deleting the device row {device}")

  def sound_device_label_set(self ,device ,label):
    log = LogInterpreter(self._log)
    if not Sound.device__label(self._asking.pw_name ,device ,label ,log ,False):
      raise log.failure(f"naming the device row {device}")

  def sound_device_report(self ,list__device_report):
    log = LogInterpreter(self._log)
    if not Sound.device__report(self._asking.pw_name ,list__device_report ,log ,False):
      raise log.failure("recording the devices")

  def sound_bus_remove(self ,bus__number):
    log = LogInterpreter(self._log)
    if not Sound.bus__remove(self._asking.pw_name ,bus__number ,log ,False):
      raise log.failure(f"removing bus {bus__number}")

  def sound_bus_link(self ,bus__number__from ,bus__number__to):
    log = LogInterpreter(self._log)
    if not Sound.bus__link(self._asking.pw_name ,bus__number__from ,bus__number__to ,True ,log ,False):
      raise log.failure(f"linking bus {bus__number__from} to bus {bus__number__to}")

  def sound_bus_unlink(self ,bus__number__from ,bus__number__to):
    log = LogInterpreter(self._log)
    if not Sound.bus__link(self._asking.pw_name ,bus__number__from ,bus__number__to ,False ,log ,False):
      raise log.failure(f"unlinking bus {bus__number__from} from bus {bus__number__to}")

  def sound_health_show(self ,account_name ,list__sound_health):
    log = LogInterpreter(self._log)
    value = Sound.health__of_named(self._asking.pw_name ,account_name ,log)
    if value is None:
      raise log.failure(f"showing the health of the sound of {account_name}")
    list__sound_health.append(value)

  def sound_router_ensure(self ,list__account_name):
    log = LogInterpreter(self._log)
    value = Sound.router__ensure(self._asking.pw_name ,log)
    if value is None:
      raise log.failure("starting the routers not running")
    list__account_name.append(value)

  def sound_router_start(self ,account_name):
    log = LogInterpreter(self._log)
    if not Sound.router__start_named(self._asking.pw_name ,account_name ,log):
      raise log.failure(f"starting the sound router of {account_name}")

  def sound_route_show(self ,route):
    log = LogInterpreter(self._log)
    value = Sound.route__of(self._asking.pw_name ,log)
    if value is None:
      raise log.failure("showing the route")
    route.append(value)

  def release(self):
    # the slave is held by the session now; the master, when it is handed
    # back, is closed by Interpreter.write_result once sent
    for fd in self._list__fd__close:
      try:
        os.close(fd)
      except OSError:
        pass
    self._list__fd__close = []
