# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Sound·Router - the router: what carries out an account's sound in its own
PipeWire, under the account. See document/design_audio.html.

The router asks the request gate, with sound_route_show, what it is to do,
at start, each time its tree's notice is written (Notice.py), and when told
to reload (SIGHUP), and builds a plan from the answer. Reloading changes
only what the new plan changes: a tunnel or a node whose description is the
same keeps running, so a reload does not interrupt the sound already
flowing, and deleting one bus takes away that bus's node alone.

The gasket. Every account of a tree configured for sound has two nodes that
do not change: its gather node, a sink, the account's default output, into
which every program of it plays; and its broadcast node, a source, its
default input, from which every program of it records. WirePlumber links
each new stream to the default node, its own work, and the router does not
touch a program's stream. The gasket's nodes are made to linger: they stay
in PipeWire when the router ends, and go only when PipeWire does, so a
router started again, or new code installed, is not seen by any program.
Everything the switches and permits change lies behind the gasket, between
nodes Account-Tree makes.

  in an account other than the login account
    its gasket, linked to its two FIFOs: the gather node's monitor to a
    pipe-tunnel capture stream that writes the gather FIFO; a pipe-tunnel
    playback stream that reads the broadcast FIFO into the broadcast node.
    The FIFOs are there whatever the switches and permits

  in the hub, the login account's PipeWire
    its own gasket
    a node for each bus, a null node of media class Audio/Bus, which the
    sound settings do not list and WirePlumber does not link
    for each other account of the tree, a pipe-tunnel playback stream
    that reads its gather FIFO, and a pipe-tunnel capture stream that
    writes its broadcast FIFO
    the links of each account's bus ends in force: its gather stream, or
    for the login account its gather node's monitor, into the bus's input;
    the bus's monitor into its broadcast stream, or the login account's
    weight node, which gives the broadcast node the sum at the login
    account's input weight
    a weight node for each bus that other buses feed, summing them at the
    bus's input weight
    the drain, a null node an account's gather stream is linked to while
    it is on no bus, so its FIFO is read and does not fill
    each device on a bus end: the bus's monitor to a sink's playback
    ports, a source's capture ports to the bus's input

Each tunnel runs as a process of its own, pipewire -c <conf>, so one is
started or stopped without restarting the account's PipeWire. The buses and
the drain are each made by a pw-cli of its own that the router keeps
running, so each goes when the router does, and one is made or taken away
without touching the others. After it takes a node or a tunnel away, the
router links nothing until pw-dump has reported the objects gone: their ids
are given to new objects, and a link made by an old id would join the wrong
ports. A tunnel or node whose process runs while its node is not in the
graph is started again, a few times at most. The router watches the
account's PipeWire with pw-dump --monitor, makes the links the plan holds
with pw-link, and removes a link between two of its own nodes that the plan
does not hold. It keeps the gasket as the account's default output and
input, as a person choosing another in the desktop's sound settings would
take the account's programs past the patch panel. In the hub, a stream
WirePlumber sent to a device, as it does for a program it remembers being
moved there, is moved to the gasket once, through its target, the way a
person moves it in a mixer, and WirePlumber remembers that instead.

In the hub, each device's volume and mute are set from its row: a device
whose row does not have the grant is muted, so the grant decides whether it
gives or takes sound at all, and a headset's mute light shows it. A device
muted or unmuted against that, as by WirePlumber restoring a mute it kept,
is set back a few times, then warned of. Each microphone the patch panel
uses is metered, by a recording of its own read only for whether it gives
anything but zeros: a live microphone never gives exact zeros, and one
muted where nothing on the computer can see, by a headset's own mute
button, gives nothing else. That is warned of too. A warning changes no
state and starts no repair: the Awareness window shows it.

  plan__of(route ,name)   the plan for a route, as sound_route_show answers
  Router                  carries out plans, from run() until stopped
