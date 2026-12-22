# Account-Tree

Light containers made of Linux accounts.

Account-Tree divides a person's work among Linux accounts arranged in a tree. A web browser runs in one account, email in another, each development project in its own, and none of them can read another's files. The separation is the kernel's ordinary separation between accounts: each account has its own uid, its own home, its own processes and its own sound system. There is no virtual machine, no image and no second copy of the operating system. A program installed on the system runs in any account, and an account costs a home directory and an entry in `/etc/passwd`.

What Account-Tree adds to plain Linux accounts is the structure and the tools to live with many of them: accounts made and removed without the administrator, entered without a password, files moved between them safely, sound routed between them under the person's control, and the whole set carried on a drive from one machine to another.

![The initial window of the login account Thomas, and its account window, with a row for each account below it](document/screenshot_window_Thomas.png)


## The account tree

Every account has one parent, and root is at the top. Root already administers every account in Linux, so the tree describes what is already so and fits Linux without changing its shape.

1. **login account**: a child of root, one for each person who logs in, entered through the system's login screen, console or ssh as usual.
2. **child account**: an account below another. It has no password. It is entered only from its parent, through Account-Tree.
3. **leaf account**: an account with nothing below it.

An account's name is its parent's name, a middle dot `·`, and its own short name. `Thomas·Internet` is a child of the login account `Thomas`, and `Thomas·zone·Taiwan` is a grandchild. The middle dot was chosen because it is legal in Linux account names, visually clean, and used by nothing else: the colon would corrupt `/etc/passwd`, and hyphens and underscores already appear in ordinary account names, where they would collide. Making such an account takes `useradd --badname`, which Account-Tree does for you.

On the command line an account is named relative to the account you are working under, as a path is named relative to the current directory. Working under `Thomas`, `Internet` means `Thomas·Internet`. A leading `·` names an account from root, so `·Thomas` is the login account Thomas. `.` names the current account and `..` its parent.

Two words are kept apart throughout the project. A **person** is the agent at the keyboard, human or AI; an **account** is the Linux account. One person uses many accounts, and Linux's word *user* blurs the two, so Account-Tree does not use it. A process runs *under* an account.


## What a parent account does

A parent administers the accounts below it, with no `sudo` and no administrator:

