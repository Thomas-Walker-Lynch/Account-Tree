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
                    refusals, the sanity checks' warnings, and whether it
                    was done
  transfer          the request it makes of the server, and a refusal passed
                    back as not done
  file_name__problem, item__rename, directory__make, listing__read
                    renaming, making a directory, and the reach and order of a
                    listing, in a home made in a temporary directory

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
    self.list__warning = []
  def line(self ,tag ,subject ,reason=None):
    self.list__line.append((tag ,subject ,reason))
  def error(self ,subject ,reason):
    self.list__error.append((subject ,reason))
  def warning(self ,subject ,reason):
    self.list__warning.append((subject ,reason))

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

def test_result__report_many_0(io):
  """
  A transfer of a tree with thousands of links: twenty are named, one line
  counts the rest, and done is said; the gate stops an interpreter that
  writes more than 2000 lines, so naming each would lose done.
  """
  log = LogKept()
  reply = {"status": "done"
           ,"placed": [{"source": "workspace" ,"destination": "workspace" ,"replaced": True}]
           ,"dropped": [] ,"skipped": []
           ,"link": [{"path": f"workspace/build/l{i}" ,"text": f"/old/l{i}" ,"why": "absolute"} for i in range(3000)]
           ,"bit": [] ,"refusal": []}
  is__done = Transfer.result__report(reply ,Entry("alice" ,"/home/alice") ,ENTRY ,"move" ,"id-2" ,log)
  list__tag = [tag for tag ,_ ,_ in log.list__line]
  log__refused = LogKept()
  refused = {"status": "refused" ,"refusal": [{"reason": "special_file" ,"entry": f"s{i}" ,"detail": "socket"}
                                              for i in range(50)]}
  Transfer.result__report(refused ,Entry("alice" ,"/home/alice") ,ENTRY ,"move" ,"id-3" ,log__refused)
  return Quantifier.all([
    is__done is True
    ,list__tag.count("link") == Transfer.REPORT__EACH_MAX + 1
    ,log.list__line[-2][1] == "and 2980 more"
    ,list__tag[-1] == "done"
    ,len(log__refused.list__error) == Transfer.REPORT__EACH_MAX + 1
    ,log__refused.list__error[-1] == ("more" ,"30 more refusals, not each named")
    ,[tag for tag ,_ ,_ in log__refused.list__line] == ["placed nothing"]
  ])

def test_result__report_warning_0(io):
  """
  The sanity checks' warnings: in a transfer done, each names where its
  entry landed, an item's own path or one below it; in one refused, where it
  is; a warning with no detail is shown by its reason; past
  REPORT__EACH_MAX, a line counts the rest; done or not as before.
  """
  log = LogKept()
  reply = {"status": "done"
           ,"placed": [{"source": "Shihju_phone_archive" ,"destination": "workspace/Shihju/Shihju_phone_archive" ,"replaced": False}
                       ,{"source": "odd" ,"destination": "workspace/Shihju/odd" ,"replaced": False}]
           ,"dropped": [] ,"skipped": [] ,"link": [] ,"bit": [] ,"refusal": []
           ,"warning": [{"reason": "time_future" ,"entry": "Shihju_phone_archive/內部儲存空間"
                         ,"detail": "modified UTC 4453832-09-30 19:21:40, in the future"}
                        ,{"reason": "name_encoding" ,"entry": "odd" ,"detail": ""}
                        ,{"reason": "made_up" ,"entry": "Shihju_phone_archive_2" ,"detail": ""}]}
  is__done = Transfer.result__report(reply ,Entry("alice" ,"/home/alice") ,ENTRY ,"move" ,"id-4" ,log)
  log__refused = LogKept()
  refused = {"status": "refused" ,"refusal": [{"reason": "special_file" ,"entry": "s" ,"detail": "socket"}]
             ,"warning": [{"reason": "time_early" ,"entry": f"w{i}" ,"detail": "modified UTC 1970-01-01 00:00:00, before 1980"}
                          for i in range(25)]}
  is__done__refused = Transfer.result__report(refused ,Entry("alice" ,"/home/alice") ,ENTRY ,"move" ,"id-5" ,log__refused)
  return Quantifier.all([
    is__done is True
    ,log.list__warning == [
      ("alice·Internet:workspace/Shihju/Shihju_phone_archive/內部儲存空間" ,"modified UTC 4453832-09-30 19:21:40, in the future")
      ,("alice·Internet:workspace/Shihju/odd" ,"its name is not UTF-8")
      # not below any placement: named where it was, by the reason as the server gave it
      ,("alice:Shihju_phone_archive_2" ,"made_up")
    ]
    ,log.list__line[-1][0] == "done"
    ,is__done__refused is False
    ,log__refused.list__warning[0] == ("alice:w0" ,"modified UTC 1970-01-01 00:00:00, before 1980")
    ,len(log__refused.list__warning) == Transfer.REPORT__EACH_MAX + 1
    ,log__refused.list__warning[-1] == ("and 5 more" ,"warnings, not each named")
    ,[tag for tag ,_ ,_ in log__refused.list__line] == ["placed nothing"]
  ])

