<p align="center">
  <img src="docs/images/banner.svg" alt="CashPilotClub add-ons for Home Assistant" width="100%">
</p>

<h1 align="center">CashPilotClub add-ons for Home Assistant</h1>

<p align="center">
  <a href="https://github.com/GeiserX/cashpilotclub-ha-addons/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/GeiserX/cashpilotclub-ha-addons/ci.yml?style=flat-square&label=CI" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/GeiserX/cashpilotclub-ha-addons?style=flat-square" alt="License"></a>
</p>

CashPilotClub add-ons for Home Assistant: run the [CashPilotClub](https://github.com/GeiserX/CashPilot) dashboard, and the earners it manages, on a Home Assistant OS machine with no separate Docker host. The dashboard opens inside Home Assistant, and the add-on keeps CashPilotClub's rule that its worker never holds the raw Docker socket.

Its companion is the [cashpilot-ha](https://github.com/GeiserX/cashpilot-ha) integration (in HACS). The add-on runs the CashPilotClub server on Home Assistant OS, and the integration shows that server's earnings and service health in Home Assistant as sensors you can put on dashboards and use in automations. Install both to get the full set.

## Features

- **CashPilotClub**: the dashboard, a worker and the sockguard socket proxy in one add-on. The worker deploys earners on this machine through the proxy, never the raw socket.
- **CashPilotClub Dashboard**: the dashboard alone, with no Docker access, for workers on other machines.
- The dashboard opens through Home Assistant's ingress (**Open Web UI**, or a sidebar entry you turn on), behind Home Assistant's login.
- Earners are fenced off your home network, Home Assistant, Supervisor and the other add-ons by default. One exception is legacy mode: the worker finds earners on Docker's default bridge (for example after `isolation` was `off`) and no sign that isolation was on here before. It then keeps those earners, and new ones, unfenced until you select **Turn on isolation** on the dashboard's **Fleet** page. If isolation was on here before, new earners are fenced, and **Move them** on the same page moves the running earners still outside the fence ([Options](cashpilotclub/DOCS.md#options)). The fence has limits: for a short time after a reboot (15 to 30 seconds on test machines), an earner that restarts by itself can reach services on the host itself, such as Home Assistant's web interface. The add-on's documentation lists every limit under [What does not hold](cashpilotclub/DOCS.md#lan-isolation-on-home-assistant-os).
- Each process runs as its own user with no capabilities and a seccomp filter. The proxy refuses privileged containers, host folders and every container the worker did not create.
- Built on your machine from CashPilotClub's published images, pinned by version and digest.
- amd64 and aarch64 (Raspberry Pi 4 and 5, Home Assistant Green and Yellow, most mini PCs).

## Quick start

[![Open your Home Assistant instance and show the add add-on repository dialog with this repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FGeiserX%2Fcashpilotclub-ha-addons)

Or add it by hand: **Settings** > **Add-ons** > **Add-on store** > the menu > **Repositories**, and paste:

```text
https://github.com/GeiserX/cashpilotclub-ha-addons
```

Install **CashPilotClub**, start it, and select **Open Web UI** on its **Info** tab. To get a **CashPilotClub** entry in the sidebar, turn on **Show in sidebar** on the same tab. The one-time setup token for the first account is in the add-on's **Log** tab. Before you let it run earners, read its **Documentation** tab: it needs Protection mode off, and the tab says what that grants.

## Documentation

- [CashPilotClub add-on](cashpilotclub/DOCS.md): install, Protection mode, LAN isolation on Home Assistant OS, backups, uninstall
- [CashPilotClub Dashboard add-on](cashpilotclub_dashboard/DOCS.md): the dashboard alone, for workers on other machines
- [CashPilotClub documentation](https://geiserx.github.io/CashPilot/): services, payouts, the fleet, security defaults

## Related projects

[CashPilotClub](https://github.com/GeiserX/CashPilot), [cashpilot-ha](https://github.com/GeiserX/cashpilot-ha) (the Home Assistant integration: sensors and service controls for any CashPilotClub dashboard), [CashPilot-Desktop](https://github.com/GeiserX/CashPilot-Desktop), [CashPilot-android](https://github.com/GeiserX/CashPilot-android).

## Useful tools & discounts

If you run CashPilotClub on a Home Assistant box, these tools and discounts pair well with it:

- **[Seeed Studio](https://www.seeedstudio.com/?ref=z9chjIn)**: Home Assistant Green, reComputer mini PCs and single-board computers to run Home Assistant and the add-on at home.
- **[FreshMiners](https://freshminers.com/?ref=35)**: network devices and homelab hardware shipped from the EU.
- **[CoinTracking](https://cointracking.info?ref=G962413)**: **10% off** paid plans; tax reports and portfolio tracking for the crypto your earners pay out.
- **[CoinLedger](https://coinledger.io?fpr=yzipn7)**: **10% off** with the coupon `CRYPTOTAX10`; crypto tax reports.
- **[Better Stack](https://betterstack.com/?ref=b-kcns)**: uptime monitoring and status pages, to know when the box goes offline.
- More tools and discounts across GeiserX projects: **[geiserx.github.io/referrals](https://geiserx.github.io/referrals/)**.

<sub>Some links above may be affiliate links — if you use them, the author may earn a small commission at no extra cost to you, which helps keep this project maintained. Direct support: [GitHub Sponsors](https://github.com/sponsors/geiserx) · [Buy Me a Coffee](https://www.buymeacoffee.com/geiser).</sub>

## License

[MIT](LICENSE). The add-ons run CashPilotClub, which is [GPL-3.0](https://github.com/GeiserX/CashPilot/blob/main/LICENSE), and sockguard, which is MIT; this repository holds only the add-on files.
