#!/usr/bin/env -S python3 -B
# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Transfer_0

Smoke tests of Transfer.py, Account-Tree's side of a group transfer, which
Eanpi's server makes. They need no server, no mount and no privilege: the
call to the server is given through transfer's test argument, transfer__ask,
and the report is read from a log that keeps its lines. What the server
does, holds, checks, copies and records, is Eanpi's, and Eanpi's own tests
test it on real mounts.

  path__in_home     a path given for an account, as a path from its home,
                    which is the root of its Eanpi mount; outside it refused
  id__new           a transfer id the server accepts
  result__report    the server's reply reported: placed, links, bits,
                    refusals, and whether it was done
  transfer          the request it makes of the server, and a refusal passed
                    back as not done

Run from the tester role: Transfer_0.py run.
"""

import sys ,os ,re ,collections

sys.path.insert(0 ,os.path.join(os.environ.get("REPO_HOME" ,os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"../../.."))
                                ,"consumer" ,"Account_Tree"))

import Mosaic
from Mosaic import Quantifier
import Transfer

Entry = collections.namedtuple("Entry" ,["pw_name" ,"pw_dir"])
ENTRY = Entry("alice·Internet" ,"/home/alice·Internet")

class LogKept:
  "a log that keeps its lines, as the interpreter's log is given them"
  def __init__(self):
    self.list__line = []
    self.list__error = []
  def line(self ,tag ,subject ,reason=None):
    self.list__line.append((tag ,subject ,reason))
  def error(self ,subject ,reason):
    self.list__error.append((subject ,reason))

def is__refused(function ,*argument):
  try:
    function(*argument)
  except Transfer.TransferError:
    return True
  return False

def test_path__in_home_0(io):
  return Quantifier.all([
    Transfer.path__in_home(ENTRY ,"") == ""
    ,Transfer.path__in_home(ENTRY ,"workspace/a.txt") == "workspace/a.txt"
    ,Transfer.path__in_home(ENTRY ,"/home/alice·Internet/workspace") == "workspace"
    ,Transfer.path__in_home(ENTRY ,"/home/alice·Internet") == ""
    ,Transfer.path__in_home(ENTRY ,"workspace/../workspace/b") == "workspace/b"
    ,is__refused(Transfer.path__in_home ,ENTRY ,"/etc/passwd")
    ,is__refused(Transfer.path__in_home ,ENTRY ,"../alice")
    ,is__refused(Transfer.path__in_home ,ENTRY ,"/home/alice·Internet-other/x")
  ])

def test_id__new_0(io):
  # the server takes letters, digits, '.', '_' and '-'
  list__id = [Transfer.id__new() for _ in range(20)]
  return Quantifier.all([re.fullmatch(r"[A-Za-z0-9._-]+" ,i) is not None for i in list__id]
                        + [len(set(list__id)) == len(list__id)])

def test_result__report_done_0(io):
  log = LogKept()
  reply = {"status": "done"
           ,"placed": [{"source": "workspace/a" ,"destination": "workspace/a" ,"replaced": False}
                       ,{"source": "workspace/b" ,"destination": "workspace/b" ,"replaced": True}]
           ,"dropped": [] ,"skipped": []
           ,"link": [{"path": "workspace/a/out" ,"text": "/etc/passwd" ,"why": "absolute"}]
           ,"bit": [{"path": "workspace/a/run" ,"bit": "setuid"}] ,"refusal": []}
  is__done = Transfer.result__report(reply ,Entry("alice" ,"/home/alice") ,ENTRY ,"copy" ,"id-1" ,log)
  list__tag = [tag for tag ,_ ,_ in log.list__line]
  return Quantifier.all([
    is__done is True
    ,list__tag == ["placed" ,"replaced" ,"link" ,"cleared" ,"done"]
    ,log.list__line[0][1] == "alice·Internet:workspace/a"
    ,log.list__line[0][2] == "from alice:workspace/a"
    ,not log.list__error
  ])

def test_result__report_refused_0(io):
  log = LogKept()
  reply = {"status": "refused" ,"placed": [] ,"dropped": [] ,"skipped": [] ,"link": [] ,"bit": []
           ,"refusal": [{"reason": "attached" ,"entry": "workspace/a" ,"detail": "open by thread 7, uid 2002"}
                        ,{"reason": "made_up" ,"entry": "" ,"detail": ""}]}
  is__done = Transfer.result__report(reply ,Entry("alice" ,"/home/alice") ,ENTRY ,"move" ,"id-2" ,log)
  return Quantifier.all([
    is__done is False
    ,log.list__error[0] == ("attached" ,"workspace/a: held open by a process; open by thread 7, uid 2002")
    # a reason the report does not know is shown as the server named it
    ,log.list__error[1] == ("made_up" ,".: made_up")
    ,[tag for tag ,_ ,_ in log.list__line] == ["placed nothing"]
  ])

def test_transfer_0(io):
  "the request made of the server, through the test argument; refused, so no notice is given"
  asked = []
  def transfer__ask(id ,operation ,source ,list__item ,destination ,path__destination ,collision ,merge):
    asked.append((operation ,source ,list__item ,destination ,path__destination ,collision ,merge))
    return {"status": "refused" ,"refusal": [{"reason": "collision" ,"entry": "x" ,"detail": ""}]}
  log = LogKept()
  home = os.path.expanduser("~root")
  is__done = Transfer.transfer("root" ,"root" ,["a" ,home + "/b/c"] ,"root" ,"d"
                               ,{"exist": "merge" ,"merge": "update" ,"is__move": True} ,log ,transfer__ask=transfer__ask)
  return Quantifier.all([
    is__done is False
    ,asked == [("move" ,home ,["a" ,"b/c"] ,home ,"d" ,"merge" ,"update")]
    ,is__refused(Transfer.transfer ,"root" ,"root" ,[""] ,"root" ,"d" ,Transfer.OPTION__DEFAULT ,log ,transfer__ask)
  ])

if __name__ == "__main__":
  sys.exit(Mosaic.Testbench.CLI(sys.modules[__name__]))
