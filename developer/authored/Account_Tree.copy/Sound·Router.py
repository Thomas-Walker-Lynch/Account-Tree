# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Sound·Router - the router: what carries out an account's sound in its own
PipeWire, under the account. See document/design_audio.html.

The router asks the request gate, with sound_route_show, what it is to do,
at start, each time its tree's notice is written (Notice.py), and when told
to reload (SIGHUP), and builds a plan from the answer. Reloading changes
only what the new plan changes: a tunnel, a loopback or the node holder
whose description is the same keeps running, so a reload does not interrupt
the sound already flowing.

  in the hub, the login account's PipeWire
    a node for each bus, a null sink of media class Audio/Bus, which the
    sound settings do not list and WirePlumber does not link
    for each FIFO of the tree, a pipe-tunnel: on a gather end, a playback
    stream that reads the FIFO and that the router links into the bus; on a
    broadcast end, a capture stream that the router links from the bus's
    monitor and that writes the FIFO
    for each device connection, a loopback: @output on a broadcast end,
    from the bus's monitor to the hub's chosen output; @input on a gather
    end, from the hub's chosen input into the bus. The device side of each
    loopback is left to WirePlumber, so it follows the person's choice
    the bit bucket, a null sink and a null source
    the login account's program lines: each new stream of its own programs
    is given the bit bucket as its target, so WirePlumber does not take it
    to the chosen output, and the router links it within the hub to the bus
    end its first matching line names; a stream no line names is left on
    the bit bucket

  in another account's PipeWire
    for each FIFO, a pipe-tunnel: a sink named for the bus on a gather end,
    a source named for it on a broadcast end
    the bit bucket, as the account's default output and input
    its program lines, which the router matches each new stream against

Each tunnel and loopback runs as a process of its own, pipewire -c <conf>,
so one is started or stopped without restarting the account's PipeWire. The
nodes are made by one pw-cli the router keeps running, so they go when the
router does. The router watches the account's PipeWire with pw-dump --monitor:
it makes the links the plan holds in the hub with pw-link, and removes a
link between nodes the plan links that it does not hold, and gives each new stream of a program a target with pw-metadata,
the bus end its first matching line names, or the bit bucket. It does not
rely on WirePlumber following the target: it links the stream to its
target itself, port to port by id, and removes a link of the stream to any
other node, as to the chosen output WirePlumber gave it first. Should
something keep making such a link, the router stops removing it after a
few times, and says so. Streams Account-Tree makes carry the property
account_tree.stream, and are left alone.

  plan__of(route ,name)   the plan for a route, as sound_route_show answers
  Router                  carries out plans, from run() until stopped
