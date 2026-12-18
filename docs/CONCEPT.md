# How ShareSync Scheduler works

This page explains the idea behind the app, how its parts fit together on a
Synology NAS, and the rules it follows so that it never fights you. For the
full design, with verified facts about DSM, see the
[design document](superpowers/specs/2026-12-18-sharesync-scheduler-design.md).

## The problem

Synology Drive **ShareSync** keeps team folders in sync between two Synology
NAS units. You can pause and resume each ShareSync connection by hand, but DSM
has no way to:

- sync only at certain times (at night, at weekends);
- stop syncing while something else needs the network (a gaming PC, a video
  call, a backup window), and start again afterwards.

ShareSync Scheduler automates the pause button. It uses the same pause and
resume that ShareSync's own screen uses, so nothing about your connections or
data changes. The connections are only paused and resumed.

## The parts

```mermaid
flowchart LR
  subgraph Browser
    UI["ShareSync Scheduler page<br/>(DSM main menu, LAN or QuickConnect)"]
  end
  subgraph NAS["Synology NAS (DSM 7)"]
    CGI["index.cgi<br/>runs as the package user<br/>checks: DSM admin + SynoToken"]
    FILES[("settings and state<br/>config.json, state.json,<br/>events.log")]
    SVC["background service<br/>runs as root from a root-owned copy<br/>(started by a Task Scheduler boot-up task)"]
    SS["Synology Drive ShareSync<br/>Connection.pause / resume"]
    PING["ping"]
  end
  DEV["your devices<br/>(IP or hostname)"]
  UI -- "HTTPS + DSM login" --> CGI
  CGI -- "writes settings,<br/>reads state" --> FILES
  SVC -- "reads settings,<br/>writes state + log" --> FILES
  SVC -- "list / pause / resume" --> SS
  SVC --> PING --> DEV
```

- **The page** is plain HTML and JavaScript inside DSM. It opens from the main
  menu; DSM's own login protects it. Only DSM administrators can read or change
  settings.
- **The CGI** runs as the package's own unprivileged user. It checks the DSM
  login and the CSRF token (SynoToken), then reads and writes the settings
  files. It never touches ShareSync itself.
- **The background service** does the work. Every 30 seconds it reads the
  settings, pings the devices, decides per connection, and calls ShareSync's
  `pause` or `resume` when needed. After each change it reads the connection
  list again to check the change took effect, because the API reports success
  even for a connection that doesn't exist.

### Why a Task Scheduler task?

DSM 7 refuses to let a manually installed package run as root (Package Center
error 319). Pausing ShareSync and sending pings both need root. So:

1. The package installs as a normal, unprivileged package (the page, the
   settings, and the service code).
2. A **boot-up task** that you create once in Task Scheduler (user root) copies
   the service code into a **root-owned folder** and starts it from there.

   Root never runs files owned by the package user. Otherwise a bug in the web
   part could become a way to run code as root.

After an upgrade, you click **Run** on the task once; that copies the new
version over. The app shows a banner and a DSM notification until you do.

## How a decision is made

Every tick, for each ShareSync connection:

```mermaid
flowchart TD
  A{Manual override<br/>active?} -- yes --> O[do what the override says]
  A -- no --> B{Any rule depends on a device<br/>whose state is unknown?}
  B -- yes --> H[hold: change nothing]
  B -- no --> C{Every 'allow only while'<br/>rule true, and no<br/>'pause while' rule true?}
  C -- yes --> R[wanted: run]
  C -- no --> P[wanted: pause]
```

The wanted state is then **reconciled** with what ShareSync actually shows.

| ShareSync shows | Wanted | Who paused it | What the app does |
|---|---|---|---|
| running | pause | — | pauses it, and remembers it paused it ("this app") |
| paused | run | this app | resumes it |
| paused | run | you (by hand) | **nothing**: "paused by user" |
| running, but the app had paused it | pause | you resumed it by hand | **nothing** until the rules change |
| anything | anything | change less than 2 min ago | waits (no flapping) |

Pressing an **override button** is treated as your instruction to the app. At
that moment the app takes over connections you had paused by hand. It does
this once per override, so hand changes you make afterwards are respected again.

## Device presence

- A device is an IP address or hostname. The service pings it every 30 s (each
  device can have its own interval), with a 2 s timeout.
- **Debounce:** a device becomes *offline* after 3 missed replies in a row and
  *online* after 1 reply (both configurable). Until the first result it is
  *unknown*, and rules that depend on it hold.
- Ping only, by design: no ARP, DHCP or MAC tracking.

## Safety rules (anti-goals)

The app counts these as failures, even if it otherwise "works":

1. **Never resume a connection you paused by hand** (except when you press an
   override).
2. **Never flap:** debounce plus a minimum time between changes.
3. **Root does as little as possible:** list, pause and resume ShareSync
   connections, ping, and, only if you choose that fallback, stop and start the
   Synology Drive Server package.
4. **No secrets:** the app stores no passwords and logs none.
5. **Don't surprise after a reboot:** a shutdown doesn't resume anything, while
   stopping the package resumes what the app paused.

Files the service writes as root are opened in a way that refuses symlinks and
special files. A corrupt state file falls back to "every pause is the user's",
the safe default.

## Fallback: stop the whole Drive Server

If per-connection pause ever proves unreliable, *Settings → How to pause* can
switch to stopping and starting the **Synology Drive Server** package instead.
This stops Synology Drive for **every** client and the web portal, so it is off
by default and the app warns about it.

## Limits (v0.1.0)

- One NAS tested so far (DSM 7.1.1, Drive Server 3.2.2); see
  [ACCEPTANCE.md](ACCEPTANCE.md) for what was tested on real hardware.
- Switching back to monitor-only does not give back pauses the app made.
- When the boot task replaces a running service, it waits a fixed 3 seconds. A
  slow stop can cause one false "unexpected exit" notification.