def test_path__placed_0(io):
  "Where a source path landed: an item, a path below it, and a name that only begins like an item."
  list__placed = [{"source": "a" ,"destination": "to/a"} ,{"source": "b/c" ,"destination": "to/c"}]
  return Quantifier.all([
    Transfer.path__placed("a" ,list__placed) == "to/a"
    ,Transfer.path__placed("a/x/y" ,list__placed) == "to/a/x/y"
    ,Transfer.path__placed("b/c/d" ,list__placed) == "to/c/d"
    ,Transfer.path__placed("ab" ,list__placed) is None
  ])

def test_file_name__problem_0(io):
  "the names a rename takes: one component, not . or .., no control character, at most 255 bytes"
  return Quantifier.all([
    Transfer.file_name__problem("report (1).txt") is None
    ,Transfer.file_name__problem(".bashrc") is None
    ,Transfer.file_name__problem("名前.txt") is None
    ,Transfer.file_name__problem("") is not None
    ,Transfer.file_name__problem(".") is not None
    ,Transfer.file_name__problem("..") is not None
    ,Transfer.file_name__problem("a/b") is not None
    ,Transfer.file_name__problem("a\nb") is not None
    ,Transfer.file_name__problem("x" * 256) is not None
    ,Transfer.file_name__problem("名" * 86) is not None   # 258 bytes in UTF-8
  ])

def test_item__rename_0(io):
  """
  item__rename in a home made in a temporary directory, run here rather than
  under an account: a rename, a name taken, an item not there, and an item
  whose directory, through a link, is outside the home.
  """
  import tempfile
  with tempfile.TemporaryDirectory() as dirpa:
    home = os.path.join(dirpa ,"home")
    outside = os.path.join(dirpa ,"outside")
    os.mkdir(home); os.mkdir(outside)
    for name in ("a.txt" ,"taken.txt"):
      open(os.path.join(home ,name) ,"w").close()
    open(os.path.join(outside ,"o.txt") ,"w").close()
    os.symlink(outside ,os.path.join(home ,"out"))
    def refused(*argument):
      try:
        Transfer.item__rename(*argument)
      except Transfer.TransferError as error:
        return str(error)
      return None
    renamed = Transfer.item__rename(os.path.join(home ,"a.txt") ,"b.txt" ,home)
    taken = refused(os.path.join(home ,"b.txt") ,"taken.txt" ,home)
    missing = refused(os.path.join(home ,"missing.txt") ,"z" ,home)
    escaped = refused(os.path.join(home ,"out" ,"o.txt") ,"p.txt" ,home)
    return Quantifier.all([
      renamed == os.path.join(os.path.realpath(home) ,"b.txt")
      ,sorted(os.listdir(home)) == ["b.txt" ,"out" ,"taken.txt"]
      ,taken is not None and "taken" in taken
      ,missing is not None and "not there" in missing
      ,escaped is not None and "not in the home" in escaped
      ,os.listdir(outside) == ["o.txt"]
    ])

