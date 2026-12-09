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
                     enabled, from the account's user manager
  router journal     the router's last lines: each stream it routed, each
                     link it made or removed, each error
  router plan        what the router runs for the route Man-In-Grey gives it:
                     the nodes, tunnels, links and rules
  FIFO               the FIFOs of the account's bus ends, and in the hub
                     those of every account of the tree
  node               each audio node and stream of the account's PipeWire:
                     id, media class, node name, description
  link               every link, as pw-link -l lists them
  target             the default metadata: each stream's target, and the
                     default sink and source
  wpctl status       WirePlumber's own view, when wpctl is there

The probe changes nothing. It runs no request, so it needs no grant.
"""

import json ,os ,pwd ,shutil ,subprocess
from pathlib import Path

from Version import VERSION

UNIT__ROUTER = "Account-Tree_router.service"
DIRPA__BUS = Path("/run/Account-Tree/bus")
JOURNAL__LINE = 60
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

def section__router_unit():
  return command__text(["systemctl" ,"--user" ,"show" ,UNIT__ROUTER
                        ,"--property=ActiveState,SubState,UnitFileState,FragmentPath,ExecMainStartTimestamp,NRestarts,Result"])

def section__router_journal():
  return command__text(["journalctl" ,"--user" ,"-u" ,UNIT__ROUTER ,"-n" ,str(JOURNAL__LINE) ,"--no-pager" ,"-o" ,"short-iso"])

def section__router_plan():
  fpa__router = Path(os.path.realpath(__file__)).parent / "Account-Tree_router"
  return command__text([str(fpa__router) ,"plan"])

def section__fifo():
  if not DIRPA__BUS.is_dir():
    return f"(no {DIRPA__BUS}: no FIFO is in force on this system)"
  list__line = []
  for dirpa in sorted(DIRPA__BUS.iterdir()):
    try:
      list__entry = sorted(dirpa.iterdir())
    except OSError as error:
      list__line.append(f"{dirpa.name}: {error.strerror}"); continue
    list__line.append(f"{dirpa.name}: " + (", ".join(e.name for e in list__entry) or "none"))
  return "\n".join(list__line) or "(none)"

def list__audio_node():
  "the audio nodes and streams of this account's PipeWire, from pw-dump, or an error text"
  try:
    done = subprocess.run(["pw-dump" ,"--no-colors"] ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True
                          ,timeout=TIMEOUT)
    list__object = json.loads(done.stdout or "[]")
  except (OSError ,subprocess.TimeoutExpired ,ValueError) as error:
    return f"(pw-dump: {error})"
  list__node = []
  for o in list__object:
    if not str(o.get("type" ,"")).endswith(":Node"): continue
    props = (o.get("info") or {}).get("props") or {}
    media_class = str(props.get("media.class" ,""))
    if "Audio" not in media_class: continue
    list__node.append((o["id"] ,media_class ,props.get("node.name" ,"") ,props.get("node.description")
                       or props.get("application.name") or props.get("application.process.binary") or ""))
  return list__node

def section__node():
  list__node = list__audio_node()
  if isinstance(list__node ,str): return list__node
  return "\n".join(f"{i:>5}  {c:<22} {n}  ({d})" for i ,c ,n ,d in list__node) or "(no audio node)"

def list__section():
  return [
    ("version" ,section__version())
    ,("router unit" ,section__router_unit())
    ,("router journal" ,section__router_journal())
    ,("router plan" ,section__router_plan())
    ,("FIFO" ,section__fifo())
    ,("node" ,section__node())
    ,("link" ,command__text(["pw-link" ,"-l"]))
    ,("target" ,command__text(["pw-metadata" ,"-n" ,"default"]))
    ,("wpctl status" ,command__text(["wpctl" ,"status"]))
  ]
