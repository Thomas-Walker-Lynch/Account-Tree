# Issue: the storage database as the authority for a login account's password

Found on Turbinia, 2026-11-22, the first time Eagle was introduced to a second system. Code references are to Account-Tree `894bdd9` (GitHub, 2026-11-19); line numbers can drift in a newer checkout.

## What happened

1. On Turbinia, a new system, `is-same-account system Turbinia Thomas storage /mnt/Eagle Thomas make-system-account` made the system account Thomas.
2. The new account had a locked password (`!` in `/etc/shadow`), although Eagle's `account_setting` held Thomas's password from IdealX.
3. `storage unplug Eagle` then saved the system account's setting onto Eagle, so the locked password replaced the good one in `account_setting`.
4. After the replug, GDM refused Thomas. `passwd Thomas` from root fixed it on Turbinia.

## Cause

Two code paths make system accounts, and they disagree:

- `SameAccount.same_account__replug` reads `setting__storage_read(storage_db ,database_uid)` and passes the setting to `sa.system_account__make`, so a re-plugged account gets the storage's password, aging, comment and shell.
- `SameAccount.same_account__map`, the `make_system_account` branch (around line 217), calls `sa.system_account__make(system_account__name ,system_uid)` with no setting, so `useradd` makes the account with a locked password.

Then `StoragePlug.setting__record`, run at unplug, writes each made account's current setting, password included, to the storage's `account_setting` through `SameAccount.setting__storage_write`, replacing what was there. One system's mistake becomes every system's.

## Design decision

Unplug does not write a password at all. The storage database is the authority for a login account's password, and the password is written to it when the password changes, not when the storage leaves. A login account has the same password on every system its storage is plugged into, so the password belongs with the storage.

This also removes a loss: a drive pulled before unplug can no longer lose a password change, since the change is already on the storage.

## Desired fix

1. **Make the system account from the storage's setting on every path.** In `same_account__map`'s `make_system_account` branch, read `setting__storage_read(storage_db ,storage_account["database_uid"])` and pass it to `sa.system_account__make`, as replug does. `system_account__make` indexes `setting["list__supplementary_group"]`, so supply `[]`; groups outside the storage are given per system by the administrator, and shares come from `account_share`. When the storage keeps no setting for the account, make it locked as now and log a warning naming the account and the command that sets its password.

2. **Unplug writes no password.** Remove the password from what `setting__record` writes. Unplug compares the system account's hash with the storage's and, when they differ, logs a warning naming the account; it writes nothing. A difference means the password was changed by a route that bypassed the change-time write (item 3), for example `usermod -p`, `chpasswd -e`, or GNOME Settings setting another account's password through accounts-daemon, which uses `usermod -p`.

3. **Write the password to the storage when it changes.**
   - A PAM hook: a line in the password stack after `pam_unix`, `password optional pam_exec.so /usr/local/lib/Account-Tree/<hook>`. `pam_exec` gives the account name in `PAM_USER`. The hook reads the new hash from `/etc/shadow` (never the plaintext; do not use `expose_authtok`), looks the account up in the system map, and when it is the same account as a storage account of an attached storage, writes the hash and the password aging to that storage's `account_setting`. It is `optional` and must never fail a password change; it logs to the system log. It is to be idempotent, since `pam_exec` can run in more than one phase of `pam_chauthtok`; check which phases on Arch. Find which file in `/etc/pam.d` the `passwd` service's password stack comes from (on Arch, `passwd` includes `system-auth`) and have `system configure` install the line there, reporting rather than overwriting a file it did not make, as it does for units.
   - An explicit command, `Account-Tree account <account> passwd`, that sets the password on the system and on the storage together. It is the documented way, and the way to repair a storage.

4. **Never replace a usable password with a locked one.** Wherever the storage's password is written, refuse to write a locked or empty hash (`!`, `*`, `!…`, empty) over a usable one, and log it.

5. **The system's own copy.** `saved__write` keeps the password in the system database's `system_account__saved` at unplug, as a fallback for a storage last unplugged before it kept settings. With the storage as the authority, decide whether to drop the password from that table. Dropping it means a system no longer keeps a copy of the hashes of every storage that visited it.

## Open question

- Comment, shell and the aging fields other than the password's own also live in `account_setting` and are written at unplug. Do they stay written at unplug, or move to change time too (`chsh` and `chfn` go through PAM, but not the password stack)? The decision above covers the password only.

## Repair of Eagle

Eagle's `account_setting` now holds `!` for every account Turbinia made. Child accounts are entered from their parent and have no use for a password, so only login accounts need repair: once the fix is in, run `Account-Tree account Thomas passwd` (or `passwd Thomas` with the PAM hook installed) on Turbinia, and the good hash is on Eagle for every system. Until then, do not plug Eagle into IdealX: its replug would take the locked password from the storage.

## Test

- First mapping on a new system, storage holding a password: the system account gets it, and GDM accepts it.
- First mapping, storage holding none: the account is locked, with a warning.
- `passwd` under the account, `passwd <account>` from root, and a change through GNOME Settings under the account each update the storage's `account_setting`.
- `usermod -p` leaves the storage unchanged, and the next unplug warns of the difference.
- Unplug writes no password; the storage's hash is unchanged after unplug.
- A locked hash is never written over a usable one.