"""

import codecs ,json ,os ,re ,select ,signal ,subprocess ,sys ,threading ,time
import queue as queue_
from pathlib import Path

import Notice
import Version

PROP__MARK = "account_tree.stream"
LIST__CHANNEL = ("FL" ,"FR")
GASKET__GATHER = "Account-Tree.gasket.gather"         # an account's default output
GASKET__BROADCAST = "Account-Tree.gasket.broadcast"   # an account's default input
NODE__DRAIN = "Account-Tree.drain"
# in the hub, before the login account's broadcast node: sums what it hears
# from the buses at its input weight, as a source's own volume does not
# reach what it gives
NODE__OWN_WEIGHT = "Account-Tree.gasket.broadcast.weight"
PRIORITY__GASKET = 3000    # above any device, so the gasket is the default where nothing chose
CLASS__PLAYING = "Stream/Output/Audio"
CLASS__CAPTURING = "Stream/Input/Audio"
LIST__CLASS__DEVICE = ("Audio/Sink" ,"Audio/Source" ,"Audio/Source/Virtual")
KEY__DEFAULT = {"sink": "default.configured.audio.sink" ,"source": "default.configured.audio.source"}
SECOND__RETRY = 2.0
SECOND__POLL = 5.0
UNLINK__MAX = 3
LINK_FAIL__MAX = 3         # a link that fails is tried this many times until the next reload
MOVE__MAX = 3              # a stream is moved to the gasket this many times at most
SECOND__GONE_WAIT = 3.0    # the longest the router waits for pw-dump to report objects it took away
SECOND__HELD_GRACE = 5.0   # how long a tunnel or node holder has to make its node before it is missed
SECOND__GASKET_WAIT = 3.0  # how long a gasket node asked for has to appear before it is asked for again
HELD_RESTART__MAX = 3      # how many times a tunnel or node holder whose node went is started again until the next reload
FILEN__HEALTH = "health.json"      # the router's report of its awareness, in its runtime directory
SECOND__PROBLEM_RELOAD = 20        # a problem that lasts this long has the router read its plan again and redo it
SECOND__PROBLEM_RESTART = 60       # one that outlasts the reload by this long has the router start again, at most
SECOND__RESTART_SPACING = 600      #   once in this long, kept across the start in ACCOUNT_TREE_ROUTER_RESTART
SECOND__ENSURE = 30                # how often the hub's router has the routers not running started
MUTE_ASSERT__MAX = 3               # a device muted or unmuted against the plan is set again this many times until the next reload
METER__PREFIX = "Account-Tree.meter."   # the node name of the hub's meter on a microphone, before the device's name
SECOND__ZERO = 5.0                 # a granted microphone giving nothing but zeros this long is warned of
SECOND__METER_DATA = 2.0           # a meter that read nothing for this long is not giving the device's signal
SECOND__METER_RETRY = 10.0         # a meter that ended is not started again sooner than this


# --------------------------------------------------------------------------------
# names

def node__bus(number):
  "in the hub, the node of bus number"
  return f"Account-Tree.bus.{number}"

def node__weight(number):
  "in the hub, the node that sums the other buses' broadcasts into bus number, carrying its gather end's input weight"
  return f"Account-Tree.bus.{number}.weight"

def node__tunnel(account ,end):
  "in the hub, the stream of an account's FIFO for an end"
  return f"Account-Tree.{end}.{account}"

def node__fifo(end):
  "in an account other than the login account, the stream of its FIFO for an end"
  return f"Account-Tree.fifo.{end}"

def quote(text):
  "a string in PipeWire's configuration syntax"
  return '"' + str(text).replace("\\" ,"\\\\").replace('"' ,'\\"') + '"'


# --------------------------------------------------------------------------------
# the plan

class Plan:
  """
  What the router is to run: gasket, the properties of each gasket node,
  made if missing and never taken away; node, the properties of each node
  the router holds, by name; tunnel, configuration text by key, one process
  each, and tunnel_node, the node name each makes; link, the pairs of ports
  to link, output then input, each written node.name:port.name; in the hub,
  device, each device on a bus end, as (device node name ,kind ,bus node
  name), and volume, each volume, as (percent ,is__mute), by where it is
  set: ("node" ,node name) for a bus, a weight node, an account's stream
  in the hub or the gasket's gather node, set on the node; ("device"
  ,node name) for a device, set through WirePlumber, as the desktop sets a
  device's volume. Each producer's broadcast strength and each consumer's
  input weight is such a volume.
  """
  def __init__(self):
    self.is__hub = False
    self.gasket = {}
    self.node = {}
    self.tunnel = {}
    self.tunnel_node = {}
    self.link = set()
    self.device = []
    self.volume = {}
    self.volume__why = {}     # a volume's key -> (the route's kind ,its name ,why it is muted: row, grant or none ,the panel's name)

  def text(self):
    "the plan, to read"
    line = [f"hub: {'yes' if self.is__hub else 'no'}" ,"gasket"]
    line += [f"  {n}" for n in self.gasket] or ["  -"]
    line += ["node"]
    line += [f"  {n}" for n in self.node] or ["  -"]
    line += ["process"]
    line += [f"  {key} -> {self.tunnel_node[key]}" for key in sorted(self.tunnel)] or ["  -"]
    line += ["link"]
    line += [f"  {o} -> {i}" for o ,i in sorted(self.link)] or ["  -"]
    if self.is__hub:
      line += ["device"]
      line += [f"  {kind:<7} {device} <-> {bus}" for device ,kind ,bus in self.device] or ["  -"]
      line += ["volume"]
      why = {"grant": ", as its row has no grant" ,"row": ", by its row"}
      line += [f"  {' '.join(key)}: {percent}%"
               + (f" muted{why.get(self.volume__why.get(key ,('' ,'' ,'' ,''))[2] ,'')}" if is__mute else '')
               for key ,(percent ,is__mute) in sorted(self.volume.items())] or ["  -"]
    return "\n".join(line)

  def set__node_name(self):
    "the names of every node the plan holds: the router's own, to link and unlink among"
    return set(self.gasket) | set(self.node) | set(self.tunnel_node.values())

def conf__module(name ,args):
  "the configuration of a pipewire -c process that loads one module, with args in PipeWire's syntax"
  return ("context.properties = { log.level = 2 }\n"
          "context.modules = [\n"
          "  { name = libpipewire-module-protocol-native }\n"
          "  { name = libpipewire-module-client-node }\n"
          "  { name = libpipewire-module-adapter }\n"
          f"  {{ name = {name}\n"
          f"    args = {args} }}\n"
          "]\n")

def conf__tunnel(mode ,path ,node_name ,description):
  "a pipewire -c process's configuration: a pipe-tunnel stream on a FIFO, which WirePlumber does not link"
  return conf__module("libpipewire-module-pipe-tunnel"
    ,f"{{ tunnel.mode = {mode} pipe.filename = {quote(path)}"
     f" stream.props = {{ node.name = {quote(node_name)} node.description = {quote(description)}"
     f" node.autoconnect = false {PROP__MARK} = true }} }}")

def node__null(name ,description ,media_class ,priority ,more="" ,is__linger=False):
  "the properties pw-cli is given to make a null node; a lingering one stays when the pw-cli that made it ends"
  return ("{ factory.name = support.null-audio-sink"
          f" node.name = {quote(name)} node.description = {quote(description)}"
          f" media.class = {quote(media_class)} audio.position = [ FL FR ]"
          f" priority.session = {priority} {PROP__MARK} = true object.linger = {'true' if is__linger else 'false'}{more} }}")

def gain__of(percent):
  """
  The linear gain of a volume in percent: cubic, as the desktop's volume
  sliders are, so a step of the slider is heard as an even step; 100
  percent is the sound as gathered.
  """
  return (max(0 ,percent) / 100.0) ** 3

def plan__of(route ,name):
  """
  The plan for the system account name, from route, the value
  sound_route_show answers; an empty plan for None, or for a tree not
  configured for sound, whose accounts' sound is left as it is.
  """
  plan = Plan()
  if route is None or not route.get("is__configured"):
    return plan
  plan.is__hub = route["is__hub"]
  # the gasket: the gather node's monitor carries what the account's
  # programs play, and follows the node's volume. Each is named for the
  # account's row in the patch panel it is, as the desktop's sound settings
  # list it: the output its programs play into is its row among the signal
  # producers, the input they record from its row among the consumers
  short = name.rpartition("·")[2]
  plan.gasket[GASKET__GATHER] = node__null(GASKET__GATHER ,f"{short} producer row, patch panel" ,"Audio/Sink"
                                           ,PRIORITY__GASKET ," monitor.channel-volumes = true" ,is__linger=True)
  plan.gasket[GASKET__BROADCAST] = node__null(GASKET__BROADCAST ,f"{short} consumer row, patch panel"
                                              ,"Audio/Source/Virtual" ,PRIORITY__GASKET ,is__linger=True)
  if not plan.is__hub:
    for fifo in route["list__fifo"]:
      end = fifo["end"]
      key = f"fifo.{end}"
      plan.tunnel_node[key] = node__fifo(end)
      if end == "gather":
        plan.tunnel[key] = conf__tunnel("capture" ,fifo["path"] ,node__fifo(end) ,"Account-Tree gather FIFO")
        plan.link |= {(f"{GASKET__GATHER}:monitor_{c}" ,f"{node__fifo(end)}:input_{c}") for c in LIST__CHANNEL}
      else:
        plan.tunnel[key] = conf__tunnel("playback" ,fifo["path"] ,node__fifo(end) ,"Account-Tree broadcast FIFO")
        plan.link |= {(f"{node__fifo(end)}:output_{c}" ,f"{GASKET__BROADCAST}:input_{c}") for c in LIST__CHANNEL}
    return plan
  set__bus = {bus["number"] for bus in route["list__bus"]}
  for number in sorted(set__bus):
    # a bus's broadcast end is its monitor; monitor.channel-volumes makes
    # the bus's volume apply to it
    plan.node[node__bus(number)] = node__null(node__bus(number) ,f"bus {number}" ,"Audio/Bus" ,0 ," monitor.channel-volumes = true")
  # each other account's FIFOs
  for fifo in route["list__fifo"]:
    account ,end = fifo["account"] ,fifo["end"]
    key = f"{end}.{account}"
    plan.tunnel_node[key] = node__tunnel(account ,end)
    plan.tunnel[key] = conf__tunnel("playback" if end == "gather" else "capture" ,fifo["path"] ,node__tunnel(account ,end)
                                    ,f"{account} {end}")
  # each account's bus ends in force: what it gathers into the bus's input,
  # the bus's monitor to what it hears
  set__gathering = set()
  plan.node[NODE__OWN_WEIGHT] = node__null(NODE__OWN_WEIGHT ,f"{name} input weight" ,"Audio/Bus" ,0
                                           ," monitor.channel-volumes = true")
  plan.link |= {(f"{NODE__OWN_WEIGHT}:monitor_{ch}" ,f"{GASKET__BROADCAST}:input_{ch}") for ch in LIST__CHANNEL}
  for c in route["list__connection"]:
    account ,number ,end = c["account"] ,c["bus__number"] ,c["end"]
    if number not in set__bus: continue
    is__own = account == name
    for ch in LIST__CHANNEL:
      if end == "gather":
        out = f"{GASKET__GATHER}:monitor_{ch}" if is__own else f"{node__tunnel(account ,end)}:output_{ch}"
        plan.link.add((out ,f"{node__bus(number)}:input_{ch}"))
      else:
        in_ = f"{NODE__OWN_WEIGHT}:input_{ch}" if is__own else f"{node__tunnel(account ,end)}:input_{ch}"
        plan.link.add((f"{node__bus(number)}:monitor_{ch}" ,in_))
    if end == "gather" and not is__own:
      set__gathering.add(account)
  # an account's gather stream on no bus is linked to the drain, so the hub
  # reads its FIFO and the FIFO does not fill with sound heard late
  list__drained = [f["account"] for f in route["list__fifo"] if f["end"] == "gather" and f["account"] not in set__gathering]
  if list__drained:
    plan.node[NODE__DRAIN] = node__null(NODE__DRAIN ,"Account-Tree drain" ,"Audio/Bus" ,0)
    for account in list__drained:
      plan.link |= {(f"{node__tunnel(account ,'gather')}:output_{ch}" ,f"{NODE__DRAIN}:input_{ch}") for ch in LIST__CHANNEL}
  # a bus's sum added to another bus: its monitor linked into the other's
  # weight node, which sums every bus that feeds it at the gather end's input
  # weight, and whose monitor goes into the bus; a link in a loop is not in
  # the route
  set__weighted = set()
  for link in route.get("list__bus_link" ,[]):
    if link["from"] in set__bus and link["to"] in set__bus and link["from"] != link["to"]:
      set__weighted.add(link["to"])
      for ch in LIST__CHANNEL:
        plan.link.add((f"{node__bus(link['from'])}:monitor_{ch}" ,f"{node__weight(link['to'])}:input_{ch}"))
  for number in sorted(set__weighted):
    plan.node[node__weight(number)] = node__null(node__weight(number) ,f"bus {number} input weight" ,"Audio/Bus" ,0
                                                 ," monitor.channel-volumes = true")
    for ch in LIST__CHANNEL:
      plan.link.add((f"{node__weight(number)}:monitor_{ch}" ,f"{node__bus(number)}:input_{ch}"))
  # each device on a bus end: a sink hears the bus's monitor, a source
  # feeds the bus's input; the router links those on this system
  for device in route["list__device"]:
    if device["bus__number"] not in set__bus: continue
    kind = "sink" if device["end"] == "broadcast" else "source"
    plan.device.append((device["device"] ,kind ,node__bus(device["bus__number"])))
  # each producer's broadcast strength and each consumer's input weight,
  # where it is set: a bus's strength on the bus, its weight on its weight
  # node; a device's on the device; an account's strength on the gasket's
  # gather node, or its gather stream in the hub, and its weight on the
  # login account's weight node, or another's broadcast stream in the hub
  set__fifo = {(f["account"] ,f["end"]) for f in route["list__fifo"]}
  for v in route.get("list__volume" ,[]):
    value = (min(v["volume__percent"] ,v["limit__percent"]) ,v["is__mute"])
    kind = v["kind"]
    def put(key ,v=v ,value=value ,kind=kind):
      plan.volume[key] = value
      plan.volume__why[key] = (kind ,v["name"] ,(v.get("mute__by") or "row") if v["is__mute"] else "" ,v.get("description") or "")
    if kind in ("bus" ,"bus_weight"):
      number = int(v["name"])
      if kind == "bus" and number in set__bus:
        put(("node" ,node__bus(number)))
      elif kind == "bus_weight" and number in set__weighted:
        put(("node" ,node__weight(number)))
    elif kind == "device":
      put(("device" ,v["name"]))
    elif kind in ("account" ,"account_weight"):
      end = "gather" if kind == "account" else "broadcast"
      if v["name"] == name:
        put(("node" ,GASKET__GATHER if end == "gather" else NODE__OWN_WEIGHT))
      elif (v["name"] ,end) in set__fifo:
        put(("node" ,node__tunnel(v["name"] ,end)))
  return plan


# --------------------------------------------------------------------------------
# what the account's PipeWire holds, from pw-dump --monitor

class Graph:
  "the objects of the account's PipeWire, by id, kept up to date from pw-dump's updates"
  def __init__(self):
    self.object = {}

  def update(self ,list__object):
    for o in list__object:
      if str(o.get("type") or "").endswith(":Metadata") or "metadata" in o:
        # a metadata object has no info: its props and its entries, merged
        # by subject and key, an entry with no value taken away
        known = self.object.setdefault(o["id"] ,{"type": o.get("type") ,"info": {} ,"props": {} ,"entry": {}})
        if o.get("type"): known["type"] = o["type"]
        if o.get("props"): known["props"] = o["props"]
        for entry in o.get("metadata") or []:
          key = (entry.get("subject") ,entry.get("key"))
          if entry.get("value") is None: known["entry"].pop(key ,None)
          else: known["entry"][key] = entry
        known["metadata"] = list(known["entry"].values())
        continue
      if o.get("info") is None:
        self.object.pop(o["id"] ,None); continue
      known = self.object.setdefault(o["id"] ,{"type": o.get("type") ,"info": {} ,"props": {}})
      if o.get("type"): known["type"] = o["type"]
      info = o["info"]
      known["info"].update({k: v for k ,v in info.items() if k != "props"})
      if info.get("props"):
        known["props"] = info["props"]

  def of_type(self ,suffix):
    return [(i ,o) for i ,o in self.object.items() if (o["type"] or "").endswith(suffix)]

  def port__name(self):
    "port id -> node.name:port.name, for every port whose node is known"
    node = {i: o["props"].get("node.name") for i ,o in self.of_type(":Node")}
    result = {}
    for i ,o in self.of_type(":Port"):
      n = node.get(o["props"].get("node.id") ,None)
      if n is None:
        n = node.get(o["info"].get("node-id"))
      if n is not None and o["props"].get("port.name"):
        result[i] = f"{n}:{o['props']['port.name']}"
    return result

  def link(self):
    "the links, as (output port name ,input port name)"
    name = self.port__name()
    result = set()
    for _ ,o in self.of_type(":Link"):
      out ,in_ = name.get(o["info"].get("output-port-id")) ,name.get(o["info"].get("input-port-id"))
      if out and in_:
        result.add((out ,in_))
    return result



def end__process(p):
  "end a process the router started, waiting for it a moment"
  if p.poll() is None:
    p.terminate()
    try: p.wait(timeout=5)
    except subprocess.TimeoutExpired: p.kill()

def is__marked(props):
  return str(props.get(PROP__MARK ,"")).lower() in ("true" ,"1")

def is__device(props):
  "whether a node is a device: a sink or a source not Account-Tree's own"
  return props.get("media.class") in LIST__CLASS__DEVICE and not is__marked(props)


# --------------------------------------------------------------------------------
# the hub's meters on its microphones

class Meter:
  """
  A recording of one source device, in the hub, read only to tell whether
  the device gives anything but zeros: pw-record, raw 16-bit samples on its
  standard output, read in a thread. A microphone that is live never gives
  exact zeros, as even a quiet room gives it a few bits of noise; one that
  is muted where the router cannot see, as by a headset's own mute button,
  gives nothing else. The meter's stream is marked as Account-Tree's own,
  so the router does not move it to the gasket.
  """
  def __init__(self ,device):
    self.device = device
    self.time__data = None        # when the meter last read samples
    self.time__first = None       # when it first did
    self.time__nonzero = None     # when it last read a sample not zero
    props = (f"{{ node.name = {quote(METER__PREFIX + device)} node.description = {quote('Account-Tree meter')}"
             f" application.name = {quote('Account-Tree meter')} node.dont-reconnect = true {PROP__MARK} = true }}")
    self.process = subprocess.Popen(["pw-record" ,"--target" ,device ,"--rate" ,"16000" ,"--channels" ,"1" ,"--format" ,"s16"
                                     ,"-P" ,props ,"-"]
                                    ,stdin=subprocess.DEVNULL ,stdout=subprocess.PIPE ,stderr=subprocess.DEVNULL)
    threading.Thread(target=self.read ,daemon=True).start()

  def read(self):
    fd = self.process.stdout.fileno()
    for data in iter(lambda: os.read(fd ,65536) ,b""):
      now = time.monotonic()
      if self.time__first is None: self.time__first = now
      self.time__data = now
      if data.strip(b"\0"): self.time__nonzero = now

  def is__zero(self ,now):
    "whether the device has given only zeros for SECOND__ZERO, while the meter reads it"
    if self.time__data is None or now - self.time__data > SECOND__METER_DATA: return False
    since = self.time__nonzero if self.time__nonzero is not None else self.time__first
    return now - since >= SECOND__ZERO


def is__mute_of(o):
  "whether a node, as pw-dump gives it, is muted; None when its properties do not say"
  for p in (o.get("info") or {}).get("params" ,{}).get("Props") or []:
    if isinstance(p ,dict) and "mute" in p:
      return bool(p["mute"])
  return None


# --------------------------------------------------------------------------------
# the router

class Router:
  """
  Carries out the plans for the account it runs under. log(text) reports;
  fetch() is to return the route, sound_route_show's answer, or None when the
  request failed; is__updated() whether Account-Tree was installed again
  since the router started, when it starts again with the new code.
  """
  def __init__(self ,name ,fetch ,log ,is__updated=lambda: False ,report=lambda list__device: None):
    self.name ,self.fetch ,self.log ,self.is__updated = name ,fetch ,log ,is__updated
    self.report = report     # in the hub, reports its devices to the records
    self.plan = Plan()
    self.graph = Graph()
    self.event = queue_.Queue()
    self.process = {}        # a tunnel's key -> (Popen ,conf text ,node name ,time started)
    self.node_holder = {}    # a node's name -> (Popen ,its properties ,time started)
    self.time__gasket = {}   # a gasket node's name -> when it was last asked for
    self.set__gone = set()   # ids of objects taken away that pw-dump has not reported gone yet
    self.time__gone = 0.0    # when the router stops waiting for them
    self.count__held_restart = {}  # a tunnel's key or a node's name -> times started again since the reload
    self.is__reachable = True      # whether pw-dump last showed the account's PipeWire, said once when it changes
    self.map__default_person = {}  # "sink" or "source" -> the device the person last chose as the default
    self.count__default = {}       # "sink" or "source" -> times the gasket was put back as the default since the reload
    self.time__default = {}        # "sink" or "source" -> when the gasket was last set as the default
    self.set__default_seen = set() # "sink" and "source" once pw-dump has shown the gasket as the default
    self.count__move = {}          # in the hub, a stream's node id -> times it was moved to the gasket
    self.time__move = {}           # in the hub, a stream's node id -> when it was last moved
    self.device__reported = None   # in the hub, the devices last reported
    self.volume__applied = {}      # a node's id -> the (percent ,is__mute) it was given
    self.time__volume = {}         # a node's id -> when it was given it
    self.count__mute_assert = {}   # a device's node name -> times its mute was set again since the reload
    self.since = {}                # a reported text -> the time, time.time(), it was first reported
    self.meter = {}                # in the hub, a microphone's node name -> its Meter
    self.time__meter = {}          # in the hub, a microphone's node name -> when its meter was last started
    self.count__link_fail = {}     # a pair of port ids -> how many times linking them failed
    self.count__unlink = {}
    self.ensure = lambda: []        # in the hub, has the routers of the tree that are not running started
    self.time__ensure = 0.0
    self.time__problem = None       # when the problems now seen were first seen, or None with none
    self.count__escalate = 0        # repairs past the usual made for the problems now seen
    self.time__escalate = 0.0
    self.state__said = None         # the health last said in the log, so a change is said once
    self.monitor = None
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    self.dirpa__conf = Path(runtime) / "Account-Tree-router"

  # ---- the gasket

  def gasket__ensure(self):
    """
    Make each gasket node not in the graph: a lingering node, made by a
    pw-cli that ends at once, and kept by PipeWire until PipeWire ends. Not
    asked for again until it has had time to appear, so one is not made
    twice. The router never takes one away.
    """
    if not self.is__graph(): return
    set__name = {o["props"].get("node.name") for _ ,o in self.graph.of_type(":Node")}
    now = time.monotonic()
    for name ,props in self.plan.gasket.items():
      if name in set__name or now - self.time__gasket.get(name ,-SECOND__GASKET_WAIT) < SECOND__GASKET_WAIT: continue
      self.time__gasket[name] = now
      done = subprocess.run(["pw-cli" ,"create-node" ,"adapter" ,props] ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True)
      if done.returncode == 0:
        self.log(f"made the gasket node {name}")
      else:
        self.log(f"could not make the gasket node {name}: {(done.stderr or done.stdout).strip()}")

  def default__assert(self):
    """
    Keep the gasket as the account's default output and input, as the
    desktop records a person's choice: default.configured.audio.sink and
    .source. Another choice would take the account's programs past the patch
    panel; the device the person chose is remembered, for the first report
    of the hub's devices. Put back a few times at most until the next
    reload, saying so each time.
    """
    if not self.plan.gasket or not self.is__graph(): return
    set__name = {o["props"].get("node.name") for _ ,o in self.graph.of_type(":Node")}
    now = time.monotonic()
    for kind ,gasket in (("sink" ,GASKET__GATHER) ,("source" ,GASKET__BROADCAST)):
      if gasket not in set__name: continue
      chosen = self.default__name(KEY__DEFAULT[kind])
      if chosen == gasket:
        self.set__default_seen.add(kind); continue
      # set a moment ago, and pw-dump has not shown it yet
      if now - self.time__default.get(kind ,-SECOND__GASKET_WAIT) < SECOND__GASKET_WAIT: continue
      if chosen: self.map__default_person[kind] = chosen
      # put back after something chose another; the first setting is not counted
      count = self.count__default.get(kind ,0) + (1 if kind in self.set__default_seen else 0)
      if count >= UNLINK__MAX:
        if count == UNLINK__MAX:
          self.log(f"left the default {kind} {chosen}: something chooses it again each time the gasket is put back")
          self.count__default[kind] = count + 1
        continue
      done = subprocess.run(["pw-metadata" ,"-n" ,"default" ,"0" ,KEY__DEFAULT[kind] ,json.dumps({"name": gasket})
                             ,"Spa:String:JSON"] ,stdin=subprocess.DEVNULL ,capture_output=True)
      if done.returncode == 0:
        self.count__default[kind] = count
        self.time__default[kind] = now
        self.set__default_seen.discard(kind)
        self.log(f"the default {kind} is the gasket, {gasket}" + (f", in place of {chosen}" if chosen else ""))

  def stream__guard(self):
    """
    In the hub, move a program's stream that WirePlumber linked to a device
    to the gasket: a program WirePlumber remembers being moved to a device
    goes there again when it starts, past the patch panel. The stream is
    given the gasket as its target, the way a mixer moves a stream, so
    WirePlumber moves it, and remembers the gasket for that program from
    then on. A few times at most for each stream.
    """
    map__node = {i: o["props"] for i ,o in self.graph.of_type(":Node")}
    set__present = set(map__node)
    self.count__move = {i: n for i ,n in self.count__move.items() if i in set__present}
    self.time__move = {i: t for i ,t in self.time__move.items() if i in set__present}
    now = time.monotonic()
    for _ ,o in self.graph.of_type(":Link"):
      info = o["info"]
      for stream ,other in ((info.get("output-node-id") ,info.get("input-node-id"))
                            ,(info.get("input-node-id") ,info.get("output-node-id"))):
        props ,props__other = map__node.get(stream) or {} ,map__node.get(other) or {}
        media_class = props.get("media.class")
        if media_class not in (CLASS__PLAYING ,CLASS__CAPTURING) or is__marked(props) or not is__device(props__other):
          continue
        # moved a moment ago, and pw-dump has not shown the move yet
        if now - self.time__move.get(stream ,-SECOND__GASKET_WAIT) < SECOND__GASKET_WAIT: continue
        count = self.count__move.get(stream ,0)
        if count >= MOVE__MAX: continue
        self.count__move[stream] = count + 1
        self.time__move[stream] = now
        gasket = GASKET__GATHER if media_class == CLASS__PLAYING else GASKET__BROADCAST
        program = props.get("application.process.binary") or props.get("application.name") or stream
        done = subprocess.run(["pw-metadata" ,"-n" ,"default" ,str(stream) ,"target.object" ,gasket ,"Spa:String"]
                              ,stdin=subprocess.DEVNULL ,capture_output=True)
        if done.returncode == 0:
          self.log(f"moved {program} from the device {props__other.get('node.name')} to the gasket, {gasket}"
                   + ("" if count + 1 < MOVE__MAX else "; it is left where it is if it goes back"))

  # ---- processes

  def tunnel__apply(self):
    self.dirpa__conf.mkdir(mode=0o700 ,exist_ok=True)
    for key in [k for k in self.process if k not in self.plan.tunnel]:
      self.process__stop(key)
    for key ,text in self.plan.tunnel.items():
      running = self.process.get(key)
      if running and running[1] == text and running[0].poll() is None: continue
      if running: self.process__stop(key)
      self.tunnel__start(key)

  def tunnel__start(self ,key):
    text = self.plan.tunnel[key]
    fpa = self.dirpa__conf / f"{key}.conf"
    fpa.write_text(text ,encoding="utf-8")
    self.process[key] = (subprocess.Popen(["pipewire" ,"-c" ,str(fpa)] ,stdin=subprocess.DEVNULL
                                          ,stdout=subprocess.DEVNULL ,stderr=subprocess.DEVNULL)
                         ,text ,self.plan.tunnel_node.get(key) ,time.monotonic())
    self.log(f"started {key}")

  def process__stop(self ,key):
    p ,_ ,node_name ,_ = self.process.pop(key)
    self.gone__note(node_name)
    end__process(p)
    try: (self.dirpa__conf / f"{key}.conf").unlink()
    except OSError: pass
    self.log(f"stopped {key}")

  def node__apply(self):
    """
    Make each node of the plan not made yet, or whose description changed,
    and take away each node the plan no longer holds; a node whose
    description is the same is left alone.
    """
    for name in [n for n ,(p ,props ,_) in self.node_holder.items()
                 if self.plan.node.get(n) != props or p.poll() is not None]:
      self.node__stop(name)
    for name ,props in self.plan.node.items():
      if name not in self.node_holder:
        self.node__start(name)

  def node__start(self ,name):
    p = subprocess.Popen(["pw-cli"] ,stdin=subprocess.PIPE ,stdout=subprocess.DEVNULL ,stderr=subprocess.DEVNULL ,text=True)
    self.node_holder[name] = (p ,self.plan.node[name] ,time.monotonic())
    try:
      p.stdin.write(f"create-node adapter {self.plan.node[name]}\n")
      p.stdin.flush()
    except OSError as error:
      # pw-cli ended at once, as it does when PipeWire is not reached; the
      # holder is seen to have ended, and started again once PipeWire is back
      self.log(f"could not make the node {name}: {error}")
      return
    self.log(f"made the node {name}")

  def node__stop(self ,name):
    p ,_ ,_ = self.node_holder.pop(name)
    self.gone__note(name)
    try: p.stdin.close()
    except OSError: pass
    end__process(p)
    self.log(f"took away the node {name}")

  def gone__note(self ,node_name):
    """
    Note the ids of the node named node_name, one the router made, and of
    its ports, as objects being taken away: until pw-dump reports them gone,
    their ids name what is no longer there, and soon something else.
    """
    if not node_name: return
    set__node = {i for i ,o in self.graph.of_type(":Node") if o["props"].get("node.name") == node_name and is__marked(o["props"])}
    set__port = {i for i ,o in self.graph.of_type(":Port") if o["props"].get("node.id" ,o["info"].get("node-id")) in set__node}
    if set__node:
      self.set__gone |= set__node | set__port
      self.time__gone = time.monotonic() + SECOND__GONE_WAIT

  def is__settled(self):
    """
    Whether the graph is fit to link by: no object the router took away is
    still in it, or the router has waited long enough for pw-dump to say so.
    """
    self.set__gone &= set(self.graph.object)
    if self.set__gone and time.monotonic() < self.time__gone:
      return False
    if self.set__gone:
      self.log(f"waited {SECOND__GONE_WAIT:g} s for {len(self.set__gone)} objects taken away to go; going on")
      self.set__gone = set()
    return True

  def is__graph(self):
    "whether pw-dump has shown the account's PipeWire: it always has a node, its driver's"
    return bool(self.graph.of_type(":Node"))

  def reachable__check(self):
    """
    Whether the account's PipeWire is reached, saying so when that changes.
    While it is not, the router does not start its tunnels and nodes again
    each time they end, which they do at once, and waits for pw-dump to
    reach PipeWire again.
    """
    is__reachable = self.is__graph()
    if is__reachable != self.is__reachable:
      self.is__reachable = is__reachable
      self.log("PipeWire is reached again" if is__reachable
               else "PipeWire is not reached: waiting for it, its tunnels and nodes left until it is back")
    return is__reachable

  def held__check(self):
    """
    Start again a tunnel or a node holder whose process runs while its node
    is not in the graph, past the moment it has to make it: something took
    the node away, as WirePlumber can a stream whose target went, and the
    process alone does not make it again. A few times at most until the
    next reload, saying so.
    """
    if not self.monitor or self.monitor.poll() is not None: return
    set__name = {o["props"].get("node.name") for _ ,o in self.graph.of_type(":Node")}
    if not set__name: return
    now = time.monotonic()
    list__missed = [("tunnel" ,key ,node_name) for key ,(p ,_ ,node_name ,started) in self.process.items()
                    if node_name and p.poll() is None and now - started > SECOND__HELD_GRACE and node_name not in set__name]
    list__missed += [("node" ,name ,name) for name ,(p ,_ ,started) in self.node_holder.items()
                     if p.poll() is None and now - started > SECOND__HELD_GRACE and name not in set__name]
    for what ,key ,node_name in list__missed:
      count = self.count__held_restart.get(key ,0)
      if count >= HELD_RESTART__MAX:
        if count == HELD_RESTART__MAX:
          self.log(f"left the {what} {key}: its node {node_name} went each time it was started again")
          self.count__held_restart[key] = count + 1
        continue
      self.count__held_restart[key] = count + 1
      self.log(f"the node {node_name} went while its {what} ran; starting it again")
      if what == "tunnel":
        self.process__stop(key); self.tunnel__start(key)
      else:
        self.node__stop(key); self.node__start(key)

  def stop(self):
    for key in list(self.process): self.process__stop(key)
    for name in list(self.node_holder): self.node__stop(name)
    for name in list(self.meter): end__process(self.meter.pop(name).process)
    if self.monitor and self.monitor.poll() is None:
      self.monitor.terminate()

  # ---- watching

  def monitor__start(self):
    self.graph = Graph()
    try:
      self.monitor = subprocess.Popen(["pw-dump" ,"--monitor" ,"--no-colors"] ,stdin=subprocess.DEVNULL
                                      ,stdout=subprocess.PIPE ,stderr=subprocess.DEVNULL ,text=True)
    except OSError as error:
      self.log(f"pw-dump: {error}"); self.monitor = None; return
    threading.Thread(target=self.monitor__read ,args=(self.monitor,) ,daemon=True).start()

  def monitor__read(self ,p):
    """
    Read pw-dump's output as it comes. os.read gives what is there, where a
    read of the file object would wait for a whole block, holding back a
    small update, as one new link, until more output came.
    """
    decoder = json.JSONDecoder()
    utf8 = codecs.getincrementaldecoder("utf-8")(errors="replace")
    buffer = ""
    fd = p.stdout.fileno()
    for data in iter(lambda: os.read(fd ,65536) ,b""):
      buffer += utf8.decode(data)
      while True:
        stripped = buffer.lstrip()
        if not stripped: buffer = ""; break
        try:
          value ,end = decoder.raw_decode(stripped)
        except ValueError:
          break
        buffer = stripped[end:]
        if isinstance(value ,list):
          self.event.put(("graph" ,value))
    self.event.put(("monitor ended" ,p))

  # ---- acting on the graph

  def reconcile(self):
    if not self.is__settled(): return
    self.gasket__ensure()
    self.link__reconcile()
    if self.plan.is__hub:
      self.device_link__reconcile()
      self.device__report()
    # after the report, which reads the person's chosen devices
    self.default__assert()
    if self.plan.is__hub:
      self.stream__guard()
    self.volume__apply()
    if self.plan.is__hub:
      self.meter__apply()

  # ---- the hub's devices

  def list__device_now(self):
    """
    The sound devices of the hub's PipeWire now: each sink and source not
    Account-Tree's own, as dictionaries of node_name, kind, description and
    is__default, by node name.
    """
    # the person's chosen devices: the desktop's record of the choice, or
    # the one remembered when the gasket was put in its place
    default = {kind: self.default__name(KEY__DEFAULT[kind]) or self.default__name(f"default.audio.{kind}") for kind in KEY__DEFAULT}
    default = {kind: name if name not in (None ,GASKET__GATHER ,GASKET__BROADCAST) else self.map__default_person.get(kind)
               for kind ,name in default.items()}
    result = []
    for i ,o in self.graph.of_type(":Node"):
      props = o["props"]
      kind = {"Audio/Sink": "sink" ,"Audio/Source": "source" ,"Audio/Source/Virtual": "source"}.get(props.get("media.class"))
      name = props.get("node.name")
      if kind is None or not name or is__marked(props): continue
      result.append({"node_name": name ,"kind": kind
                     ,"description": props.get("node.description") or props.get("node.nick") or name
                     ,"is__default": name == default[kind]})
    return sorted(result ,key=lambda d: d["node_name"])

  def default__name(self ,key):
    "the node name the default metadata gives for key, as default.audio.sink, or None"
    for _ ,o in self.graph.of_type(":Metadata"):
      if (o.get("props") or {}).get("metadata.name") != "default": continue
      for entry in o.get("metadata") or []:
        if entry.get("subject") == 0 and entry.get("key") == key:
          value = entry.get("value")
          if isinstance(value ,dict): return value.get("name")
          if isinstance(value ,str):
            try: return json.loads(value).get("name")
            except ValueError: return value
    return None

  def device__report(self):
    """
    Report the hub's devices to the records when they changed since the last
    report: a device plugged in or out, or the default changed. The records
    keep a row for each device the storage has seen, on any system.
    """
    # a graph with no node at all is PipeWire not reached, not a system
    # with no device: nothing is reported, so the rows are not shown absent
    if not self.is__graph(): return
    list__device = self.list__device_now()
    if list__device == self.device__reported: return
    self.device__reported = list__device
    try:
      self.report(list__device)
      self.log(f"reported {len(list__device)} devices: " + ", ".join(d["node_name"] for d in list__device))
    except Exception as error:
      self.log(f"could not report the devices: {error}")

  def device_link__reconcile(self):
    """
    Link each device on a bus end in the plan, when it is on this system:
    the bus's monitor to a sink's playback ports, a source's capture ports to
    the bus's input, channel by channel, a mono device on both channels.
    Remove a link between a bus and a device the plan does not join.
    """
    map__node_id = {o["props"].get("node.name"): i for i ,o in self.graph.of_type(":Node")}
    list__port = []
    for i ,o in self.graph.of_type(":Port"):
      node = o["props"].get("node.id" ,o["info"].get("node-id"))
      name = o["props"].get("port.name") or ""
      channel = (o["props"].get("audio.channel") or name.rpartition("_")[2]).upper()
      is__monitor = str(o["props"].get("port.monitor" ,"")).lower() in ("true" ,"1")
      list__port.append((i ,node ,o["info"].get("direction") ,channel ,is__monitor))
    def ports(node ,direction ,is__monitor=None):
      "the ports of node in direction, as (id ,channel); with is__monitor, only those whose monitor flag is that"
      return [(i ,c) for i ,n ,d ,c ,m in list__port if n == node and d == direction and is__monitor in (None ,m)]
    desired = set()
    set__device_node = set()
    for device ,kind ,bus in self.plan.device:
      node ,bus_node = map__node_id.get(device) ,map__node_id.get(bus)
      if node is None or bus_node is None: continue
      set__device_node.add(node)
      # a source's outputs are its signal, whether or not it marks them as
      # monitor ports, as a virtual source does
      if kind == "sink":
        source__port ,target__port = ports(bus_node ,"output" ,True) or ports(bus_node ,"output") ,ports(node ,"input")
      else:
        source__port ,target__port = ports(node ,"output") ,ports(bus_node ,"input")
      for out ,c__out in source__port:
        for in_ ,c__in in target__port:
          if c__out == c__in or "MONO" in (c__out ,c__in):
            desired.add((out ,in_))
    set__bus_node = {i for n ,i in map__node_id.items() if n and n.startswith("Account-Tree.bus.")}
    now = set()
    for _ ,o in self.graph.of_type(":Link"):
      info = o["info"]
      ends = {info.get("output-node-id") ,info.get("input-node-id")}
      # a bus and a device, which is a sink or a source not Account-Tree's
      # own; a stream, a Stream/* node, is not a device
      if ends & set__bus_node and not ends <= set__bus_node:
        other = (ends - set__bus_node).pop() if ends - set__bus_node else None
        props = (self.graph.object.get(other) or {}).get("props") or {}
        if props.get("media.class") in ("Audio/Sink" ,"Audio/Source" ,"Audio/Source/Virtual") and not is__marked(props):
          now.add((info.get("output-port-id") ,info.get("input-port-id")))
    for out ,in_ in sorted(desired - now):
      self.port__link(out ,in_ ,"device")
    for out ,in_ in sorted(now - desired):
      if subprocess.run(["pw-link" ,"-d" ,str(out) ,str(in_)] ,stdin=subprocess.DEVNULL ,capture_output=True).returncode == 0:
        self.log(f"unlinked device port {out} -> {in_}")

  def volume__apply(self):
    """
    Give each producer its volume, when its node is new or its volume
    changed: a bus's, an account's gather stream's, or the login account's
    gather node's channel volumes and mute, set on the node; a source
    device's through WirePlumber, wpctl, whose percent is the desktop's own.
    """
    # a node's id is given to a new object once it goes
    self.volume__applied = {i: v for i ,v in self.volume__applied.items() if i in self.graph.object}
    map__node_id = {o["props"].get("node.name"): i for i ,o in self.graph.of_type(":Node")}
    def channel__count(node):
      "how many channels the node has: its ports' channels, a monitor's counted once with its input's"
      set__channel = {(o["props"].get("audio.channel") or (o["props"].get("port.name") or "").rpartition("_")[2]).upper()
                      for _ ,o in self.graph.of_type(":Port") if o["props"].get("node.id" ,o["info"].get("node-id")) == node}
      return max(len(set__channel) ,1)
    def props(node ,percent ,is__mute):
      gain = gain__of(percent)
      volume = ", ".join([f"{gain:.6f}"] * channel__count(node))
      return subprocess.run(["pw-cli" ,"set-param" ,str(node) ,"Props"
                             ,f"{{ mute: {'true' if is__mute else 'false'}, channelVolumes: [ {volume} ] }}"]
                            ,stdin=subprocess.DEVNULL ,capture_output=True).returncode == 0
    def wpctl(node ,percent ,is__mute):
      a = subprocess.run(["wpctl" ,"set-volume" ,str(node) ,f"{percent / 100:.2f}"] ,stdin=subprocess.DEVNULL ,capture_output=True)
      b = subprocess.run(["wpctl" ,"set-mute" ,str(node) ,"1" if is__mute else "0"] ,stdin=subprocess.DEVNULL ,capture_output=True)
      return a.returncode == 0 and b.returncode == 0
    now = time.monotonic()
    self.time__volume = {i: t for i ,t in self.time__volume.items() if i in self.volume__applied}
    for (kind ,name) ,(percent ,is__mute) in self.plan.volume.items():
      node = map__node_id.get(name)
      if node is None: continue
      if self.volume__applied.get(node) == (percent ,is__mute):
        # a device muted or unmuted since, as by WirePlumber restoring the
        # mute it kept for the device, is set again, a few times at most;
        # once pw-dump has had time to show the router's own setting
        if kind != "device" or now - self.time__volume.get(node ,now) < SECOND__GASKET_WAIT: continue
        is__mute_now = is__mute_of(self.graph.object.get(node) or {})
        if is__mute_now is None or is__mute_now == is__mute: continue
        count = self.count__mute_assert.get(name ,0)
        if count >= MUTE_ASSERT__MAX: continue
        self.count__mute_assert[name] = count + 1
        self.log(f"{name} was {'muted' if is__mute_now else 'unmuted'} by something else; set it back"
                 + ("" if count + 1 < MUTE_ASSERT__MAX else ", the last time until the next reload"))
      if (wpctl if kind == "device" else props)(node ,percent ,is__mute):
        self.volume__applied[node] = (percent ,is__mute)
        self.time__volume[node] = now
        self.log(f"set the volume of {name}: {percent}%{' muted' if is__mute else ''}")

  def meter__desired(self):
    """
    The microphones the hub meters: each source device on a bus end whose
    plan does not mute it, on this system now, and on a bus something hears,
    a bus whose monitor the plan links somewhere or that has a sink device
    on its broadcast end. Such a microphone is running for the patch panel
    already, so the meter does not wake it; one the patch panel does not use
    is not metered, and the desktop's microphone indicator shows only while
    a microphone is in use.
    """
    set__name = {o["props"].get("node.name") for _ ,o in self.graph.of_type(":Node")}
    set__heard = {out.partition(":")[0] for out ,_ in self.plan.link if ":monitor_" in out}
    set__heard |= {bus for _ ,kind ,bus in self.plan.device if kind == "sink"}
    result = set()
    for device ,kind ,bus in self.plan.device:
      if kind != "source" or device not in set__name or bus not in set__heard: continue
      if self.plan.volume.get(("device" ,device) ,(0 ,False))[1]: continue
      result.add(device)
    return result

  def meter__apply(self):
    "start a meter on each microphone meter__desired gives, and end the others"
    desired = self.meter__desired()
    now = time.monotonic()
    for name in list(self.meter):
      if name not in desired or self.meter[name].process.poll() is not None:
        end__process(self.meter.pop(name).process)
    for name in sorted(desired - set(self.meter)):
      if now - self.time__meter.get(name ,-SECOND__METER_RETRY) < SECOND__METER_RETRY: continue
      self.time__meter[name] = now
      try:
        self.meter[name] = Meter(name)
      except OSError as error:
        self.log(f"could not meter {name}: {error}")

  def link__reconcile(self):
    """
    Make the planned links that are missing, and remove a link between two of
    the router's own nodes, the gasket, the buses, the drain and the tunnels'
    streams, that the plan does not hold. A link to any other node is left
    alone: WirePlumber links each program's stream to the gasket. Should
    something keep making a link the router removes, the router stops
    removing it after a few times, and says so, rather than the two working
    against each other without end.
    """
    name = set(self.graph.port__name().values())
    now = self.graph.link()
    for out ,in_ in sorted(self.plan.link - now):
      if out in name and in_ in name:
        self.port__link(out ,in_ ,"planned")
    set__own = self.plan.set__node_name()
    for out ,in_ in sorted(now - self.plan.link):
      if out.rpartition(":")[0] not in set__own or in_.rpartition(":")[0] not in set__own: continue
      count = self.count__unlink.get((out ,in_) ,0)
      if count >= UNLINK__MAX:
        if count == UNLINK__MAX:
          self.log(f"left {out} -> {in_}: something links it again each time it is removed")
          self.count__unlink[(out ,in_)] = count + 1
        continue
      if subprocess.run(["pw-link" ,"-d" ,out ,in_] ,stdin=subprocess.DEVNULL ,capture_output=True).returncode == 0:
        self.count__unlink[(out ,in_)] = count + 1
        self.log(f"unlinked {out} -> {in_}")

  def port__link(self ,out ,in_ ,what):
    """
    Link two ports, by id or by node.name:port.name. A link that fails is tried a few times at most
    until the next reload: each try is a client of PipeWire, which pw-dump
    reports, which would have the router try again at once, without end.
    """
    pair = (out ,in_)
    count = self.count__link_fail.get(pair ,0)
    if count >= LINK_FAIL__MAX: return
    done = subprocess.run(["pw-link" ,str(out) ,str(in_)] ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True)
    if done.returncode == 0:
      self.count__link_fail.pop(pair ,None)
      self.log(f"linked {what} {out} -> {in_}")
      return
    if "File exists" in done.stderr:
      # linked already, as the graph read when the link was made shows only
      # a moment later: nothing to do, and nothing to try again
      self.count__link_fail[pair] = LINK_FAIL__MAX
      return
    self.count__link_fail[pair] = count + 1
    if count + 1 == LINK_FAIL__MAX:
      self.log(f"left the {what} link {out} -> {in_}, which failed {LINK_FAIL__MAX} times: {done.stderr.strip()}")

  # ---- running

  def notice__start(self):
    "watch the tree's notice, in a thread that puts a reload on the queue for each"
    threading.Thread(target=self.notice__read ,args=(Notice.Watch(Notice.login__of_name(self.name)),) ,daemon=True).start()

  def notice__read(self ,watch):
    """
    Wait on the notice. Until the tree's first change since the system
    started there is no notice file to watch, and the watch is tried again
    every few seconds; once it can be made, a change has been made, and the
    router reloads. Notices that come together make one reload.
    """
    is__first = True
    while True:
      if not watch.open():
        is__first = False
        time.sleep(SECOND__POLL); continue
      if not is__first:
        is__first = True
        self.event.put(("reload" ,None))
      select.select([watch.fd] ,[] ,[])
      if watch.read():
        time.sleep(0.2)
        watch.read()
        self.event.put(("reload" ,None))

  # ---- awareness

  def list__problem(self):
    """
    The router's awareness of its account's sound: what differs between the
    graph PipeWire shows and the plan the records give, each a sentence.
    The router's usual work mends most of it as it comes; what stays is
    repaired by steps in health__tend.
    """
    if not self.is__graph():
      return ["PipeWire is not reached"]
    map__node = {i: o["props"] for i ,o in self.graph.of_type(":Node")}
    set__name = {p.get("node.name") for p in map__node.values()}
    result = []
    for name in self.plan.gasket:
      if name not in set__name: result.append(f"the gasket node {name} is missing")
    for name in self.plan.node:
      if name not in set__name: result.append(f"the node {name} is missing")
    now = time.monotonic()
    for key in self.plan.tunnel:
      running = self.process.get(key)
      if running is None or running[0].poll() is not None:
        result.append(f"the tunnel {key} is not running")
      elif now - running[3] > SECOND__HELD_GRACE and self.plan.tunnel_node[key] not in set__name:
        result.append(f"the tunnel {key} runs with no stream")
    set__port = set(self.graph.port__name().values())
    missing = sorted(l for l in self.plan.link - self.graph.link() if l[0] in set__port and l[1] in set__port)
    if missing:
      result.append(f"{len(missing)} planned links are not made, as {missing[0][0]} -> {missing[0][1]}")
    if self.plan.gasket:
      for kind ,gasket in (("sink" ,GASKET__GATHER) ,("source" ,GASKET__BROADCAST)):
        chosen = self.default__name(KEY__DEFAULT[kind])
        if gasket in set__name and chosen and chosen != gasket:
          result.append(f"the default {kind} is {chosen}, not the gasket")
    if self.plan.is__hub:
      map__id = {p.get("node.name"): i for i ,p in map__node.items()}
      set__node_link = {(o["info"].get("output-node-id") ,o["info"].get("input-node-id")) for _ ,o in self.graph.of_type(":Link")}
      for device ,kind ,bus in self.plan.device:
        d ,b = map__id.get(device) ,map__id.get(bus)
        if d is None or b is None: continue
        if (b ,d) not in set__node_link and (d ,b) not in set__node_link:
          result.append(f"the device {device} is not linked to {bus}")
      for out ,in_ in set__node_link:
        for stream ,other in ((out ,in_) ,(in_ ,out)):
          props ,props__other = map__node.get(stream) or {} ,map__node.get(other) or {}
          if (props.get("media.class") in (CLASS__PLAYING ,CLASS__CAPTURING) and not is__marked(props)
              and is__device(props__other) and self.count__move.get(stream ,0) >= MOVE__MAX):
            program = props.get("application.process.binary") or props.get("application.name") or stream
            result.append(f"{program} goes past the gasket, to the device {props__other.get('node.name')}")
    return result

  def list__warning(self):
    """
    What the router sees that may well be wrong but that it does not repair,
    each a sentence: these change no state and start no repair. A granted
    microphone giving only zeros, muted where the router cannot see, as by
    a headset's own mute button; a device something else keeps muting or
    unmuting against the patch panel, after the router has set it back as
    many times as it does.
    """
    result = []
    now = time.monotonic()
    map__node = {o["props"].get("node.name"): o for _ ,o in self.graph.of_type(":Node")}
    for name ,meter in sorted(self.meter.items()):
      if meter.is__zero(now):
        o = map__node.get(name) or {"props": {}}
        description = (self.plan.volume__why.get(("device" ,name) ,("" ,"" ,"" ,""))[3]
                       or o["props"].get("node.description") or name)
        result.append(f"{description} has the grant but gives only zeros; its own mute, as a headset's mute button,"
                      " is likely on")
    for (kind ,name) ,(_ ,is__mute) in sorted(self.plan.volume.items()):
      if kind != "device" or self.count__mute_assert.get(name ,0) < MUTE_ASSERT__MAX: continue
      is__mute_now = is__mute_of(map__node.get(name) or {})
      if is__mute_now is not None and is__mute_now != is__mute:
        description = self.plan.volume__why.get((kind ,name) ,("" ,"" ,"" ,""))[3] or name
        result.append(f"{description} is kept {'muted' if is__mute_now else 'unmuted'} by something else, against the"
                      f" patch panel; set back {MUTE_ASSERT__MAX} times, then left")
    return result

  def list__note(self):
    """
    What is in effect as the records say, that a person looking for missing
    sound needs to know, each a sentence: in the hub, each volume muted by
    its own row in the panel, a device's, a bus's or an account's. A device
    muted as its row has no grant is not noted: the patch panel shows that.
    """
    result = []
    map__node = {o["props"].get("node.name"): o for _ ,o in self.graph.of_type(":Node")}
    for key ,(_ ,is__mute) in sorted(self.plan.volume.items()):
      if not is__mute: continue
      kind ,name ,by ,description = self.plan.volume__why.get(key ,("" ,"" ,"" ,""))
      if by != "row": continue
      if kind == "device":
        o = map__node.get(name)
        if o is None: continue
        if str(o["props"].get("media.class" ,"")).startswith("Audio/Sink"):
          result.append(f"{description or name}: muted by its input weight row; it plays nothing")
        else:
          result.append(f"{description or name}: muted by its broadcast strength row; nothing hears it")
      elif kind in ("bus" ,"bus_weight"):
        result.append(f"bus {name}: its {'input weight' if kind == 'bus_weight' else 'broadcast strength'} is muted")
      elif kind in ("account" ,"account_weight"):
        result.append(f"{name}: its {'input weight' if kind == 'account_weight' else 'broadcast strength'} is muted")
    return result

  def since__stamp(self ,list__text):
    """
    Each text with the time it has been in effect since, in UTC: the first
    report that held it. A text no longer reported is forgotten, so one that
    comes back is dated anew.
    """
    now = time.time()
    for text in list__text: self.since.setdefault(text ,now)
    return [f"{text}; since UTC {time.strftime('%Y-%m-%d %H:%M:%S' ,time.gmtime(self.since[text]))}" for text in list__text]

  def health__tend(self):
    """
    Look at the account's sound as the records say it is to be, write the
    report, and repair what stays wrong by steps: a problem the usual work
    has not mended in 20 seconds has the router read its plan again and
    redo it; one that outlasts that by a minute has the router start again,
    at most once in ten minutes; past that it is reported and left. The
    report, in the router's runtime directory, is what the Awareness window
    shows, through the request gate; its time tells that the router runs.
    """
    list__problem = self.list__problem() if self.plan.gasket or self.plan.node or self.plan.tunnel else []
    list__warning = self.list__warning() if self.plan.is__hub else []
    list__note = self.list__note() if self.plan.is__hub else []
    now = time.monotonic()
    if not list__problem:
      self.time__problem = None
      self.count__escalate = 0
      state = "warning" if list__warning else "ok"
    else:
      if self.time__problem is None: self.time__problem = now
      age = now - self.time__problem
      state = ("unreached" if list__problem == ["PipeWire is not reached"]
               else "repairing" if age < SECOND__PROBLEM_RELOAD else "failing")
      if state == "failing" and now - self.time__escalate >= SECOND__PROBLEM_RELOAD:
        if self.count__escalate == 0:
          self.count__escalate ,self.time__escalate = 1 ,now
          self.log(f"awareness: {len(list__problem)} problems for {age:.0f} s, as {list__problem[0]}; reading the plan again")
          self.reload()
        elif self.count__escalate == 1 and age >= SECOND__PROBLEM_RELOAD + SECOND__PROBLEM_RESTART:
          self.count__escalate ,self.time__escalate = 2 ,now
          last = float(os.environ.get("ACCOUNT_TREE_ROUTER_RESTART" ,"0") or 0)
          if time.time() - last >= SECOND__RESTART_SPACING:
            self.log(f"awareness: {len(list__problem)} problems remain after the plan was read again; the router starts again")
            self.restart__now(f"{time.time():.0f}")
          else:
            self.log("awareness: problems remain, and the router started again less than ten minutes ago;"
                     " they are reported and left")
    if state != self.state__said:
      self.state__said = state
      said = list__problem or list__warning
      self.log(f"awareness: {state}" + (f": {'; '.join(said[:3])}" if said else ""))
    set__now = set(list__problem) | set(list__warning) | set(list__note)
    self.since = {t: s for t ,s in self.since.items() if t in set__now}
    self.health__write(state ,self.since__stamp(list__problem) ,self.since__stamp(list__warning) ,self.since__stamp(list__note))

  def health__write(self ,state ,list__problem ,list__warning=() ,list__note=()):
    "write the report in the router's runtime directory, whole or not at all"
    try:
      self.dirpa__conf.mkdir(mode=0o700 ,exist_ok=True)
      fpa = self.dirpa__conf / FILEN__HEALTH
      fpa__new = self.dirpa__conf / (FILEN__HEALTH + ".new")
      fpa__new.write_text(json.dumps({"version": Version.VERSION ,"state": state ,"list__problem": list__problem[:20]
                                      ,"list__warning": list(list__warning)[:20] ,"list__note": list(list__note)[:20]})
                          ,encoding="utf-8")
      os.replace(fpa__new ,fpa)
    except OSError as error:
      self.log(f"could not write the awareness report: {error}")

  def ensure__tend(self):
    "in the hub, every half minute, have the routers of the tree that are not running started"
    if not self.plan.is__hub or time.monotonic() - self.time__ensure < SECOND__ENSURE: return
    self.time__ensure = time.monotonic()
    list__started = self.ensure() or []
    if list__started:
      self.log(f"awareness: started the sound router of {', '.join(list__started)}, which was not running")

  def restart__now(self ,mark=""):
    "end what this router runs and run the program anew, in this process; mark is kept in the environment"
    self.stop()
    if self.monitor and self.monitor.poll() is None:
      self.monitor.terminate()
    if mark:
      os.environ["ACCOUNT_TREE_ROUTER_RESTART"] = mark
    os.execv(sys.executable ,[sys.executable] + sys.argv)

  def restart__if_updated(self):
    """
    When Account-Tree was installed again, end what this router runs and run
    the program anew, in this process, so the new code carries out the plan
    and its requests are in the form the gate now takes. The sound stops for
    the moment the new router takes to start.
    """
    if not self.is__updated():
      return
    self.log("Account-Tree was installed again; the router starts again with the new code")
    self.restart__now()

  def reload(self):
    self.restart__if_updated()
    route = self.fetch()
    if route is None:
      # A request that failed is not an answer of no route: what runs is
      # kept, and the next notice, or SIGHUP, asks again.
      self.log("kept what runs, as the route could not be read")
      return
    self.plan = plan__of(route ,self.name)
    self.count__unlink = {}
    self.count__link_fail = {}
    self.count__held_restart = {}
    self.count__default = {}
    self.time__default = {}
    self.count__move = {}
    self.time__move = {}
    self.time__gasket = {}
    self.count__mute_assert = {}
    self.node__apply()
    self.tunnel__apply()
    self.volume__applied = {}
    # a reload follows a change to the records, as the tree first being
    # configured: the devices are reported again
    self.device__reported = None
    self.reconcile()
    self.log(f"reloaded: {len(self.plan.gasket)} gasket nodes, {len(self.plan.node)} nodes, {len(self.plan.tunnel)} tunnels"
             f", {len(self.plan.link)} links")

  def tend(self):
    """
    What the router does every few seconds, whatever else comes: start again
    with new code once Account-Tree is installed again; once PipeWire is
    reached, start again a tunnel or node holder that ended, and one whose
    node went; look at its account's sound and report it, repairing what
    stays wrong; in the hub, have the routers not running started.
    """
    self.time__tend = time.monotonic()
    self.restart__if_updated()
    if self.reachable__check():
      dead = [k for k ,(p ,*_) in self.process.items() if p.poll() is not None]
      dead__node = [n for n ,(p ,*_) in self.node_holder.items() if p.poll() is not None]
      for k in dead + dead__node: self.log(f"{k} ended; starting it again")
      if dead or dead__node:
        self.node__apply(); self.tunnel__apply()
      self.held__check()
    self.health__tend()
    self.ensure__tend()

  def run(self):
    signal.signal(signal.SIGHUP ,lambda *_: self.event.put(("reload" ,None)))
    signal.signal(signal.SIGTERM ,lambda *_: self.event.put(("stop" ,None)))
    signal.signal(signal.SIGINT ,lambda *_: self.event.put(("stop" ,None)))
    self.monitor__start()
    self.notice__start()
    self.reload()
    self.time__tend = time.monotonic()
    try:
      while True:
        try:
          kind ,value = self.event.get(timeout=max(0.1 ,self.time__tend + SECOND__POLL - time.monotonic()))
        except queue_.Empty:
          kind ,value = "poll" ,None
        if kind == "stop":
          break
        if kind == "reload":
          self.reload()
        elif kind == "graph":
          self.graph.update(value)
          self.reconcile()
        elif kind == "monitor ended":
          if value is self.monitor:
            time.sleep(SECOND__RETRY)
            self.monitor__start()
        # tended on time, however many events come: a busy graph, or pw-dump
        # ending again and again while PipeWire is not reached, does not put
        # it off
        if time.monotonic() - self.time__tend >= SECOND__POLL:
          self.tend()
          self.reconcile()
    finally:
      self.stop()
