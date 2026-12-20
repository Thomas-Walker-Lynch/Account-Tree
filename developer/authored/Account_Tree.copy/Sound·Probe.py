# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Sound·Probe - what the sound of the account it runs under is doing, for
finding why a sound is not heard

  list__section()    the probe: a list of (title ,text), one for each thing
                     looked at; a command that fails gives its error as its
                     text, and the rest go on

What is looked at, in the account the probe runs under:

  version            Account-Tree's version, the account, and the versions
                     of PipeWire and WirePlumber
  router unit        whether Account-Tree_router.service is running and
                     enabled, from the account's user manager, and the link
                     that starts it with every account's user manager
  awareness          the router's last report of whether the account's
                     sound is as the records say, and how old it is
  router journal     the router's last lines: each node, tunnel and link it
                     made or removed, each repair, each error
  router plan        what the router runs for the route Man-In-Grey gives it:
                     the gasket, the nodes, the tunnels and the links
  FIFO               the account's two FIFOs to the hub
  node               each audio node and stream of the account's PipeWire:
                     id, media class, node name, description
  device             each sound device, a sink or a source not Account-
                     Tree's own: its ids and the names PipeWire gives it,
                     its profile and state, its volume and mute as the
                     node and as its route have them, whether it can be
                     muted, whether WirePlumber keeps its route's
                     settings, and its links
  link               every link, as pw-link -l lists them
  target             the default metadata: each stream's target, and the
                     default sink and source
  wpctl status       WirePlumber's own view, when wpctl is there

