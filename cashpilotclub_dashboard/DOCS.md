# CashPilotClub Dashboard

## What it runs

This add-on runs CashPilotClub's dashboard alone. It does not ask for Docker access, so it runs no earners
on this machine. Protection mode stays on, and Supervisor does not lower its security rating for Docker
access.

Earners run on other machines, each with a CashPilotClub worker that pairs with this dashboard. To run
earners on this machine too, use the **CashPilotClub** add-on from the same repository instead.

## Install

1. In Home Assistant, go to **Settings > Add-ons > Add-on store**.
2. Open the menu at the top right, select **Repositories**, and add
   `https://github.com/GeiserX/cashpilotclub-ha-addons`.
3. Find **CashPilotClub Dashboard** in the store, select **Install**, then start it.

## First run

1. On the add-on's **Info** tab, select **Open Web UI**. To get a **CashPilotClub** entry in the
   sidebar, turn on **Show in sidebar** on the same tab.
2. The welcome page asks for a one-time setup token. The token is in the add-on's **Log** tab, in the
   message that contains `FIRST-RUN SETUP:` (a timestamp comes before it). Copy only the token right after
   `one-time setup token to create the owner account:`: 32 letters, digits, `-` and `_`, up to the first
   space. The text in brackets after it is not part of the token. The welcome page says to run
   `docker logs cashpilot-ui` and to look for a line that begins "Setup token to create the owner
   account". On Home Assistant, the **Log** tab replaces that command, and in this add-on's CashPilotClub
   version the message reads as described above.
3. Paste the token on the **Owner account** step, with a username and a password, to create the first
   (owner) account. The token works once and is gone after that.

You log in twice: first to Home Assistant, then to CashPilotClub. CashPilotClub keeps its own accounts.

## Pair workers on other machines

Workers on other machines cannot use Home Assistant's ingress. Open port 8080 on the add-on's
**Configuration** tab, then pair each worker with this machine's address and that port. The dashboard's
Fleet page shows the steps. **Open Web UI** and the sidebar do not need the port.

## Backups

Home Assistant backups include the add-on's `/data` folder: the dashboard's database and keys. A backup
stops the add-on for a few seconds (a cold backup), so the database is consistent.

Backups do not include the earners' Docker volumes on the worker machines. For the node identities and
wallets in them, use CashPilotClub's [encrypted state export](https://geiserx.github.io/CashPilot/backup/):
**Download backup** under **Back these up** on the dashboard's **Payouts** page. It exports only the state
the catalog marks as irreplaceable, up to 64 MB per service.

Home Assistant restores the files as root. When the dashboard starts, it gives them back to its own user
before it drops root, so a restored database stays writable.

## Security

The dashboard runs as its own user, not as root, and has no Docker access.

Home Assistant gives every add-on a token for the Supervisor API, and CashPilotClub does not use it. This
add-on asks for no API access, so the token cannot reach Home Assistant itself or any other add-on. It can
still do what every add-on may do:

- manage this add-on: read and change its settings (its host port too), read its logs, restart, stop or
  uninstall it;
- read general facts about the system: host name, machine ID and the versions of Home Assistant, its OS
  and Supervisor;
- list the services that add-ons offer.

So code that took over the dashboard could open its port 8080 on your network. That is no more than the
add-on's **Configuration** tab allows.
