# Battery Cycler 1.0.0

Python 3.11+ application for three independent battery channels controlled by
the existing Arduino serial firmware. This project implements the Battery
Cycler v6 technical specification included in `SPECIFICATION.txt`.

## Before connecting equipment

**Important:** this application is not a hardware safety system. The Arduino
can continue charging or discharging autonomously if Python, USB, or the
computer fails. A software stop requires a working serial link and a valid
firmware acknowledgement. Do not rely on closure of the serial port or a
closed browser to stop a battery. No Arduino firmware is included or modified,
and there is no hardware watchdog or Python voltage cutoff.

- Verify the physical controller, battery chemistry and appropriate operating
  settings independently. The example configuration is not a recommendation
  for a particular battery.
- Verify confirmed INIT for every channel before use. Do not start a channel
  showing STOP_UNCONFIRMED. If communication fails, confirm the actual
  equipment state in person; it may still be operating.
- Use the program only in a trusted local network. HTTP is unencrypted and
  the two passwords are intentionally stored as plain text in config.json
  and its backup. Restrict local file access, use unique passwords, and do
  not expose the service directly to the Internet.
- Validate operation on your actual firmware with the hardware in a safe
  commissioning condition before permitting unattended or extended cycling.
  Protocol and software behavior can be reviewed offline; real hardware
  acknowledgement, timing and safety have not been verified by this package.

## Files

- `battery_cycler/`: serial transport, protocol parsing, command scheduler,
  state machine, coulometry, persistence, auth, FastAPI, CLI and static UI.
- `config.json`: complete editable example.
- `pyproject.toml`, `requirements.txt`: package metadata and dependencies.
- `dist/battery_cycler-1.0.0-py3-none-any.whl`: built Python package with local Web assets.
- `install.bat` / `run.bat`, `install.sh` / `run.sh`: platform helpers.
- `SPECIFICATION.txt`: v6 English specification.
- `VERSION`: version 1.0.0.
- `battery_cycler/static/vendor/`: local Chart.js 4.4.8 and its license.
  The custom local chart timeline and pointer/wheel interactions use Chart.js
  with a linear elapsed-seconds axis; no time adapter, CDN, or third-party
  zoom service is required. Chart.js is MIT licensed; retain its license.

## Install and run

Install Python 3.11 or later and make it available on PATH. Extract this
archive into a writable directory. Installation downloads Python
dependencies; after installation, browser operation needs no Internet
access. Administrative privileges are normally not required for Python.

### Windows

Open Command Prompt in the project directory:

    install.bat

Open `config.json` in any text editor. Set `port` to the actual device
(e.g. `COM5`), and change **both** example passwords in the `auth.users`
array. Choose the appropriate battery parameters. Then:

    run.bat

For Web-only operation:

    run.bat --no-cli

### Linux / Raspberry Pi

From the extracted project directory:

    chmod +x install.sh run.sh
    ./install.sh

Edit `config.json`, select the actual serial port (e.g. `/dev/ttyACM0`
or `/dev/ttyUSB0`), change both example passwords, and configure each
battery. The OS user must have permission to open the serial device;
on many systems device-group permissions must be configured by an
administrator and take effect after logging in again.

    ./run.sh
    ./run.sh --no-cli

### Manual installation

    python -m venv .venv

Activate the virtual environment using the appropriate platform command,
then:

    python -m pip install -r requirements.txt
    python -m pip install --no-deps .
    python -m battery_cycler --config config.json

Run `python -m battery_cycler --help` or `--version` as needed.
The scripts also support additional arguments, including another
`--config` path. The config path is resolved at startup; a relative
logs_dir is relative to the config file's directory.

### Browser access and login

By default the service binds to `0.0.0.0:8000`. Open
`http://127.0.0.1:8000/` locally. For another LAN device, use
`http://<computer-LAN-IP>:8000/`, with the appropriate local firewall
configuration. The application refuses to bind on a network-accessible
address if either example password is still present. For local setup
without a controller, you can set `web_host` to `127.0.0.1`; the
example credentials are then allowed for loopback setup only, with a
warning. The server must bind successfully before any device commands
are issued.

Sign in using the configured admin or viewer account. Both can inspect
data and download current-run logs; Admin can start/stop, change current
and settings, request info and retry stopping. Viewer can request an
Emergency Stop, but cannot start or modify equipment. Sessions expire
after 24 hours by default. Login is rate-limited and settings/actions
require an authenticated session and same-origin CSRF token. Passwords
cannot be edited in the Web UI. Restart manually after editing user
credentials or global config.

## Configuration

`config.json` is strict JSON. Example defaults:

| Setting | Meaning |
|---|---|
| port | Actual configured serial device; reconnect uses this exact port |
| baudrate | 115200 by default |
| serial_ready_delay_s | Wait up to 2 s for boot readiness/prompt |
| reconnect_interval_s | 5 s by default |
| web_host / web_port | Default 0.0.0.0 / 8000 |
| logs_dir | Application-run directories (default logs) |
| auth.session_hours | 24 elapsed hours per login |
| auth.users | Exactly one admin and one viewer, plaintext passwords |
| batteries | Exactly BattNum 0, 1 and 2; individual parameters |

Battery parameters: chemistry (LION/SOD/NMC/TI/FER; default LION),
normal_current_mA (integer 0–3000; zero accepted), num_cycles
(nonnegative integer; 0 means unlimited), relax_after_charge_s and
relax_after_discharge_s (nonnegative seconds), timeout_charge_s and
timeout_discharge_s (positive seconds). Only current changes live.
Other edits apply to the next session. A current update during an
active session, including relaxation, is sent immediately when the
per-battery command scheduler permits; a matching acknowledgement is
required before save. No phase or elapsed timer resets. The reported
controller current may differ from the requested value. Changing
chemistry via the settings editor does not directly send setchem.
Every new session independently sets/verifies its chemistry.

The configuration editor saves atomically with config.json.bak
containing the previous configuration. A live setcur may have succeeded
even if subsequent persistence fails; the dashboard explicitly reports
this and preserves the acknowledged live setpoint. Global changes require
a manual restart; reconnection in the same process uses the applied
serial settings, not an edited pending port.

## Cycling, calculations and controls

Each session first performs a preparatory CHARGE and charge relaxation
(cycle 0). This charge is measured and saved, but excluded from averages
and efficiency. Every measurement cycle k starts with PRE_DIS, followed
by discharge relaxation, then CHARGE and charge relaxation. For ten
cycles the successful run has eleven charges and ten discharges. The
first discharge is part of cycle 1. Phase and cycle results are written
at natural completion, not at the end of relaxation.

Trapezoidal integration uses the magnitudes of measured stream current
and power (absolute current times measured voltage) between consecutive
samples of the same uninterrupted active phase using reception monotonic
time. The first sample anchors the integral; no hypothetical final
sample is added. Signed session balance increases during CHARGE and
decreases during PRE_DIS. It can be negative and is not absolute SOC.
No integral is accumulated during passive relaxation or in INIT/NONE.
Gaps between valid uninterrupted same-phase samples use the full
interval. Phase timeouts include command setup and are not reset by
live current changes, zero current, or missing readings.

A measurement cycle's coulombic efficiency is Q_discharge / Q_charge × 100;
energy efficiency is E_discharge / E_charge × 100. Each uses the discharge
and subsequent charge of the same measurement cycle. Session average uses
the arithmetic mean of defined complete-cycle ratios (not ratio of sums).
Zero denominators are undefined; values above 100% are retained with a
warning. Actual mean current in phase results is Q (mAh) × 3600 / integrated
seconds. Undefined mean current is empty. Incomplete phases do not create
completed phase rows; partial chart data are retained. Completed cycles
remain in statistics even if the user stops during their final relaxation.

### CLI

| Command | Action |
|---|---|
| help | List commands |
| start 0 / 1 / 2 | Start an eligible channel |
| start all | Independently start eligible channels |
| stop 0 / 1 / 2 | Stop that active session |
| stop all | Stop active sessions |
| estop | Stop all three hardware channels, including channels with no session |
| retry stop 0 / 1 / 2 | Reattempt an unconfirmed stop |
| status | Show local controller/session status (not a firmware command) |
| quit | Begin confirmed-stop shutdown |
| force exit | Only while shutdown is pending; requires typing FORCE EXIT |

The Web dashboard has the same main controls; global and battery
settings, session selection and downloads; four Chart.js plots per
battery; synchronized window, wheel zoom and pointer drag to pan;
measurement results; common serial log with battery filters; and a
current-run result history. Live UI updates are batched at 1 Hz.
Historical session selection does not change the controlled battery.
The session result table shows up to 200 cycles at a time; Older /
Latest navigate the file. No historical process runs are loaded into
the UI after restarting.

### Stop, link loss and shutdown

On opening a serial connection (including reconnect), the reader begins
before commands. The controller receives one logon 1, then stop requests
for all three channels. Each channel must confirm INIT by NONE->INIT
notification or fresh INIT stream. An unconfirmed channel is blocked;
confirmed channels can proceed. Chemistry mismatches at initialization
are warnings only; session-start chemistry errors are fatal to that session.

Each setcur or active-mode command uses up to three total sends, with a
two-second response wait each. Stop uses up to four sends with two-second
waits; all writes are globally spaced by at least 100 ms. Late identical
responses cannot be perfectly correlated on serial firmware without
request IDs. Requests are serialized per battery with event order and
connection epochs to limit that ambiguity.