def test_directory__make_0(io):
  """
  directory__make in a home made in a temporary directory, run here rather
  than under an account: a directory made with the bits of the one it is
  in, whatever the umask; a name taken; a parent not there; and a parent
  outside the home through a link.
  """
  import tempfile
  with tempfile.TemporaryDirectory() as dirpa:
    home = os.path.join(dirpa ,"home")
    outside = os.path.join(dirpa ,"outside")
    os.mkdir(home ,0o750); os.chmod(home ,0o750); os.mkdir(outside)
    os.symlink(outside ,os.path.join(home ,"out"))
    def refused(*argument):
      try:
        Transfer.directory__make(*argument)
      except Transfer.TransferError as error:
        return str(error)
      return None
    umask = os.umask(0o077)
    try:
      made = Transfer.directory__make(os.path.join(home ,"2026 move") ,home)
    finally:
      os.umask(umask)
    mode = os.stat(made).st_mode & 0o777
    taken = refused(os.path.join(home ,"2026 move") ,home)
    missing = refused(os.path.join(home ,"nothere" ,"x") ,home)
    escaped = refused(os.path.join(home ,"out" ,"x") ,home)
    return Quantifier.all([
      made == os.path.join(os.path.realpath(home) ,"2026 move")
      ,mode == 0o750
      ,taken is not None and "taken" in taken
      ,missing is not None and "not there" in missing
      ,escaped is not None and "not in the home" in escaped
      ,os.listdir(outside) == []
    ])

def test_listing__read_0(io):
  """
  listing__read of a directory made here: library order, punctuation, then
  digits, then letters, a capital before its small letter; and every entry
  this process owns within reach.
  """
  import tempfile
  with tempfile.TemporaryDirectory() as dirpa:
    for name in ("banana" ,"Apple" ,"apple" ,"_draft" ,"-x" ,"2026 move" ,"a·b"):
      open(os.path.join(dirpa ,name) ,"w").close()
    os.chmod(os.path.join(dirpa ,"banana") ,0)
    os.symlink("nowhere" ,os.path.join(dirpa ,"link"))
    list__entry = Transfer.listing__read(dirpa)
  return Quantifier.all([
    [e["name"] for e in list__entry] == ["-x" ,"_draft" ,"2026 move" ,"a·b" ,"Apple" ,"apple" ,"banana" ,"link"]
    ,all(e["is__reach"] for e in list__entry)
  ])

def test_result__report_refused_0(io):
  log = LogKept()
  reply = {"status": "refused" ,"placed": [] ,"dropped": [] ,"skipped": [] ,"link": [] ,"bit": []
           ,"refusal": [{"reason": "attached" ,"entry": "workspace/a"
                         ,"detail": "by nautilus, pid 7, under alice (uid 2002), through /home/alice"}
                        ,{"reason": "made_up" ,"entry": "" ,"detail": ""}
                        ,{"reason": "permission" ,"entry": "workspace/b" ,"detail": "no write permission"}]}
  is__done = Transfer.result__report(reply ,Entry("alice" ,"/home/alice") ,ENTRY ,"move" ,"id-2" ,log)
  return Quantifier.all([
    is__done is False
    # a detail saying by whom continues the reason
    ,log.list__error[0] == ("attached" ,"workspace/a: held open by nautilus, pid 7, under alice (uid 2002), through /home/alice")
    # a reason the report does not know is shown as the server named it
    ,log.list__error[1] == ("made_up" ,".: made_up")
    # any other detail follows a semicolon
    ,log.list__error[2] == ("permission" ,"workspace/b: the account could not do this itself; no write permission")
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