The probe changes nothing. It runs no request, so it needs no grant.
"""

import json ,os ,pwd ,shutil ,stat ,subprocess ,time
from pathlib import Path

from Version import VERSION
import Sound·Inspect as Inspect

UNIT__ROUTER = "Account-Tree_router.service"
DIRPA__BUS = Path("/run/Account-Tree/bus")
JOURNAL__LINE = 200
TIMEOUT = 20


def command__text(argument ,timeout=TIMEOUT):
  "the output of a command, or what kept it from running; its error output after its output"
  if shutil.which(argument[0]) is None and not os.path.isfile(argument[0]):
    return f"(no {argument[0]} on this system)"
  try:
    done = subprocess.run(argument ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True ,timeout=timeout)
  except (OSError ,subprocess.TimeoutExpired) as error:
    return f"({' '.join(argument)}: {error})"
  text = done.stdout.rstrip()
  if done.stderr.strip():
    text += ("\n" if text else "") + done.stderr.rstrip()
  if done.returncode != 0:
    text += ("\n" if text else "") + f"(exit status {done.returncode})"
  return text or "(no output)"

def section__version():
  account = pwd.getpwuid(os.getuid()).pw_name
  return "\n".join([f"Account-Tree {VERSION}" ,f"account {account}, uid {os.getuid()}"
                    ,command__text(["pipewire" ,"--version"]) ,command__text(["wireplumber" ,"--version"])])

FPA__UNIT_LINK = Path("/etc/systemd/user/default.target.wants") / UNIT__ROUTER

def section__router_unit():
  """
  The router unit's state, and the link that starts it with each account's
  user manager, which Account-Tree_admin system configure makes.
  """
  text = command__text(["systemctl" ,"--user" ,"show" ,UNIT__ROUTER
                        ,"--property=ActiveState,SubState,UnitFileState,FragmentPath,ExecMainStartTimestamp,NRestarts,Result"])
  try:
    link = f"{FPA__UNIT_LINK} -> {os.readlink(FPA__UNIT_LINK)}"
  except OSError as error:
    link = f"{FPA__UNIT_LINK}: {error.strerror}"
  return text + "\nlink: " + link

def section__awareness():
  "the router's last report of whether this account's sound is as the records say, and how old it is"
  runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
  fpa = Path(runtime) / "Account-Tree-router" / "health.json"
  try:
    text = fpa.read_text(encoding="utf-8")
    age = time.time() - fpa.stat().st_mtime
  except OSError as error:
    return f"({fpa}: {error.strerror}; the router has not reported)"
  return f"written {age:.0f} s ago\n{text}"

def section__router_journal():
  return command__text(["journalctl" ,"--user" ,"-u" ,UNIT__ROUTER ,"-n" ,str(JOURNAL__LINE) ,"--no-pager" ,"-o" ,"short-iso"])

def section__router_plan():
  fpa__router = Path(os.path.realpath(__file__)).parent / "Account-Tree_router"
  return command__text([str(fpa__router) ,"plan"])

def section__fifo():
  """
  The account's two FIFOs to the hub, looked at by name: the directories
  holding them are root's, mode 0711, which an account passes through and
  cannot list. The login account is the hub, which holds the other end of
  each child's FIFOs, and has none of its own.
  """
  account = pwd.getpwuid(os.getuid()).pw_name
  if "·" not in account:
    return f"{account} is a login account, the hub: it has no FIFO of its own; its children's are read by its router"
  list__line = []
  for end in ("gather" ,"broadcast"):
    fpa = DIRPA__BUS / account / end
    try:
      status = fpa.stat()
      kind = "a FIFO" if stat.S_ISFIFO(status.st_mode) else "not a FIFO"
      list__line.append(f"{fpa}: {kind}, mode {stat.S_IMODE(status.st_mode):o}, owner uid {status.st_uid}")
    except OSError as error:
      list__line.append(f"{fpa}: {error.strerror}")
  return "\n".join(list__line)

def list__node_props():
  "the props of each node of this account's PipeWire, from pw-dump, as (id ,props), or an error text"
  try:
    done = subprocess.run(["pw-dump" ,"--no-colors"] ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True
                          ,timeout=TIMEOUT)
    list__object = json.loads(done.stdout or "[]")
  except (OSError ,subprocess.TimeoutExpired ,ValueError) as error:
    return f"(pw-dump: {error})"
  return [(o["id"] ,(o.get("info") or {}).get("props") or {}) for o in list__object
          if str(o.get("type" ,"")).endswith(":Node")]

def list__audio_node():
  "the audio nodes and streams of this account's PipeWire, from pw-dump, or an error text"
  list__props = list__node_props()
  if isinstance(list__props ,str): return list__props
  list__node = []
  for i ,props in list__props:
    media_class = str(props.get("media.class" ,""))
    if "Audio" not in media_class: continue
    list__node.append((i ,media_class ,props.get("node.name" ,"") ,props.get("node.description")
                       or props.get("application.name") or props.get("application.process.binary") or ""))
  return list__node

def section__node():
  list__node = list__audio_node()
  if isinstance(list__node ,str): return list__node
  return "\n".join(f"{i:>5}  {c:<22} {n}  ({d})" for i ,c ,n ,d in list__node) or "(no audio node)"

def section__device():
  list__object = Inspect.list__object()
  if isinstance(list__object ,str): return f"({list__object})"
  list__line = []
  for o in list__object:
    props = Inspect.props__of(o)
    if not str(o.get("type" ,"")).endswith(":Node"): continue
    if props.get("media.class") not in ("Audio/Sink" ,"Audio/Source"): continue
    if str(props.get("account_tree.stream" ,"")).lower() in ("true" ,"1"): continue
    if str(props.get("node.name" ,"")).startswith("Account-Tree."): continue
    list__line += [props.get("node.name" ,"")] + [f"  {line}" for line in Inspect.list__fact(list__object ,props.get("node.name"))]
  return "\n".join(list__line) or "(no sound device)"

def list__section():
  return [
    ("version" ,section__version())
    ,("router unit" ,section__router_unit())
    ,("awareness" ,section__awareness())
    ,("router journal" ,section__router_journal())
    ,("router plan" ,section__router_plan())
    ,("FIFO" ,section__fifo())
    ,("node" ,section__node())
    ,("device" ,section__device())
    ,("link" ,command__text(["pw-link" ,"-l"]))
    ,("target" ,command__text(["pw-metadata" ,"-n" ,"default"]))
    ,("wpctl status" ,command__text(["wpctl" ,"status"]))
  ]
