# CashPilotClub

## What it runs

This add-on runs three CashPilotClub processes in one container. Each runs as its own user:

- the dashboard (user 1000), which you open from Home Assistant through ingress;
- the worker (user 1001), which starts and stops earners;
- sockguard (user 65532), a socket proxy that filters what the worker asks Docker to do.

Earners do not run inside the add-on. The worker starts each earner as a separate container on the host's
Docker, next to Home Assistant's own containers.

## Install

1. In Home Assistant, go to **Settings > Add-ons > Add-on store**.
2. Open the menu at the top right, select **Repositories**, and add
   `https://github.com/GeiserX/cashpilotclub-ha-addons`.
3. Find **CashPilotClub** in the store and select **Install**. Home Assistant builds the add-on on this
   machine. The first build takes a few minutes.
4. Start the add-on.

Protection mode is on after install. With Protection mode on, the add-on runs the dashboard alone. You can
use the dashboard and pair workers from other machines. To run earners on this machine, read the next
section first.

## Protection mode

To start earners on this machine, the add-on needs Docker access. Home Assistant gives it only when you turn
**Protection mode** off on the add-on's **Info** tab. After you change the toggle, restart the add-on.
Home Assistant does not restart it for you.

What turning Protection mode off grants:

- The add-on's container gets the host's full Docker API socket. Docker access is root access to the host.
- Whoever controls the add-on's root launcher or the socket proxy controls the host, Home Assistant
  included.
- Supervisor also runs every add-on with seccomp unconfined, so Docker's system call filter does not apply
  to the add-on.

What the add-on does to contain it:

- Only the proxy's user can open the Docker socket. At start, the launcher checks the socket's owner, group
  and mode. If the worker or the dashboard could open the socket directly, the launcher does not use it.
  The dashboard then runs alone, and the log says why. The add-on never changes the socket.
- The worker and the dashboard run as other users. They have no capabilities, run with no_new_privs and
  load a seccomp filter, so they cannot become root again.
- The worker reaches Docker only through the proxy. The proxy refuses privileged containers and folders
  from the host. It also refuses every container the worker did not create. This includes Home Assistant's
  own containers and this add-on's container.

Because the add-on asks for Docker access, Supervisor rates its security 1, the lowest rating. While
Protection mode is off, the add-on page shows a "Protection mode disabled" warning.

Turning Protection mode back on stops the worker, not the earners. Earners on this machine keep running,
and nothing can stop, update or remove them from the dashboard. After the next reboot:

- Docker starts most earners again by itself. Mysterium, and copies of a service that run behind a proxy,
  do not restart by themselves, so they stay stopped.
- Nothing puts the fence back. Earners on the fenced network that Docker restarts lose their internet
  connection, but they can reach services on the host itself, such as Home Assistant's web interface.
- Earners on Docker's default bridge (from `off` or legacy mode) keep their internet connection and stay
  unfenced, as before.

To stop running earners here, remove every service from this machine on the dashboard first, then turn
Protection mode back on.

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

## Options

**LAN isolation** (`isolation`) sets CashPilotClub's `CASHPILOT_ISOLATION`:

- `auto` (default): the worker decides from what it finds on this machine. It fences earners off your
  home network, Home Assistant and the host when there are no earners yet (a first install), or when
  isolation was on here before: the fenced network exists, or the worker saved a record of it in its data.
  It runs in legacy mode when it finds earners on Docker's default bridge and neither of those, for
  example after you used `off`. In legacy mode those earners, and every new one, run on the default bridge
  with no fence. The dashboard's **Fleet** page then shows **Turn on isolation**.
- `on`: always fence earners.
- `off`: earners use Docker's default bridge, with no fence.

On the **Fleet** page:

- **Turn on isolation** (legacy mode) turns the fence on and redeploys each running earner once onto the
  fenced network.
- **Move them** shows when isolation is on but some running earners are still on the default bridge. It
  redeploys them onto the fenced network.
- Only an owner account sees these buttons.
- Services with no running copies remain unchanged. Each one moves the next time you deploy it, and
  starting it as it is leaves it on the default bridge. If a service has multiple recorded copies and at
  least one is running, redeploying that service can restart its stopped copies too.

## Network