"""

import codecs ,json ,os ,re ,select ,signal ,subprocess ,sys ,threading ,time
import queue as queue_
from pathlib import Path

import Notice

PROP__MARK = "account_tree.stream"
LIST__CHANNEL = ("FL" ,"FR")
NODE__BIT_BUCKET_SINK = "Account-Tree.bit_bucket.sink"
NODE__BIT_BUCKET_SOURCE = "Account-Tree.bit_bucket.source"
PREFIX__NODE = "Account-Tree."
CLASS__PLAYING = "Stream/Output/Audio"
CLASS__CAPTURING = "Stream/Input/Audio"
SECOND__RETRY = 2.0
SECOND__POLL = 5.0
UNLINK__MAX = 3
LINK_FAIL__MAX = 3         # a link that fails is tried this many times until the next reload


# --------------------------------------------------------------------------------
# names

def node__bus(number):
  "in the hub, the node of bus number"
  return f"Account-Tree.bus.{number}"

def node__end(number ,end):
  "in another account, the sink or source of one end of bus number"
  return f"Account-Tree.bus.{number}.{end}"

def node__tunnel(account ,number ,end):
  "in the hub, the stream of one account's FIFO for one end of bus number"
  return f"Account-Tree.{end}.{account}.{number}"

def node__device(device ,number):
  "in the hub, the loopback side the router links, for a device on bus number"
  return f"Account-Tree.{device.lstrip('@')}.{number}"

def quote(text):
  "a string in PipeWire's configuration syntax"
  return '"' + str(text).replace("\\" ,"\\\\").replace('"' ,'\\"') + '"'


# --------------------------------------------------------------------------------
# the plan

class Plan:
  """
  What the router is to run: tunnel, configuration text by key, one process
  each; node, the properties of each node pw-cli makes; link, the pairs of
  ports to link, output then input, each written node.name:port.name; rule,
  the program lines in order, as (end ,node to target ,pattern ,is__every),
  a line with is__every adding its target to the others that match, one
  without it ending the search; in the hub, device, each device on a bus
  end, as (device node name ,kind ,bus node name), and volume, each
  producer's volume, as (percent ,is__mute), by where it is set: ("node"
  ,node name) for a bus or an account's tunnel into the hub, set on the
  node; ("device" ,node name) for a source device, set through WirePlumber,
  as the desktop sets a device's volume; and ("own" ,) for the hub's own
  programs, set on each of their streams.
  """
  def __init__(self):
    self.is__hub = False
    self.tunnel = {}
    self.node = []
    self.link = set()
    self.rule = []
    self.device = []
    self.volume = {}

  def text(self):
    "the plan, to read"
    line = [f"hub: {'yes' if self.is__hub else 'no'}" ,"node"]
    line += [f"  {n}" for n in self.node] or ["  -"]
    line += ["process"]
    line += [f"  {key}" for key in sorted(self.tunnel)] or ["  -"]
    line += ["link"]
    line += [f"  {o} -> {i}" for o ,i in sorted(self.link)] or ["  -"]
    line += ["rule"]
    line += [f"  {end:<10} {pattern.pattern:<30} -> {target}{'  (every)' if is__every else ''}"
             for end ,target ,pattern ,is__every in self.rule] or ["  -"]
    if self.is__hub:
      line += ["device"]
      line += [f"  {kind:<7} {device} <-> {bus}" for device ,kind ,bus in self.device] or ["  -"]
      line += ["volume"]
      line += [f"  {' '.join(key)}: {percent}%{' muted' if is__mute else ''}" for key ,(percent ,is__mute) in sorted(self.volume.items())] or ["  -"]
    return "\n".join(line)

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

def node__null(name ,description ,media_class ,priority ,more=""):
  "the properties pw-cli is given to make a null node"
  return ("{ factory.name = support.null-audio-sink"
          f" node.name = {quote(name)} node.description = {quote(description)}"
          f" media.class = {quote(media_class)} audio.position = [ FL FR ]"
          f" priority.session = {priority} {PROP__MARK} = true object.linger = false{more} }}")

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
  sound_route_show answers; an empty plan for None.
  """
  plan = Plan()
  if route is None:
    return plan
  plan.is__hub = route["is__hub"]
  map__bus = {bus["number"]: f"bus {bus['number']}" for bus in route["list__bus"]}
  # the bit bucket: the default output and input of an account other than
  # the login account, whose defaults are the person's chosen devices
  priority = 1 if plan.is__hub else 2000
  plan.node.append(node__null(NODE__BIT_BUCKET_SINK ,"bit bucket" ,"Audio/Sink" ,priority))
  plan.node.append(node__null(NODE__BIT_BUCKET_SOURCE ,"bit bucket" ,"Audio/Source/Virtual" ,priority))
  if plan.is__hub:
    # a bus's broadcast end is its monitor; monitor.channel-volumes makes
    # the bus's volume apply to it
    for number ,description in sorted(map__bus.items()):
      plan.node.append(node__null(node__bus(number) ,description ,"Audio/Bus" ,0 ," monitor.channel-volumes = true"))
    # each producer's volume, where it is set
    list__fifo_gather = [f for f in route["list__fifo"] if f["end"] == "gather"]
    for v in route.get("list__volume" ,[]):
      value = (min(v["volume__percent"] ,v["limit__percent"]) ,v["is__mute"])
      if v["kind"] == "bus":
        plan.volume[("node" ,node__bus(int(v["name"])))] = value
      elif v["kind"] == "device":
        plan.volume[("device" ,v["name"])] = value
      elif v["name"] == name:
        plan.volume[("own" ,)] = value
      else:
        for f in list__fifo_gather:
          if f["account"] == v["name"]:
            plan.volume[("node" ,node__tunnel(v["name"] ,f["bus__number"] ,"gather"))] = value
    for fifo in route["list__fifo"]:
      number ,end = fifo["bus__number"] ,fifo["end"]
      stream = node__tunnel(fifo["account"] ,number ,end)
      mode = "playback" if end == "gather" else "capture"
      plan.tunnel[f"{end}.{fifo['account']}.{number}"] = conf__module("libpipewire-module-pipe-tunnel"
        ,f"{{ tunnel.mode = {mode} pipe.filename = {quote(fifo['path'])}"
         f" stream.props = {{ node.name = {quote(stream)} node.description = {quote(fifo['account'] + ' on ' + map__bus.get(number ,str(number)))}"
         f" node.autoconnect = false node.dont-reconnect = true {PROP__MARK} = true }} }}")
      for c in LIST__CHANNEL:
        if end == "gather":
          plan.link.add((f"{stream}:output_{c}" ,f"{node__bus(number)}:input_{c}"))
        else:
          plan.link.add((f"{node__bus(number)}:monitor_{c}" ,f"{stream}:input_{c}"))
    # a bus's sum added to another bus: its monitor linked to the other's
    # input; a link in a loop is not in the route
    for link in route.get("list__bus_link" ,[]):
      if link["from"] in map__bus and link["to"] in map__bus and link["from"] != link["to"]:
        for c in LIST__CHANNEL:
          plan.link.add((f"{node__bus(link['from'])}:monitor_{c}" ,f"{node__bus(link['to'])}:input_{c}"))
    # each device on a bus end: a sink hears the bus's monitor, a source
    # feeds the bus's input; the router links those on this system
    for device in route["list__device"]:
      if device["bus__number"] not in map__bus: continue
      kind = "sink" if device["end"] == "broadcast" else "source"
      plan.device.append((device["device"] ,kind ,node__bus(device["bus__number"])))
    # the hub's own programs: each line names a bus node of the hub itself
    for line in route["list__line"]:
      if line["bus__number"] not in map__bus: continue
      try:
        pattern = re.compile(line["pattern"])
      except re.error:
        continue
      plan.rule.append((line["end"] ,node__bus(line["bus__number"]) ,pattern ,line.get("is__every" ,False)))
    return plan
  for fifo in route["list__fifo"]:
    number ,end = fifo["bus__number"] ,fifo["end"]
    mode = "sink" if end == "gather" else "source"
    plan.tunnel[f"{end}.{number}"] = conf__module("libpipewire-module-pipe-tunnel"
      ,f"{{ tunnel.mode = {mode} pipe.filename = {quote(fifo['path'])}"
       f" stream.props = {{ node.name = {quote(node__end(number ,end))} node.description = {quote(map__bus.get(number ,str(number)))}"
       f" priority.session = 1000 {PROP__MARK} = true }} }}")
  set__reached = {(f["bus__number"] ,f["end"]) for f in route["list__fifo"]}
  for line in route["list__line"]:
    if (line["bus__number"] ,line["end"]) not in set__reached: continue
    try:
      pattern = re.compile(line["pattern"])
    except re.error:
      continue
    plan.rule.append((line["end"] ,node__end(line["bus__number"] ,line["end"]) ,pattern ,line.get("is__every" ,False)))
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

  def binary__of(self ,props):
    "the program a node's stream is of: its application.process.binary, or its client's"
    binary = props.get("application.process.binary")
    if binary: return binary
    client = self.object.get(props.get("client.id"))
    return (client or {}).get("props" ,{}).get("application.process.binary")


