# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Request·Language - the language definition of Request, the instruction
language a person's Account-Tree program gives the request gate in.

Data only; see Man-In-Grey's Language.py for its form. Each instruction is a
request, named for the work it asks for, so the guard can check it against
who asked and what the account tree allows. A journal holds one request.

  enter(account_name ,display ,terminal_type ,>session)
                       start a login session of account_name, a child account
                       below the account that asked, on a new terminal, and
                       write the terminal to session. display names the
                       asking account's display, for the child to open
                       windows on; each of its texts is empty where there is
                       none. terminal_type is the TERM the session is given.
                       session holds the terminal's master side, a
                       descriptor, which the asking program relays its own
                       terminal to.
  window_open(account_name ,display)
                       start the resource window of account_name, a child
                       account below the account that asked, running under
                       account_name, on the asking account's display, which
                       is given to account_name as enter gives it. The window
                       acts with account_name's authority, as one opened from
                       a shell under it does.
  make_child_account(account_name ,>made)
                       make the account account_name, whose parent, the name
                       before its last '·', is the account that asked or an
                       account below it, on the parent's storage, with its
                       home mounted, and write its name and uids to made
  deallocate(account_name)
                       remove account_name, an account below the one that
                       asked with none below it: its processes are ended, its
                       system account goes, its uids are retired, and its home
                       is moved into account-deallocated/ on its storage
  share_with(account_name ,list__account_name)
                       share account_name with each account of the list: each
                       becomes a member of account_name's own group, on every
                       system the storage is attached to
  share_remove(account_name ,list__account_name)
                       end those shares
  sound_show(account_name ,>sound)
                       what the window shows of account_name's sound: its
                       tree's buses with the accounts and devices on each end,
                       whether the grant reaches account_name, the marks of
                       the rows of account_name, the devices and its child
                       accounts, the links between buses, and account_name's
                       connection table
  sound_permit_issue(account_name ,permit)
  sound_permit_revoke(account_name ,permit)
                       issue account_name a permit, or revoke it: grant.<end>,
                       its grant switch for an end, or a bus end, as 1.gather
                       or 2.broadcast
  sound_own_on(account_name ,permit)
  sound_own_off(account_name ,permit)
                       turn one of account_name's own switches on or off:
                       master.<end>, for its whole panel, or self.<end>, for
                       its own programs; account_name is the asking account
                       or below it
  sound_device_issue(device ,permit)
  sound_device_revoke(device ,permit)
                       set a device's row, @output or @input, in the asking
                       account's tree, the asking account being its login
                       account: grant, its switch, or a bus end it is put on
  sound_connection_set(account_name ,text__connection)
                       replace account_name's connection table with the text
  sound_connection_reset(account_name)
                       put account_name's default connection table back
  sound_bus_add(bus__number)
                       add a bus to the asking account's tree, the asking
                       account being its login account, right of the bus
                       bus__number, or at the right end for 0; it is given
                       the number one past the highest in use or retired
  sound_bus_enable(bus__number)
  sound_bus_disable(bus__number)
                       enable or disable a bus: a disabled bus keeps its
                       connections, and the hub does not make it
  sound_bus_renumber()
                       number the buses 1, 2, 3 from left to right
  sound_bus_volume_set(bus__number ,volume__percent ,volume__percent ,is__mute)
                       set a bus's broadcast volume, its limit, and whether it
                       is muted
  sound_account_volume_set(account_name ,volume__percent ,volume__percent ,is__mute)
                       set the volume of what account_name's programs produce,
                       its limit, and whether it is muted; account_name is the
                       asking account or below it
  sound_device_volume_set(device ,volume__percent ,volume__percent ,is__mute)
                       set the volume of a source device, an input, of the
                       asking account's tree, the asking account being its login
                       account
  sound_device_delete(device)
                       delete a device row, of a device not on this system
  sound_device_report(list__device_report)
                       the hub's router reports the devices of its PipeWire
  sound_bus_remove(bus__number)
                       remove a bus no connection table names
  sound_bus_link(bus__number ,bus__number)
  sound_bus_unlink(bus__number ,bus__number)
                       link the first bus's broadcast end to the second's
                       gather end, or unlink them, for the login account
  sound_route_show(>route)
                       what the asking account's router is to do: its program
                       lines in force and its FIFOs, or, for the login
                       account, every FIFO of the tree and the device
                       connections in force
  file_list(account_name ,file_path ,>file_listing)
                       the entries of a directory of account_name, the asking
                       account or one below it, read under account_name; a
                       path without a leading / is from its home
  file_copy(account_name ,list__file_path ,account_name ,file_path ,file_option)
                       copy, or with file_option's is__move move, the items of
                       the first account into the directory file_path of the
                       second, each read under the first and made under the
                       second; both accounts are the asking account or below
                       it. See Transfer.py for the options
  file_share(account_name ,list__file_path ,list__account_name)
                       share account_name with each account of the list, as
                       share_with does, and open each item of account_name's
                       home to its group, under account_name: see Share·File.py
  file_unshare(account_name ,list__file_path)
                       close each item of account_name's home to its group,
                       under account_name; the shares stay
  file_open(account_name ,file_path ,display)
                       open a file of account_name with the program the desktop
                       gives its kind, xdg-open, started as a session of
                       account_name on the asking account's display, as
                       window_open starts a window