Port 8080 is closed by default. **Open Web UI** and the sidebar use Home Assistant's ingress, which needs no port. Open port
8080 on the **Configuration** tab only when workers on other machines must reach this dashboard.

## LAN isolation on Home Assistant OS

What holds. The first two points hold only for earners on the fenced network: with `isolation` on `on`,
or on `auto` outside legacy mode, and only once each earner runs there (see [Options](#options)).
Earners on Docker's default bridge (with `off`, in legacy mode, or not moved yet) have no fence.

- Earners run on their own Docker network. The fence drops their traffic to private address ranges, so they
  cannot reach your home network, Home Assistant, Supervisor or other add-ons.
- The fence also drops traffic to your home's own public IP. Most home routers send a connection to that
  address straight back into the home network (NAT loopback). The worker learns the address by looking it
  up. After a reboot, if that first lookup fails, there is no such drop until a later lookup succeeds. The
  worker remembers a failed lookup for five minutes, then tries again at its next heartbeat (one each
  minute). In the Docker Compose install, `CASHPILOT_EGRESS_IP` closes this
  gap on a static IP. The add-on has no option for it: `isolation` is its only option.
- Earners run with no-new-privileges and only the capabilities their catalog entry names (for example
  NET_ADMIN for Mysterium, NET_RAW for Bitping), as in the Docker Compose install. Custom services get
  none. Some catalog images are pinned by digest; most follow the image's default tag.
- The proxy lets a container ask for one device only: `/dev/net/tun`. USB serial ports, where your Zigbee
  or Z-Wave radio usually sits, and GPUs stay out of reach, so earners that need a GNSS receiver or a GPU
  cannot run here.
- The worker never holds the raw Docker socket.
- The worker and the dashboard never get Home Assistant's Supervisor token: the add-on starts each with a
  short list of settings, and the token is not on it.

To test the fence on this machine, select **Check isolation** for this machine's worker on the dashboard's
**Fleet** page. It tries, from an earner's place, the addresses the host itself can reach, and reports
which ones answered. CashPilotClub's
[isolation page](https://geiserx.github.io/CashPilot/isolation/#check-it-from-the-dashboard) says how to
read the result. The button shows only to an owner account, and only while this machine's worker is
online and reaches Docker through the proxy: a worker without Docker access does not offer the check. The
worker runs only with Protection mode off.

What does not hold, or is weaker than in the Docker Compose install:

- After a reboot, earners that Docker restarts by itself start before the add-on. Until the worker puts the
  fence back, such an earner can reach services on the host itself, such as Home Assistant's web interface
  (port 80 or 8123) and other add-ons' open ports. On test machines this took 15 to 30 seconds after Docker
  started. In that time the earner reached neither the internet nor other machines on the network.
- The proxy lets the worker start a container on the host's network with NET_ADMIN, because the fence
  helper needs that. No earner gets it: the worker allows it only to a catalog entry that declares it,
  and none does. But a worker that was taken over could use it to change the host's firewall.
- The proxy shares the add-on's network namespace. In the Docker Compose install it has no network. It
  listens only on a Unix socket.
- The worker and the raw socket share one container. Users keep them apart, not a mount namespace. A kernel
  bug in a system call the filter allows could let the worker reach the socket.
- gVisor and Secure VM are not available on Home Assistant OS. The dashboard shows them as unavailable.
- Earners that need a folder from the host, such as Storj, cannot run here. The proxy allows no bind
  mounts.

## "Unsupported software detected"

Home Assistant marks the system as unsupported while a container that Supervisor does not manage is
running. Every earner is such a container. So while earners run, Home Assistant shows "Unsupported software
detected". This does not stop updates or backups. The notice goes away at Supervisor's next check after you
remove the earners.

`ha supervisor repair` cleans up Docker on the whole machine, not only what CashPilotClub left. It
removes every stopped container, every image no container uses, every network no container uses,
every anonymous volume no container uses, and the build cache. That includes stopped earners and the
fenced network, but also things that have nothing to do with CashPilotClub, such as the image of an add-on
that is installed but not running. Volumes a container still uses, and named volumes, stay. Running it is optional: use it only if you accept that cleanup. Type it
in the **Terminal & SSH** add-on. That is enough, and you need no access to the machine itself. The
`ha >` prompt on the machine's own console also takes it; [the host
shell](#the-host-shell) says how to reach that console.

## Backups

Home Assistant backups include the add-on's `/data` folder: the dashboard's database and keys. A backup
stops the add-on for a few seconds (a cold backup), so the database is consistent.

Backups do not include the earners' Docker volumes. For the node identities and wallets in them, use
CashPilotClub's [encrypted state export](https://geiserx.github.io/CashPilot/backup/): **Download backup**
under **Back these up** on the dashboard's **Payouts** page. It exports only the state the catalog marks as
irreplaceable, up to 64 MB per service. Other volume data is not backed up.

Home Assistant restores the files as root. When the add-on starts, its launcher gives them back to the
dashboard's and the worker's own users before it starts them, so a restored database stays writable.

## Updates

Supervisor updates the add-on. The dashboard's own update button is off (`CASHPILOT_UPGRADE_MODE=announce`).
The dashboard can tell you about a new release, but it does not update itself.

## Uninstall

Uninstalling the add-on removes only its own container. The earners keep running and earning. Their data,
the fenced network and its firewall table stay on the machine, and Home Assistant keeps reporting
unsupported software. The worker cannot tell an uninstall from an update or a reboot, so it does not remove
earners when it stops.

To remove everything, follow these steps in order. Only the worker can remove earners, so do steps 1 and 2
while the add-on runs with Protection mode off.

1. Decide what you keep. Deleting a service's data deletes its node identity or wallet for good: a new
   node starts from zero. Cash out each provider first, and back up the identities you keep with the
   [encrypted state export](https://geiserx.github.io/CashPilot/backup/). CashPilotClub's
   [removal page](https://geiserx.github.io/CashPilot/uninstall/#before-you-start) says what each service
   loses.
2. On the dashboard, remove every service from this machine. When it asks whether to delete the service's
   data too, say yes, unless you keep it. Deleting data that holds a node identity or a wallet needs an
   owner account and your password.
3. Uninstall the add-on on its **Info** tab.
4. Optional: run `ha supervisor repair` to remove the stopped earner containers, their images and the
   fenced network, which no container uses any more. It also removes unrelated stopped containers, unused
   images and networks, unused anonymous volumes and the build cache on the whole machine: read
   ["Unsupported software detected"](#unsupported-software-detected) first, which also says where to type
   it. If you skip this step, those leftovers stay and use disk space.
5. Restart the machine, for example with `ha host reboot` at the `ha >` prompt or in **Terminal & SSH**.
   The fence's firewall table lives only in the running system, and nothing writes it again once the
   add-on is gone.

The "Unsupported software detected" notice goes away at Supervisor's next check.

A volume you kept in step 2 stays on the machine. Removing it later is optional. If you install the add-on
again and deploy the same service, it uses that volume again. The **Terminal & SSH** add-on has no Docker
command to remove it. To remove it by hand, open [the host shell](#the-host-shell), then run
`docker volume rm` with the volume's name.

### The host shell

Home Assistant OS gives a root shell on the host in two ways. Both give full access to the machine, and
Home Assistant documents them for developers. You need one only to remove a kept volume by hand.

- **The machine's own console.** Plug a screen into the machine's HDMI port and a USB keyboard into a USB
  port. Home Assistant Green has an HDMI port for this. A virtual machine shows the same console in its
  console window. Wait for the `ha >` prompt, then type `login`.
- **SSH on port 22222.** For a machine with no screen output, put your public SSH key in a file named
  `authorized_keys` on a USB drive labelled `CONFIG`. Plug the drive in, run `ha os import` in **Terminal &
  SSH**, then connect with `ssh root@homeassistant.local -p 22222`. Home Assistant's [debugging
  page](https://contributors.home-assistant.io/os/operating-system/debugging/) gives the full steps.

## Watchdog

Turn on the **Watchdog** toggle on the add-on's **Info** tab. The launcher starts a crashed dashboard,
worker or proxy again by itself. It stops the add-on when:

- one of them crashes five times within 10 minutes;
- the proxy does not open its socket after a start;
- the proxy fails its self-check (`sockguard verify`) three times in a row;
- the worker fails its health check for five minutes.

Only the Watchdog then starts the add-on again. The add-on's **Log** tab says which of these happened. The
Watchdog also restarts the add-on when the dashboard fails the image's health check (`/api/health`) three
times in a row.
