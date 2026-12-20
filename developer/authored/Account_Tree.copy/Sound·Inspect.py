# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Sound·Inspect - what this account's PipeWire holds about one node, as lines
of text a person reads, and copies into a report

The facts come from one pw-dump of the account's own PipeWire, so they are
what the window or the probe sees under the account it runs under: a login
account's window sees the hub, with its devices, buses and the streams of
each child's tunnels; a child's sees its own gasket.

For a device, the lines answer what is asked of it when sound is missing:
its id and serial, its names, its profile, its state; whether it is muted
and at what volume, as the node has it and as its route has it, the route
being where WirePlumber sets a device's volume and mute, in the device's
own mixer where it has one; whether WirePlumber keeps the route's settings
and so restores them; and what it is linked to.

  list__object()                       the objects of one pw-dump, or an error text
  node__by_name(list__object ,name)    the node of that node.name, or None
  list__fact(list__object ,name)       the lines for the node of that name

The work functions print nothing; the window and the probe show the lines.
"""
import json ,subprocess

TIMEOUT = 10

def list__object():
  "the objects of one pw-dump of this account's PipeWire, or an error text"
  try:
    done = subprocess.run(["pw-dump" ,"--no-colors"] ,stdin=subprocess.DEVNULL ,capture_output=True ,text=True
                          ,timeout=TIMEOUT)
    return json.loads(done.stdout or "[]")
  except (OSError ,subprocess.TimeoutExpired ,ValueError) as error:
    return f"pw-dump: {error}"

def props__of(o):
  return (o.get("info") or {}).get("props") or {}

def node__by_name(list__object_ ,name):
  "the node whose node.name is name, or None"
  for o in list__object_:
    if str(o.get("type" ,"")).endswith(":Node") and props__of(o).get("node.name") == name:
      return o
  return None

def param__first(o ,key):
  "the first dictionary of the object's param key that holds anything, or {}"
  for p in ((o.get("info") or {}).get("params") or {}).get(key) or []:
    if isinstance(p ,dict) and p: return p
  return {}

def volume__text(props):
  "a Props or a route's props in a few words: mute, channel volumes as percents, and the soft ones when they differ"
  if not props: return "not given"
  part = []
  if "mute" in props: part.append("muted" if props["mute"] else "not muted")
  volume = props.get("channelVolumes")
  if isinstance(volume ,list) and volume:
    # PipeWire keeps a gain; the desktop's percent is its cube root
    part.append("volume " + "/".join(f"{round(max(v ,0) ** (1 / 3) * 100)}%" for v in volume))
  if props.get("softMute"): part.append("soft mute on")
  soft = props.get("softVolumes")
  if isinstance(soft ,list) and soft and any(abs(v - 1.0) > 1e-6 for v in soft):
    part.append("soft volume " + "/".join(f"{round(max(v ,0) ** (1 / 3) * 100)}%" for v in soft))
  return ", ".join(part) or "not given"

def route__of(list__object_ ,node):
  "the route of the node's device that the node plays or records through, or None"
  props = props__of(node)
  device_id = props.get("device.id")
  index = props.get("card.profile.device")
  if device_id is None or index is None: return None
  for o in list__object_:
    if o.get("id") != device_id: continue
    for route in ((o.get("info") or {}).get("params") or {}).get("Route") or []:
      if isinstance(route ,dict) and str(route.get("device")) == str(index):
        return route
  return None

def list__link_text(list__object_ ,node_id):
  "each link to or from the node, as node:port -> node:port, with its state"
  map__node = {o["id"]: props__of(o).get("node.name" ,str(o["id"])) for o in list__object_
               if str(o.get("type" ,"")).endswith(":Node")}
  map__port = {o["id"]: props__of(o).get("port.name" ,str(o["id"])) for o in list__object_
               if str(o.get("type" ,"")).endswith(":Port")}
  result = []
  for o in list__object_:
    if not str(o.get("type" ,"")).endswith(":Link"): continue
    info = o.get("info") or {}
    out_node ,in_node = info.get("output-node-id") ,info.get("input-node-id")
    if node_id not in (out_node ,in_node): continue
    result.append(f"{map__node.get(out_node ,out_node)}:{map__port.get(info.get('output-port-id') ,'?')}"
                  f" -> {map__node.get(in_node ,in_node)}:{map__port.get(info.get('input-port-id') ,'?')}"
                  f"  [{info.get('state' ,'?')}]")
  return sorted(result)

def list__fact(list__object_ ,name):
  "the lines a person reads about the node named name in this PipeWire"
  if isinstance(list__object_ ,str):
    return [f"this account's PipeWire could not be read: {list__object_}"]
  node = node__by_name(list__object_ ,name)
  if node is None:
    return [f"{name}: not in this account's PipeWire now"]
  props = props__of(node)
  info = node.get("info") or {}
  result = [f"node id {node['id']}, serial {props.get('object.serial' ,'-')}, {props.get('media.class' ,'-')}"
            ,f"node name: {name}"
            ,f"description: {props.get('node.description' ,'-')}"]
  if props.get("node.nick"): result.append(f"nick: {props['node.nick']}")
  if props.get("device.profile.description"): result.append(f"profile: {props['device.profile.description']}")
  result.append(f"state: {info.get('state' ,'-')}" + (f", error {info['error']}" if info.get("error") else ""))
  result.append(f"the node's volume: {volume__text(param__first(node ,'Props'))}")
  route = route__of(list__object_ ,node)
  if route is not None:
    route_props = route.get("props") or {}
    result.append(f"its route, {route.get('description') or route.get('name' ,'-')}: {volume__text(route_props)}")
    result.append("can be muted: " + ("yes, through its route, which WirePlumber sets in the device's own mixer where it has one"
                                      if "mute" in route_props else "by PipeWire alone, as its route gives no mute"))
    result.append("WirePlumber keeps the route's volume and mute, and restores them when it takes the device: "
                  + ("yes" if route.get("save") else "not marked to"))
  elif props.get("device.id") is not None:
    result.append("its route: not found on its device")
  list__link = list__link_text(list__object_ ,node["id"])
  result.append("links: " + ("none" if not list__link else ""))
  result += [f"  {line}" for line in list__link]
  return result