1. **Make, rename and remove child accounts.** `Account-Tree account make child Internet`, `account rename` and `account deallocate`, or the buttons `make child`, `rename` and `deallocate` on an account's row in the account window. A rename takes the accounts below along, and keeps files, shares, sound settings and passwords, on every machine the storage is plugged into. Up to 100 accounts can be below an account unless the administrator sets another limit.
2. **Enter a child.** `Account-Tree enter Internet` starts a login shell under `Thomas·Internet` in the same terminal. Every program started from it runs under the child and opens its windows on your display. The `enter` button on the account's row does the same in a new terminal.
3. **Move files between accounts.** The files window, or `Account-Tree file copy`, `file move`, `file rename`, `file directory make` and `file delete`. A transfer is made by [Eanpi](https://github.com/Thomas-Walker-Lynch/Eanpi), the file system that serves every home, as at one instant: whatever a program does to the files being moved, or to the destination directory, waits until the transfer is over and then finds the result. A transfer is refused, with nothing changed, when a program holds one of the files open, and the refusal names the file and the program holding it. Each side is checked with its own account's rights, so a transfer can do nothing the two accounts could not do themselves, and what is placed belongs to the account receiving it. Conflicts are refused unless you choose replace, rename or merge.
4. **Open a child's file** with the program the desktop gives its kind, started under the child. A PDF a browser account downloaded is opened by a viewer running under that account, so a crafted file cannot reach the parent's files.
5. **Share** an account's files with other accounts of the tree, through the first account's own group, kept on the storage so the share holds on every machine.
6. **Route sound** between accounts with a patch panel; see Sound below.

Each account has its own window, which runs under that account and acts with that account's authority. The first window has three buttons, `account`, `file` and `sound`; `account` lists the account and every account below it, each with a button for everything that can be done to it, and `window` there opens that account's own window, running under it. So what a window offers is exactly what its account can do, however many windows are on one desktop.


## How a request is decided

Making an account, entering one, or moving files takes root's rights. Account-Tree does not run a daemon and does not give anyone `sudo`. Instead each such action is a **request**: the person's program writes a short journal in a request language and hands it to the **request gate**, a small setuid-root program. The gate learns from the kernel which account is asking, then a guard checks the request against Account-Tree's records (is the target below the asking account? is the name well formed?) and only then does an interpreter carry it out. A refusal says why. The gate, guard and interpreter come from [Man-In-Grey](https://github.com/Thomas-Walker-Lynch/Man-In-Grey), a companion project for guarded system changes, in which each application defines its own request language and its own guard.

The records are SQLite databases:

1. The **storage database** lives on each storage device, in `home/Account-Tree/database.sqlite3` below the device's root, beside `account-data`, which holds the homes of the accounts kept there. It is the authority for those accounts, their tree, their shares and their sound settings.
2. The **system database**, `/var/lib/Account-Tree/system.sqlite3`, is the machine's own record: which storage accounts are the same accounts as system accounts here, and with which system uids.

A storage account carries a uid of its own database's, and each machine gives it a system uid of its own and serves its home at `/home/<name>` through Eanpi, which translates one to the other. So an account keeps its name, and its files keep their owners, on every machine its storage is plugged into, whatever uids that machine has in use.


## Sound

Each account runs its own PipeWire under its own `systemd --user`. No sound socket is shared between accounts, deliberately, since a shared socket would be a channel between them. The login account's PipeWire, the **hub**, holds the sound devices and a set of **buses** the person makes. Each bus has a gather end, which adds up what is connected to it, and a broadcast end, which sends that sum to whatever is connected to it.

The patch panel connects accounts and devices to bus ends. Its rows are accounts and devices, its columns buses; the green grant column lets a parent decide whether sound reaches a child at all, and the blue boxes connect a row to a bus. A device without the grant is muted at the device, so a headset's mute light shows it. Clicking a row's name opens what is known of it, from the records and from PipeWire, as text to copy into a report.

![The patch panel: Thomas and the child developer on bus 1, a microphone on bus 2](document/screenshot_patch_panel.png)

Every account has a **gasket**: two nodes of its own PipeWire that never change, the default output every program plays into and the default input every program records from. Everything the patch panel changes lies behind the gasket, so a program never sees its stream disappear when a connection changes, a bus is deleted or a child account is restarted. That is what makes the routing stable where hand-made PipeWire patches tend to get lost.

Each connection has a level: an **input weight** on what a signal consumer hears and a **broadcast strength** on what a signal producer gives. Read as a neural network, the matrices are its connections, the input weights its weights, and the broadcast strengths the strengths of its neurons.

Each account's sound router checks every five seconds that what PipeWire is doing matches the patch panel, repairs a difference, and reports. It also warns of what it cannot repair, such as a microphone giving only exact zeros, the mark of a headset muted by its own button, which no program can see, and notes what is in effect, such as a device muted by its own row. Each line says since when it has held: the window shows conditions in effect, and the journal keeps the events. The Awareness window shows the report for every account in use. The panel speaks of *signals* rather than sound: sound is the pressure wave in the room, and a speaker, which makes sound, is a signal consumer.


## Removable storage

A person's accounts can live on an encrypted drive and go wherever the drive goes. The drive is a LUKS2 partition unlocked by a FIDO2 hardware key. Plug in the drive, touch the key, and Account-Tree unlocks it, mounts its accounts' homes and offers its login accounts on the login screen. Pull the key out and Account-Tree ends the accounts' processes, unmounts the homes, removes the system accounts it made for them, locks the drive and powers it off; once the drive's light is out it is safe to pull. The next machine does the same in reverse.

Most people will not need this. Account-Tree works the same with the accounts kept on the system's own disk.


## Requirement

1. Linux with systemd (logind, user units, `systemd-run`), FUSE (`/dev/fuse`), and `openat2`, kernel 5.6 or later.
2. Python 3 as `/usr/bin/python3`, with the `cbor2` package installed for it (the gate starts its guard and interpreter with the system Python).
3. GTK 4 and PyGObject, for the window.
4. PipeWire with WirePlumber (`pw-cli`, `pw-dump`, `pw-link`, `pw-metadata`, `wpctl`), for sound.
5. `cryptsetup`, `systemd-cryptenroll` and a FIDO2 key, for removable storage only.
6. A C compiler and make, to build the request gate.
7. [Man-In-Grey](https://github.com/Thomas-Walker-Lynch/Man-In-Grey), the companion project that provides the gate, guard and interpreter, built from its `branch_core-developer`, the branch a clone checks out.
8. [Eanpi](https://github.com/Thomas-Walker-Lynch/Eanpi), the file system that serves the homes and makes the transfers, built from its `branch_core-developer`. It needs nothing but the Python standard library.

Account-Tree is developed and used on Arch Linux with GNOME.


## Install

The project uses the Harmony skeleton: a project is worked on in roles (developer, tester, administrator, consumer), each entered with `./setup <role>`, which starts a shell with that role's tools on `PATH` (`exit` leaves it), and what the developer builds is promoted into `consumer/`, from which it is installed.

1. Clone Account-Tree, Man-In-Grey and Eanpi side by side, in one directory:
   ```
   git clone https://github.com/Thomas-Walker-Lynch/Account-Tree.git
   git clone https://github.com/Thomas-Walker-Lynch/Man-In-Grey.git
   git clone https://github.com/Thomas-Walker-Lynch/Eanpi.git
   ```
2. Build Man-In-Grey and Eanpi, and promote each:
   ```
   cd Man-In-Grey
   ./setup developer
   build "*"
   promote write
   exit
   cd ../Eanpi
   ./setup developer
   build "*"
   promote write
   exit
   ```
3. Link them into Account-Tree, which finds its dependencies through `shared/project-dependency` (the link `project` there points at the directory holding the clones):
   ```
   cd ../Account-Tree/shared/project-dependency
   ln -s project/Man-In-Grey/consumer Man-In-Grey
   ln -s project/Eanpi/consumer Eanpi
   cd ../..
   ```
4. Build Account-Tree, with its request gate, and promote it:
   ```
   ./setup developer
   build "*"
   promote write
   exit
   ```
5. Install it, under root. This copies the program into `/usr/local/lib/Account-Tree`, owned by root, with Eanpi in `/usr/local/lib/Account-Tree/Eanpi`, installs the gate setuid root, writes the systemd units and udev rule, and starts the Eanpi server, `Account-Tree_Eanpi.service`, which serves every home:
   ```
   consumer/Account_Tree/Account-Tree_install run
   ```

`Account-Tree_install` and `Account-Tree_admin` take `preview` before a command, which prints what the command would do and changes nothing: `Account-Tree_install preview run`. `Account-Tree_teardown` undoes the install. The programs are in `/usr/local/lib/Account-Tree`; put it on `PATH`, or call them by that path.


## First step

The administrator, under root, introduces the storage and the login accounts once. Here the storage is the system's own disk, `/`, and the login account a new one named `alice`:

```
Account-Tree_admin system make
Account-Tree_admin storage make /
Account-Tree_admin account make / alice make-system-account
Account-Tree_admin attach /
passwd alice
```

To bring in an account that already exists, with the person logged out, move its home into Account-Tree and adopt the system account:

```
Account-Tree_admin preview account make / alice from /home/alice
Account-Tree_admin account make / alice from /home/alice
Account-Tree_admin is-same-account system $(hostname) alice storage / alice
Account-Tree_admin attach /
```

The preview lists any file whose owner differs from the home's, or which carries an ACL, and the import refuses until those are fixed; it changes nothing until everything is in order. For sound, issue the login account the system's grant: `Account-Tree_admin sound grant issue alice`.

From then on the person, logged in as `alice`, needs no administrator:

```
Account-Tree account make child Internet
Account-Tree enter Internet            # a shell under alice·Internet
Account-Tree window .                  # the window of alice
```

`Account-Tree help` and `Account-Tree_admin help` list every command.


## Document

1. [design_Account-Tree.html](document/design_Account-Tree.html): the design of standard 5.0: accounts, storage, the databases, requests and the gate, mounts, plugging, entering, sharing and transfer, with what is built and what is not.
2. [design_audio.html](document/design_audio.html): the sound design: grants, permits, buses, the gasket, weights and strengths, the router and awareness.
3. `design_SubU.html`, `doc_1.html` and `doc_2.html`: the earlier design, from when the project was called SubU (subordinate user) and spoke of a master user and its SubUs. Kept for its history; `doc_2.html` gives the reasoning behind flat home directories.

The documents are written in RT Style, HTML that renders in a browser; GitHub shows their source. To read one, open the raw file in a browser, or clone the project and open it locally.


## State of the project

Account-Tree follows its standard 5.0. Accounts, entering, transfer, sharing, removable storage and sound are built and in daily use by its author. Since v5.0.55 every home is served by Eanpi, and since v5.0.56 transfers are made by it. `Account-Tree version` prints the version, such as `v5.0.58`, whose last number counts the changes applied. The section State of the code in each design document lists what is not built yet and what is known to be wrong. Later standards plan keys exchanged between storage and machines, deduplication, and a file system based on properties.

This is a young project with one maintainer. If you try it, an account of what happened, good or bad, is welcome as a GitHub issue.


## License

MIT; see [LICENSE](LICENSE).
