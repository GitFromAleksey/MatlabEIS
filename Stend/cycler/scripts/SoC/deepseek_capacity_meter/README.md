# Capacity Meter

Measures capacity / SoC of three batteries via an Arduino controller on a serial port.

## Install

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

## Run

python -m capacity_meter --config config.json

CLI commands
command	purpose
help	command list
start <N>	start measurement session for battery N (0,1,2)
stop <N>	stop session for battery N (setmode N -1)
stop all	stop all active sessions
status	show sessions and controller state
quit	exit

Web UI

    Cards for batteries 0/1/2 (state, voltage, current, pwm, integrated mAh,
    phase, duration, last measured capacity).

    Start / Stop / Stop all controls.

    Event log.

    History table (last 200 rows from capacity.csv of all current-run sessions).

    Live updates via WebSocket.
	