def is__marked(props):
  return str(props.get(PROP__MARK ,"")).lower() in ("true" ,"1")

def channel__bus(channel ,is__playing):
  """
  The bus channels a stream's port of the channel is linked with: a playing
  stream's FL to the bus's FL, MONO to both, a rear or side left to FL; a
  capturing stream's FL from the bus's FL, MONO from FL alone, so a mono
  recording is not the sum of both at twice the level.
  """
  channel = (channel or "").upper()
  if channel in LIST__CHANNEL:
    return [channel]
  if not is__playing:
    return ["FR"] if channel.endswith("R") and channel != "MONO" else ["FL"]
  if channel.endswith("L") and channel != "MONO":
    return ["FL"]
  if channel.endswith("R"):
    return ["FR"]
  return list(LIST__CHANNEL)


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
    self.process = {}        # key -> (Popen ,conf text)
    self.node_holder = None  # (Popen ,list of node properties)
    self.set__routed = set()
    self.map__stream = {}      # a stream's node id -> (the node names it is linked to ,is__playing)
    self.device__reported = None   # in the hub, the devices last reported
    self.volume__applied = {}      # in the hub, a node's id -> the (percent ,is__mute) it was given
    self.count__link_fail = {}     # a pair of port ids -> how many times linking them failed
    self.count__unlink = {}
    self.monitor = None
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    self.dirpa__conf = Path(runtime) / "Account-Tree-router"

  # ---- processes

  def tunnel__apply(self):
    self.dirpa__conf.mkdir(mode=0o700 ,exist_ok=True)
    for key in [k for k in self.process if k not in self.plan.tunnel]:
      self.process__stop(key)
    for key ,text in self.plan.tunnel.items():
      running = self.process.get(key)
      if running and running[1] == text and running[0].poll() is None: continue
      if running: self.process__stop(key)
      fpa = self.dirpa__conf / f"{key}.conf"
      fpa.write_text(text ,encoding="utf-8")
      self.process[key] = (subprocess.Popen(["pipewire" ,"-c" ,str(fpa)] ,stdin=subprocess.DEVNULL
                                            ,stdout=subprocess.DEVNULL ,stderr=subprocess.DEVNULL) ,text)
      self.log(f"started {key}")

  def process__stop(self ,key):
    p ,_ = self.process.pop(key)
    if p.poll() is None:
      p.terminate()
      try: p.wait(timeout=5)
      except subprocess.TimeoutExpired: p.kill()
    try: (self.dirpa__conf / f"{key}.conf").unlink()
    except OSError: pass
    self.log(f"stopped {key}")

  def node__apply(self):
    if self.node_holder and self.node_holder[1] == self.plan.node and self.node_holder[0].poll() is None:
      return
    self.node__stop()
    if not self.plan.node: return
    p = subprocess.Popen(["pw-cli"] ,stdin=subprocess.PIPE ,stdout=subprocess.DEVNULL ,stderr=subprocess.DEVNULL ,text=True)
    for props in self.plan.node:
      p.stdin.write(f"create-node adapter {props}\n")
    p.stdin.flush()
    self.node_holder = (p ,list(self.plan.node))
    self.log(f"made {len(self.plan.node)} nodes")

  def node__stop(self):
    if self.node_holder:
      p ,_ = self.node_holder
      self.node_holder = None
      try: p.stdin.close()
      except OSError: pass
      if p.poll() is None:
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill()

  def stop(self):
    for key in list(self.process): self.process__stop(key)
    self.node__stop()
    if self.monitor and self.monitor.poll() is None:
      self.monitor.terminate()

  # ---- watching

  def monitor__start(self):
    self.graph = Graph()
    self.set__routed = set()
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
    if self.plan.is__hub:
      self.link__reconcile()
      self.device_link__reconcile()
      self.device__report()
    self.stream__route()
    self.stream_link__reconcile()
    if self.plan.is__hub:
      self.volume__apply()

  # ---- the hub's devices

  def list__device_now(self):
    """
    The sound devices of the hub's PipeWire now: each sink and source not
    Account-Tree's own, as dictionaries of node_name, kind, description and
    is__default, by node name.
    """
    default = {"sink": self.default__name("default.audio.sink") ,"source": self.default__name("default.audio.source")}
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
    changed: a bus's or a tunnel's channel volumes and mute, set on the node;
    a source device's through WirePlumber, wpctl, whose percent is the
    desktop's own; each of the hub's own streams' channel volumes.
    """
    map__node_id = {o["props"].get("node.name"): i for i ,o in self.graph.of_type(":Node")}
    def channel__count(node):
      n = sum(1 for _ ,o in self.graph.of_type(":Port") if o["props"].get("node.id" ,o["info"].get("node-id")) == node)
      return max(n ,1)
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
    list__target = []
    for key ,value in self.plan.volume.items():
      if key[0] == "own":
        list__target += [(i ,value ,props ,"its own program") for i in self.map__stream]
      else:
        node = map__node_id.get(key[1])
        if node is not None:
          list__target.append((node ,value ,wpctl if key[0] == "device" else props ,key[1]))
    for node ,(percent ,is__mute) ,setter ,what in list__target:
      if self.volume__applied.get(node) == (percent ,is__mute): continue
      if setter(node ,percent ,is__mute):
        self.volume__applied[node] = (percent ,is__mute)
        self.log(f"set the volume of {what}: {percent}%{' muted' if is__mute else ''}")

  def link__reconcile(self):
    """
    Make the planned links that are missing, and remove a link between two of
    the nodes the plan links, the buses and the sides of the tunnels and
    loopbacks it joins to them, that the plan does not hold. A link to any
    other node is left alone: the device side of a loopback, and the bit
    bucket, are WirePlumber's to link, and the hub's chosen output can be
    the bit bucket. Should something keep making a link the router removes,
    the router stops removing it after a few times, and says so, rather than
    the two working against each other without end.
    """
    name = set(self.graph.port__name().values())
    now = self.graph.link()
    for out ,in_ in sorted(self.plan.link - now):
      if out in name and in_ in name:
        self.port__link(out ,in_ ,"planned")
    set__managed = {port.rpartition(":")[0] for pair in self.plan.link for port in pair}
    for out ,in_ in sorted(now - self.plan.link):
      if out.rpartition(":")[0] not in set__managed or in_.rpartition(":")[0] not in set__managed: continue
      count = self.count__unlink.get((out ,in_) ,0)
      if count >= UNLINK__MAX:
        if count == UNLINK__MAX:
          self.log(f"left {out} -> {in_}: something links it again each time it is removed")
          self.count__unlink[(out ,in_)] = count + 1
        continue
      if subprocess.run(["pw-link" ,"-d" ,out ,in_] ,stdin=subprocess.DEVNULL ,capture_output=True).returncode == 0:
        self.count__unlink[(out ,in_)] = count + 1
        self.log(f"unlinked {out} -> {in_}")

  def target__of(self ,media_class ,binary):
    """
    The nodes a new stream is to reach: those of the lines that match it,
    each line with is__every adding its target, the first line without it
    ending the search; the bit bucket when none matches.
    """
    end = "gather" if media_class == CLASS__PLAYING else "broadcast"
    list__target = []
    for rule_end ,target ,pattern ,is__every in self.plan.rule:
      if rule_end == end and pattern.fullmatch(binary or ""):
        if target not in list__target: list__target.append(target)
        if not is__every: break
    return list__target or [NODE__BIT_BUCKET_SINK if end == "gather" else NODE__BIT_BUCKET_SOURCE]

  def stream__route(self):
    if not self.plan.node: return
    present = set()
    for i ,o in self.graph.of_type(":Node"):
      props = o["props"]
      media_class = props.get("media.class")
      if media_class not in (CLASS__PLAYING ,CLASS__CAPTURING) or is__marked(props): continue
      present.add(i)
      if i in self.set__routed: continue
      binary = self.graph.binary__of(props)
      list__target = self.target__of(media_class ,binary)
      target = ", ".join(list__target)
      is__playing = media_class == CLASS__PLAYING
      bucket = NODE__BIT_BUCKET_SINK if is__playing else NODE__BIT_BUCKET_SOURCE
      if self.plan.is__hub:
        # in the hub the stream's target is the bit bucket, so WirePlumber
        # does not take it to a device, and the router links it to the
        # buses as well; a bus is not a node WirePlumber links
        metadata = bucket
        self.map__stream[i] = ([bucket] + [t for t in list__target if t != bucket] ,is__playing)
      else:
        metadata = list__target[0]
        self.map__stream[i] = (list__target ,is__playing)
      # the form WirePlumber's own documents give: the default metadata, and
      # the target's node name typed Spa:String
      done = subprocess.run(["pw-metadata" ,"-n" ,"default" ,str(i) ,"target.object" ,metadata ,"Spa:String"]
                            ,stdin=subprocess.DEVNULL ,capture_output=True)
      if done.returncode != 0:
        self.log(f"pw-metadata gave {binary or i} no target: {(done.stderr or b'').decode(errors='replace').strip()}")
      self.set__routed.add(i)
      self.log(f"routed {binary or props.get('application.name') or i} to {target}")
    self.set__routed &= present
    self.map__stream = {i: v for i ,v in self.map__stream.items() if i in present}

  def stream_link__reconcile(self):
    """
    Link each routed stream to the nodes it is to reach, port to port by id,
    as node names of streams need not be unique: a playing stream's output
    ports to the node's inputs, a recording stream's input ports from the
    node's outputs, a sink's monitor or a source's capture, channel by
    channel. Remove a link between a routed stream and any other node.
    """
    map__node_name = {i: o["props"].get("node.name") for i ,o in self.graph.of_type(":Node")}
    list__port = []
    for i ,o in self.graph.of_type(":Port"):
      node = o["props"].get("node.id" ,o["info"].get("node-id"))
      name = o["props"].get("port.name") or ""
      channel = (o["props"].get("audio.channel") or name.rpartition("_")[2]).upper()
      list__port.append((i ,node ,o["info"].get("direction") ,channel))
    def port__of(node ,direction ,channel):
      for i ,n ,d ,c in list__port:
        if n == node and d == direction and c == channel:
          return i
      return None
    map__node_id = {n: i for i ,n in map__node_name.items() if n}
    desired = set()
    map__allowed = {}
    for stream ,(list__target ,is__playing) in self.map__stream.items():
      map__allowed[stream] = {map__node_id.get(t) for t in list__target} - {None}
      for target in list__target:
        node = map__node_id.get(target)
        if node is None: continue
        for i ,n ,direction ,channel in list__port:
          if n != stream: continue
          if is__playing and direction == "output":
            for c in channel__bus(channel ,True):
              other = port__of(node ,"input" ,c)
              if other is not None: desired.add((i ,other))
          elif not is__playing and direction == "input":
            for c in channel__bus(channel ,False):
              other = port__of(node ,"output" ,c)
              if other is not None: desired.add((other ,i))
    now = set()
    for _ ,o in self.graph.of_type(":Link"):
      info = o["info"]
      pair = (info.get("output-port-id") ,info.get("input-port-id"))
      for stream ,other in ((info.get("output-node-id") ,info.get("input-node-id"))
                            ,(info.get("input-node-id") ,info.get("output-node-id"))):
        if stream in map__allowed:
          now.add(pair)
          if other not in map__allowed[stream] and pair not in desired:
            self.stream_link__remove(pair ,map__node_name.get(stream) ,map__node_name.get(other))
    for out ,in_ in sorted(desired - now):
      self.port__link(out ,in_ ,"stream")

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

  def stream_link__remove(self ,pair ,stream ,other):
    "remove a link of a routed stream to a node it is not to reach, a few times at most"
    count = self.count__unlink.get(pair ,0)
    if count >= UNLINK__MAX:
      if count == UNLINK__MAX:
        self.log(f"left the link of {stream} to {other}: something links it again each time it is removed")
        self.count__unlink[pair] = count + 1
      return
    if subprocess.run(["pw-link" ,"-d" ,str(pair[0]) ,str(pair[1])] ,stdin=subprocess.DEVNULL
                      ,capture_output=True).returncode == 0:
      self.count__unlink[pair] = count + 1
      self.log(f"unlinked {stream} from {other}")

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
    self.stop()
    if self.monitor and self.monitor.poll() is None:
      self.monitor.terminate()
    os.execv(sys.executable ,[sys.executable] + sys.argv)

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
    self.node__apply()
    self.tunnel__apply()
    self.set__routed = set()
    self.map__stream = {}
    self.volume__applied = {}
    # a reload follows a change to the records, as the tree first being
    # configured: the devices are reported again
    self.device__reported = None
    self.reconcile()
    self.log(f"reloaded: {len(self.plan.tunnel)} processes, {len(self.plan.link)} links, {len(self.plan.rule)} rules")

  def run(self):
    signal.signal(signal.SIGHUP ,lambda *_: self.event.put(("reload" ,None)))
    signal.signal(signal.SIGTERM ,lambda *_: self.event.put(("stop" ,None)))
    signal.signal(signal.SIGINT ,lambda *_: self.event.put(("stop" ,None)))
    self.monitor__start()
    self.notice__start()
    self.reload()
    try:
      while True:
        try:
          kind ,value = self.event.get(timeout=SECOND__POLL)
        except queue_.Empty:
          kind ,value = "poll" ,None
        if kind == "stop":
          break
        if kind == "reload":
          self.reload(); continue
        if kind == "graph":
          self.graph.update(value)
        elif kind == "monitor ended":
          if value is self.monitor:
            time.sleep(SECOND__RETRY)
            self.monitor__start()
          continue
        elif kind == "poll":
          self.restart__if_updated()
          dead = [k for k ,(p ,_) in self.process.items() if p.poll() is not None]
          if dead or (self.node_holder and self.node_holder[0].poll() is not None):
            for k in dead: self.log(f"{k} ended; starting it again")
            self.node__apply(); self.tunnel__apply()
        self.reconcile()
    finally:
      self.stop()