"""

NAME = "Request"

DEFINITION = {
  "list__type": [
    ["account_name" ,"text"]
    ,["display" ,["dictionary"
                  ,["display" ,"text"]            # DISPLAY, as :0, for X programs; empty for none
                  ,["wayland_display" ,"text"]    # the Wayland socket's absolute path; empty for none
                  ,["xauthority" ,"text"]]]       # the X authority file's absolute path; empty for none
    ,["terminal_type" ,"text"]
    ,["session" ,["dictionary" ,["pty" ,"descriptor"]]]
    ,["list__account_name" ,["list" ,"text"]]
    ,["made" ,["dictionary" ,["name" ,"text"] ,["database_uid" ,"integer"] ,["system_uid" ,"integer"]]]
    ,["permit" ,"text"]
    ,["text__connection" ,"text"]
    ,["bus__number" ,"integer"]
    ,["volume__percent" ,"integer"]
    ,["is__mute" ,"boolean"]
    ,["sound_bus" ,["dictionary" ,["number" ,"integer"] ,["is__off" ,"boolean"] ,["volume__percent" ,"integer"]
                    ,["limit__percent" ,"integer"] ,["is__mute" ,"boolean"]
                    ,["list__gather" ,["list" ,"text"]] ,["list__broadcast" ,["list" ,"text"]]]]
    ,["device_report" ,["dictionary" ,["node_name" ,"text"] ,["kind" ,"text"] ,["description" ,"text"]
                        ,["is__default" ,"boolean"]]]
    ,["list__device_report" ,["list" ,"device_report"]]
    ,["device" ,"text"]
    ,["sound_mark" ,["dictionary" ,["permit" ,"text"] ,["mark" ,"text"]]]
    ,["sound_row" ,["dictionary" ,["name" ,"text"] ,["kind" ,"text"] ,["description" ,"text"] ,["is__present" ,"boolean"]
                    ,["volume__percent" ,"integer"] ,["limit__percent" ,"integer"] ,["is__mute" ,"boolean"]
                    ,["list__mark" ,["list" ,"sound_mark"]]]]
    ,["sound_bus_link" ,["dictionary" ,["from" ,"integer"] ,["to" ,"integer"] ,["is__cycle" ,"boolean"]]]
    ,["sound_master" ,["dictionary" ,["end" ,"text"] ,["is__reached" ,"boolean"] ,["is__on" ,"boolean"]]]
    ,["sound" ,["dictionary" ,["login" ,"text"] ,["has__grant" ,"boolean"] ,["list__master" ,["list" ,"sound_master"]]
                ,["is__configured" ,"boolean"] ,["list__bus" ,["list" ,"sound_bus"]]
                ,["list__row" ,["list" ,"sound_row"]] ,["list__bus_link" ,["list" ,"sound_bus_link"]]
                ,["has__table" ,"boolean"] ,["connection" ,"text"]]]
    ,["route_bus" ,["dictionary" ,["number" ,"integer"]]]
    ,["route_volume" ,["dictionary" ,["kind" ,"text"] ,["name" ,"text"] ,["volume__percent" ,"integer"]
                       ,["limit__percent" ,"integer"] ,["is__mute" ,"boolean"]]]
    ,["route_line" ,["dictionary" ,["end" ,"text"] ,["bus__number" ,"integer"] ,["pattern" ,"text"] ,["is__every" ,"boolean"]]]
    ,["route_fifo" ,["dictionary" ,["account" ,"text"] ,["bus__number" ,"integer"] ,["end" ,"text"] ,["path" ,"text"]]]
    ,["route_device" ,["dictionary" ,["device" ,"text"] ,["bus__number" ,"integer"] ,["end" ,"text"]]]
    ,["route_bus_link" ,["dictionary" ,["from" ,"integer"] ,["to" ,"integer"]]]
    ,["route" ,["dictionary" ,["is__hub" ,"boolean"] ,["list__bus" ,["list" ,"route_bus"]]
                ,["list__volume" ,["list" ,"route_volume"]]
                ,["list__line" ,["list" ,"route_line"]] ,["list__fifo" ,["list" ,"route_fifo"]]
                ,["list__device" ,["list" ,"route_device"]] ,["list__bus_link" ,["list" ,"route_bus_link"]]]]
    ,["file_path" ,"text"]
    ,["list__file_path" ,["list" ,"text"]]
    ,["file_option" ,["dictionary" ,["exist" ,"text"] ,["merge" ,"text"] ,["is__move" ,"boolean"]
                      ,["is__outside_link" ,"boolean"] ,["is__setuid" ,"boolean"] ,["quiet" ,"text"]]]
    ,["file_entry" ,["dictionary" ,["name" ,"text"] ,["kind" ,"text"] ,["size" ,"integer"] ,["mtime" ,"integer"]
                     ,["mode" ,"integer"] ,["link" ,"text"]]]
    ,["file_listing" ,["dictionary" ,["path" ,"text"] ,["list__entry" ,["list" ,"file_entry"]]]]
  ]
  ,"list__format": [
    ["format__enter" ,["in" ,"account_name"] ,["in" ,"display"] ,["in" ,"terminal_type"] ,["out" ,"session"]]
    ,["format__window_open" ,["in" ,"account_name"] ,["in" ,"display"]]
    ,["format__make_child_account" ,["in" ,"account_name"] ,["out" ,"made"]]
    ,["format__account" ,["in" ,"account_name"]]
    ,["format__share" ,["in" ,"account_name"] ,["in" ,"list__account_name"]]
    ,["format__sound_show" ,["in" ,"account_name"] ,["out" ,"sound"]]
    ,["format__sound_permit" ,["in" ,"account_name"] ,["in" ,"permit"]]
    ,["format__sound_device" ,["in" ,"device"] ,["in" ,"permit"]]
    ,["format__sound_connection_set" ,["in" ,"account_name"] ,["in" ,"text__connection"]]
    ,["format__sound_bus" ,["in" ,"bus__number"]]
    ,["format__sound_bus_renumber"]
    ,["format__sound_bus_volume" ,["in" ,"bus__number"] ,["in" ,"volume__percent"] ,["in" ,"volume__percent"] ,["in" ,"is__mute"]]
    ,["format__sound_device_delete" ,["in" ,"device"]]
    ,["format__sound_account_volume" ,["in" ,"account_name"] ,["in" ,"volume__percent"] ,["in" ,"volume__percent"] ,["in" ,"is__mute"]]
    ,["format__sound_device_volume" ,["in" ,"device"] ,["in" ,"volume__percent"] ,["in" ,"volume__percent"] ,["in" ,"is__mute"]]
    ,["format__sound_device_report" ,["in" ,"list__device_report"]]
    ,["format__sound_bus_link" ,["in" ,"bus__number"] ,["in" ,"bus__number"]]
    ,["format__sound_route_show" ,["out" ,"route"]]
    ,["format__file_list" ,["in" ,"account_name"] ,["in" ,"file_path"] ,["out" ,"file_listing"]]
    ,["format__file_copy" ,["in" ,"account_name"] ,["in" ,"list__file_path"] ,["in" ,"account_name"] ,["in" ,"file_path"]
      ,["in" ,"file_option"]]
    ,["format__file_open" ,["in" ,"account_name"] ,["in" ,"file_path"] ,["in" ,"display"]]
    ,["format__file_share" ,["in" ,"account_name"] ,["in" ,"list__file_path"] ,["in" ,"list__account_name"]]
    ,["format__file_unshare" ,["in" ,"account_name"] ,["in" ,"list__file_path"]]
  ]
  ,"list__result": ["session" ,"made" ,"sound" ,"route" ,"file_listing"]
  ,"map__instruction": {
    "enter": "format__enter"
    ,"window_open": "format__window_open"
    ,"make_child_account": "format__make_child_account"
    ,"deallocate": "format__account"
    ,"share_with": "format__share"
    ,"share_remove": "format__share"
    ,"sound_show": "format__sound_show"
    ,"sound_permit_issue": "format__sound_permit"
    ,"sound_permit_revoke": "format__sound_permit"
    ,"sound_own_on": "format__sound_permit"
    ,"sound_own_off": "format__sound_permit"
    ,"sound_device_issue": "format__sound_device"
    ,"sound_device_revoke": "format__sound_device"
    ,"sound_connection_set": "format__sound_connection_set"
    ,"sound_connection_reset": "format__account"
    ,"sound_bus_add": "format__sound_bus"
    ,"sound_bus_enable": "format__sound_bus"
    ,"sound_bus_disable": "format__sound_bus"
    ,"sound_bus_renumber": "format__sound_bus_renumber"
    ,"sound_bus_volume_set": "format__sound_bus_volume"
    ,"sound_device_delete": "format__sound_device_delete"
    ,"sound_account_volume_set": "format__sound_account_volume"
    ,"sound_device_volume_set": "format__sound_device_volume"
    ,"sound_device_report": "format__sound_device_report"
    ,"sound_bus_remove": "format__sound_bus"
    ,"sound_bus_link": "format__sound_bus_link"
    ,"sound_bus_unlink": "format__sound_bus_link"
    ,"sound_route_show": "format__sound_route_show"
    ,"file_list": "format__file_list"
    ,"file_copy": "format__file_copy"
    ,"file_open": "format__file_open"
    ,"file_share": "format__file_share"
    ,"file_unshare": "format__file_unshare"
  }
}