Only loss of valid samples from all three channels for 10 seconds
triggers stream-timeout recovery. A single stale channel is visibly
marked but not automatically stopped solely due to staleness; its
normal phase deadline remains active. A disconnected link closes
active sessions with error. The application retries the same configured
port, stops all devices on reconnect, and never resumes old sessions.

Emergency Stop has no persistent reset latch, but every unconfirmed
channel remains blocked until its stop is confirmed. Shut down with
quit or Ctrl+C. If any stop was not confirmed, the application keeps
running with warnings and offers Retry Stop or explicit Force Exit.
In --no-cli mode use the Web UI to retry or confirm Force Exit during
shutdown. A force exit or hard process/OS termination does not guarantee
hardware stop. Do not kill the process to stop a battery.

## Logs and CSV

All files are in a unique application directory:
`logs/app_YYYY-MM-DD_HH-MM-SS/`; repeated names receive numeric suffixes.
The common serial.csv captures TX/RX including startup and reconnect.
app.log records technical messages. config_snapshot.json excludes
passwords. Each new session has its own bat_N_run_HH-MM-SS/ directory
and files below. No unattended log deletion or user audit trail.

CSV dialect is UTF-8 with semicolon delimiter, decimal point, standard
CSV quoting, ISO-8601 local timestamps with offset and milliseconds,
row flushes and blank undefined fields. Quotes are essential because
raw protocol fields and note may contain semicolons.

### serial.csv
`timestamp;direction;batnum;raw`: TX or RX, source channel if known,
exact line without CR/LF. Echo/prompt prefixes kept. The application
file includes all channels; session file contains attributable traffic
during that session. A raw fragment whose owner cannot be determined
remains in the common file. A multi-line dump can temporarily defer
session rows to preserve attribution and wire order.

### capacity.csv
| Column | Meaning |
|---|---|
| timestamp | Original phase-completion or finalization time |
| batnum | 0, 1 or 2 |
| cycle | 0 preparation/session summary; k>=1 measured cycle |
| kind | initial_charge, cycle_discharge, cycle_charge, cycle_summary, session_summary, stopped, error |
| charge_current_mA, discharge_current_mA | Actual time-weighted measured magnitudes, 3 decimals |
| capacity_charge_mAh, capacity_discharge_mAh | Per-phase Q; session summary mean, 3 decimals |
| efficiency_pct | Coulombic efficiency, 3 decimals |
| energy_charge_Wh, energy_discharge_Wh | Per-phase E; session summary mean, 6 decimals |
| energy_efficiency_pct | Energy efficiency, 3 decimals |
| duration_s | Monotonic elapsed seconds since session creation, 3 decimals |
| note | Structured reason/phase/cycle/details, or cycles=M in session summary |

### measurements.csv
`timestamp;elapsed_s;batnum;cycle;phase;batt_state;voltage_V;current_A;pwm;net_capacity_mAh;net_energy_Wh`.
Every valid session sample and initial zero-balance point; net values
include incomplete phases. A stopped session's chart is reconstructed
from this file rather than assigning artificial currents. A bounded
3600-point ring accelerates recent-window loading. The server uses the
disk history when needed and downsamples each chart to about 2000
representative points, retaining min/max, first and last within buckets.

### events.csv
`timestamp;elapsed_s;batnum;cycle;phase;event;detail`.
Session and phase starts/completions, controller state transitions,
relaxation starts/ends and stop events; used for markers and shading.
Timeline annotations are reduced for extremely dense displays without
discarding any underlying CSV events.

### session_config.json
The session ID, start time and initial battery parameters (no auth
secrets). Live current edits are traceable in serial.csv.

Download the common raw CSV or the selected session's capacity.csv,
serial.csv, and ZIP. Session ZIP contains only that session's known
files. For the most stable export of a long run, download it after
finalization rather than during ongoing writes. If mandatory data
logging fails, affected sessions are stopped and errors are displayed;
a failed common log disables new starts until restart.

## Verification and limitations

The delivered project contains no automated test suite, simulated
Arduino, or firmware. Manual offline development checks covered
syntax, protocol examples, trapezoidal integration, three simultaneous
measurement sessions via an OS pseudo-terminal with representative
firmware messages, four-attempt unconfirmed stopping and retry,
live zero-current edits during relaxation, same-port reconnection with
no automatic session resume, and local Web API
authorization/config persistence. The bundled browser scripts passed
syntax checks and the dashboard initialized all twelve chart containers
in a DOM-level check with mocked chart rendering; a complete visual
Chromium check could not be performed
because the isolated build environment terminated the browser process.
These are not actual hardware tests; firmware differences, real USB
timing, platform-specific port behavior and real-world charging safety
must be verified on the target device. Windows launch scripts are
included but were not executed on Windows in the build environment.
Long-running timing, storage, and battery-specific behavior depend on
the actual controller and environment. Do not run a real experiment
until you have reviewed the specification and commissioning steps.
